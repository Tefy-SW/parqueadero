import asyncio
import os
import time
from threading import Event

import httpx
import pytest

from app.models import Espacio
from app.services import brazo, sincronizacion as sync
from .test_brazo import acciones, actuador, db  # noqa: F401 (fixtures compartidas)


def test_parcial_y_recuperacion(db, actuador):
    db.add(Espacio(zona="S1", mock_sensor_id="B", estado="LIBRE"))
    db.commit()
    actuador.sensor = "OCUPADO"
    fallos, _ = sync._ciclo(db, 0, False, Event())
    assert fallos == 1
    assert [db.get(Espacio, i).estado for i in (1, 2)] == ["OCUPADO", "DESCONOCIDO"]


def test_caida_con_brazo_abierto(db, actuador):
    stop = Event()
    sync._ciclo(db, 0, False, stop)
    e = db.get(Espacio, 1)
    brazo.abrir_brazo(db, e, "MANUAL")
    actuador.caido = True
    assert not brazo.cerrar_brazo(db, e, "manual")
    fallos, revisar = 0, False
    for _ in range(4):
        fallos, revisar = sync._ciclo(db, fallos, revisar, stop)
    assert e.estado == "DESCONOCIDO" and e.brazo_abierto
    assert acciones(db).count("MOCK_DESCONECTADO") == 1
    actuador.caido = False
    sync._ciclo(db, fallos, revisar, stop)
    sync._ciclo(db, 0, False, stop)
    assert e.estado == "LIBRE" and not e.brazo_abierto
    assert acciones(db).count("MOCK_RECUPERADO") == 2
    assert actuador.barrera == "CERRADO"


def test_reconcilia_apertura_sin_evento(db, actuador):
    actuador.barrera = "ABIERTO"
    sync._ciclo(db, 0, True, Event())
    assert actuador.barrera == "CERRADO"
    assert acciones(db)[-1] == "CERRAR"


def test_cancelacion(monkeypatch):
    iniciado, terminado = Event(), Event()

    def lider(stop):
        iniciado.set()
        stop.wait()
        terminado.set()

    monkeypatch.setattr(sync, "_lider", lider)
    monkeypatch.setattr(sync.settings, "RUN_SYNC", True)

    async def ejecutar():
        tarea = asyncio.create_task(sync.bucle_sincronizacion())
        assert await asyncio.to_thread(iniciado.wait, 3)
        tarea.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarea
        assert terminado.is_set()

    asyncio.run(ejecutar())


@pytest.mark.skipif(os.getenv("BRAZO_E2E_AISLADO") != "1", reason="requiere los dos contenedores QA")
def test_flujo_http_real():
    """Nombres aislados, nunca usa el gateway ni el Mock del proyecto normal."""
    def esperar(consulta, esperado):
        limite = time.monotonic() + 20
        while time.monotonic() < limite:
            if consulta() == esperado:
                return
            time.sleep(0.2)
        pytest.fail(f"No se observó {esperado!r} antes del límite")

    with httpx.Client(base_url="http://brazo-app-qa:8000") as api, \
            httpx.Client(base_url="http://brazo-mock-qa:8002/mock") as simulador:
        def libres():
            return api.get("/api/espacios", params={"estado": "LIBRE"}).raise_for_status().json()

        esperar(lambda: len(libres()), 170)
        sensores = simulador.get("sensores").raise_for_status().json()
        assert len(sensores) == 200
        espacio = libres()[0]
        eid, puesto = espacio["id"], espacio["mock_sensor_id"]
        ruta = f"/api/brazo/{eid}"

        def estado():
            return api.get(f"/api/espacios/{eid}").raise_for_status().json()

        def barrera():
            return simulador.get(f"brazo/{puesto}/estado").raise_for_status().json()["estado_brazo"]

        api.post(ruta + "/abrir").raise_for_status()
        assert barrera() == "ABIERTO"
        simulador.post("falla/activar").raise_for_status()
        try:
            assert api.post(ruta + "/cerrar").status_code == 503
            esperar(lambda: estado()["estado"], "DESCONOCIDO")
            assert estado()["brazo_abierto"]
        finally:
            simulador.post("falla/desactivar").raise_for_status()
        esperar(lambda: estado()["brazo_abierto"], False)
        assert barrera() == "CERRADO"
        api.post(ruta + "/abrir").raise_for_status()
        api.post(ruta + "/cerrar").raise_for_status()
        assert barrera() == "CERRADO"
        registro = api.post("/api/registros/entrada", json={"placa": "QA-123", "espacio_id": eid})
        assert registro.status_code == 201 and barrera() == "ABIERTO"
        simulador.post(f"sensor/{puesto}/ocupar").raise_for_status()
        esperar(barrera, "CERRADO")
        salida = api.post(f"/api/registros/{registro.json()['id']}/salida").raise_for_status().json()
        assert salida["brazo_abierto"] and barrera() == "ABIERTO"
        simulador.post(f"sensor/{puesto}/liberar").raise_for_status()
        esperar(barrera, "CERRADO")
        eventos = api.get("/api/brazo/eventos").raise_for_status().json()
        acciones_mock = [e["accion"] for e in reversed(eventos) if e["espacio_id"] is None]
        assert acciones_mock[-3:] == ["MOCK_RECUPERADO", "MOCK_DESCONECTADO", "MOCK_RECUPERADO"]
