import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient


HISTORIAL = "/mock/historial"


def test_historial_utc_filtros_y_operaciones_repetidas(crear_cliente):
    with crear_cliente(inicial=0) as cliente:
        assert cliente.get(HISTORIAL).json() == []
        primera = cliente.post("/mock/sensor/S1-001/ocupar").json()
        assert cliente.post("/mock/sensor/S1-001/ocupar").json() == primera
        cliente.post("/mock/sensor/S2-001/ocupar")
        ultima = cliente.post("/mock/sensor/S1-001/liberar").json()
        eventos = cliente.get(HISTORIAL).json()

        assert len(eventos) == 3
        assert eventos[0] == {
            "puesto": "S1-001", "zona": "S1", "estado_anterior": "OCUPADO",
            "estado_nuevo": "LIBRE", "fecha": ultima["actualizado"], "origen": "manual",
        }
        assert eventos[-1]["fecha"] == primera["actualizado"]
        assert eventos[-1]["estado_anterior"] == "LIBRE"
        fechas = [datetime.fromisoformat(evento["fecha"]) for evento in eventos]
        assert fechas == sorted(fechas, reverse=True)
        assert all(fecha.utcoffset() == timedelta(0) for fecha in fechas)
        assert cliente.get(HISTORIAL, params={"puesto": "S1-001"}).json() == eventos[::2]
        assert cliente.get(HISTORIAL, params={"puesto": "S1-001", "limit": 1}).json() == eventos[:1]
        assert cliente.get(HISTORIAL, params={"puesto": "S3-001"}).json() == []
        assert cliente.get(HISTORIAL, params={"puesto": "X-999"}).status_code == 404


@pytest.mark.parametrize("parametros", [{"limit": 0}, {"limit": -1}, {"limit": "error"}, {"puesto": ""}])
def test_validacion_historial(cliente, parametros):
    assert cliente.get(HISTORIAL, params=parametros).status_code == 422


def test_reinicio_logico_conserva_historial_y_registra_transiciones(crear_cliente):
    with crear_cliente(total=3, inicial=0) as cliente:
        cliente.post("/mock/sensor/S2-001/ocupar")
        cliente.post("/mock/brazo/S2-001/abrir")
        cliente.post("/mock/escenarios/parqueadero-lleno")
        antes = cliente.get(HISTORIAL).json()
        assert [e["origen"] for e in antes] == ["escenario", "escenario", "manual"]
        assert cliente.post("/mock/reiniciar?ocupados=0").json() == {"total": 3, "ocupados": 0}
        despues = cliente.get(HISTORIAL).json()
        assert despues[3:] == antes
        assert all(e["origen"] == "reinicio" and e["estado_nuevo"] == "LIBRE" for e in despues[:3])
        assert cliente.get("/mock/brazo/S2-001/estado").json()["estado_brazo"] == "CERRADO"
        cliente.post("/mock/reiniciar?ocupados=0")
        assert cliente.get(HISTORIAL).json() == despues
        assert cliente.post("/mock/reiniciar?ocupados=-1").status_code == 422


def test_retencion_y_limite_predeterminado(crear_cliente):
    with crear_cliente(total=120, inicial=0, retencion=110) as cliente:
        cliente.post("/mock/escenarios/parqueadero-lleno")
        assert len(cliente.get(HISTORIAL).json()) == 100
        eventos = cliente.get(HISTORIAL, params={"limit": 10000}).json()
        assert len(eventos) == 110
        assert eventos[0]["puesto"] == "S3-040"
        assert eventos[-1]["puesto"] == "S1-011"
        assert cliente.get(HISTORIAL, params={"puesto": "S1-001"}).json() == []
        cliente.post("/mock/sensor/S1-001/liberar")
        recientes = cliente.get(HISTORIAL, params={"limit": 110}).json()
        assert recientes[0]["puesto"] == "S1-001"
        assert recientes[1:] == eventos[:-1]


def test_auto_tiene_un_solo_worker_hasta_el_cierre(crear_cliente):
    def tareas_auto():
        return [tarea for tarea in asyncio.all_tasks() if tarea.get_name() == "mock-simulacion-automatica"]

    with crear_cliente(inicial=0) as cliente, ThreadPoolExecutor(max_workers=6) as ejecutor:
        tareas = cliente.portal.call(tareas_auto)
        assert len(tareas) == 1
        solicitudes = [ejecutor.submit(cliente.post, "/mock/auto/iniciar?intervalo=0.2&prob_entrada=1") for _ in range(12)]
        assert all(solicitud.result().status_code == 200 for solicitud in solicitudes)
        assert cliente.portal.call(tareas_auto) == tareas

        limite = monotonic() + 3
        eventos = []
        while not eventos and monotonic() < limite:
            sleep(0.04)
            eventos = cliente.get(HISTORIAL).json()
        assert eventos and eventos[0]["origen"] == "automatico"
        assert eventos[0]["estado_nuevo"] == "OCUPADO"

        assert cliente.post("/mock/auto/detener").json()["activo"] is False
        antes = cliente.get(HISTORIAL).json()
        sleep(0.3)
        assert cliente.get(HISTORIAL).json() == antes
        assert cliente.portal.call(tareas_auto) == tareas
    assert tareas[0].cancelled()


def test_auto_pausado_durante_caida_total(cliente):
    cliente.post("/mock/falla/activar")
    cliente.post("/mock/auto/iniciar?intervalo=0.2&prob_entrada=1")
    sleep(0.3)
    assert cliente.get(HISTORIAL).json() == []
    assert cliente.get("/mock/simulador").json()["auto"]["activo"] is True
    cliente.post("/mock/falla/desactivar")
    limite = monotonic() + 3
    while monotonic() < limite:
        if cliente.get(HISTORIAL).json():
            break
        sleep(0.04)
    assert cliente.get(HISTORIAL).json()[0]["origen"] == "automatico"


def test_worker_se_puede_iniciar_en_otro_ciclo_de_vida(crear_cliente):
    cliente = crear_cliente()
    with cliente:
        assert cliente.get("/health").status_code == 200
    with TestClient(cliente.app) as segundo:
        assert segundo.post("/mock/auto/iniciar?intervalo=10").json()["activo"] is True
        assert segundo.post("/mock/auto/detener").json()["activo"] is False
