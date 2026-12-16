from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import Espacio, EventoBrazo, RegistroParqueo, ahora
from app.routers import brazo as rutas, registros
from app.schemas import EntradaIn
from app.services import brazo, sincronizacion as sync
from app.services.mock_client import MockClient


class Actuador:
    def __init__(self):
        self.sensor = "LIBRE"
        self.barrera = "CERRADO"
        self.caido = self.apertura_ambigua = self.cierre_falla = False
        self.ordenes = []

    def atender(self, req):
        ruta = req.url.path
        if self.caido:
            return httpx.Response(503)
        sensor = {"puesto": "A", "estado": self.sensor, "zona": "S1", "actualizado": ahora().isoformat()}
        if ruta == "/mock/sensores":
            return httpx.Response(200, json=[sensor])
        if ruta == "/mock/sensor/A/estado":
            return httpx.Response(200, json=sensor)
        if req.method == "POST":
            self.ordenes.append(ruta)
            if ruta.endswith("/abrir"):
                self.barrera = "ABIERTO"
                if self.apertura_ambigua:
                    return httpx.Response(200, json={})
            elif ruta.endswith("/cerrar"):
                if self.cierre_falla:
                    return httpx.Response(200, json={"puesto": "B", "estado_brazo": "CERRADO"})
                self.barrera = "CERRADO"
        return httpx.Response(200, json={"puesto": "A", "estado_brazo": self.barrera})


@pytest.fixture
def actuador(monkeypatch):
    a = Actuador()
    cliente = MockClient(httpx.MockTransport(a.atender))
    monkeypatch.setattr(brazo, "mock", cliente)
    monkeypatch.setattr(sync, "mock", cliente)
    yield a
    cliente._http.close()


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as sesion:
        sesion.add(Espacio(zona="S1", mock_sensor_id="A", estado="LIBRE"))
        sesion.commit()
        yield sesion
    engine.dispose()


def acciones(db):
    return db.scalars(select(EventoBrazo.accion).order_by(EventoBrazo.id)).all()


def test_manual_y_validaciones_http(db, actuador):
    app = FastAPI()
    app.include_router(rutas.router)
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as api:
        assert api.post("/api/brazo/0/abrir").status_code == 422
        assert api.post("/api/brazo/999/cerrar").status_code == 404
        for limite in [0, 201]:
            assert api.get(f"/api/brazo/eventos?limit={limite}").status_code == 422
        assert api.post("/api/brazo/1/abrir").status_code == 200
        assert actuador.barrera == "ABIERTO"
        assert api.post("/api/brazo/1/cerrar").json()["mensaje"] == "Brazo cerrado"
    assert acciones(db) == ["ABRIR", "CERRAR"]
    assert not db.get(Espacio, 1).brazo_abierto


@pytest.mark.parametrize("modo,codigo", [("ocupado", 409), ("caido", 503), ("ambiguo", 502)])
def test_entrada_denegada(db, actuador, modo, codigo):
    actuador.sensor = "OCUPADO" if modo == "ocupado" else "LIBRE"
    actuador.caido = modo == "caido"
    actuador.apertura_ambigua = modo == "ambiguo"
    with pytest.raises(HTTPException) as err:
        registros.registrar_entrada(EntradaIn(placa="ABC", espacio_id=1), db)
    assert err.value.status_code == codigo
    assert db.scalar(select(RegistroParqueo)) is None
    assert acciones(db) == ["ABRIR_DENEGADO"]
    assert actuador.barrera == "CERRADO"
    assert len(actuador.ordenes) == (2 if modo == "ambiguo" else 0)


def test_entrada_confirmada(db, actuador):
    reg = registros.registrar_entrada(EntradaIn(placa="ABC", espacio_id=1), db)
    assert reg.espacio.brazo_motivo == "ENTRADA"
    assert reg.espacio.brazo_abierto and actuador.barrera == "ABIERTO"


def test_motivo_invalido(db, actuador):
    with pytest.raises(HTTPException) as err:
        brazo.abrir_brazo(db, db.get(Espacio, 1), "OTRO")
    assert err.value.status_code == 422 and not actuador.ordenes


@pytest.mark.parametrize("motivo,estado,segundos", [
    ("ENTRADA", "OCUPADO", 0), ("SALIDA", "LIBRE", 0), ("MANUAL", "LIBRE", 31)])
def test_cierre_automatico(db, actuador, motivo, estado, segundos):
    e = db.get(Espacio, 1)
    brazo.abrir_brazo(db, e, motivo)
    e.brazo_abierto_desde = ahora() - timedelta(seconds=segundos)
    e.estado = estado
    db.commit()
    brazo.procesar_cierres(db)
    assert acciones(db) == ["ABRIR", "CERRAR"]
    assert not e.brazo_abierto and actuador.barrera == "CERRADO"


def test_reintento_cierre(db, actuador):
    e = db.get(Espacio, 1)
    brazo.abrir_brazo(db, e, "MANUAL")
    actuador.cierre_falla = True
    assert not brazo.cerrar_brazo(db, e, "manual")
    brazo.procesar_cierres(db)
    assert e.brazo_abierto
    assert acciones(db) == ["ABRIR", "CIERRE_PENDIENTE"]
    actuador.cierre_falla = False
    brazo.procesar_cierres(db)
    assert acciones(db)[-1] == "CERRAR" and not e.brazo_abierto


def test_timeout_durante_reconciliacion_con_get_fallido(db, actuador, monkeypatch):
    from app.services.mock_client import MockError

    e = db.get(Espacio, 1)
    brazo.abrir_brazo(db, e, "MANUAL")
    e.brazo_abierto_desde = ahora() - timedelta(seconds=31)
    db.commit()

    def sin_lectura(puesto):
        raise MockError("Estado físico ilegible")

    monkeypatch.setattr(brazo.mock, "estado_brazo", sin_lectura)
    assert not brazo.procesar_cierres(db, reconciliar=True)
    assert not e.brazo_abierto and actuador.barrera == "CERRADO"
    assert acciones(db) == ["ABRIR", "CERRAR"]


def test_compensacion_pendiente(db, actuador):
    actuador.apertura_ambigua = actuador.cierre_falla = True
    with pytest.raises(HTTPException):
        registros.registrar_entrada(EntradaIn(placa="ABC", espacio_id=1), db)
    assert db.scalar(select(RegistroParqueo)) is None
    assert acciones(db) == ["CIERRE_PENDIENTE", "ABRIR_DENEGADO"]
    assert actuador.barrera == "ABIERTO"
    actuador.cierre_falla = False
    brazo.procesar_cierres(db)
    assert actuador.barrera == "CERRADO"


def test_cierre_ejecutado_con_respuesta_perdida(db, actuador, monkeypatch):
    e = db.get(Espacio, 1)
    brazo.abrir_brazo(db, e, "MANUAL")

    def atender(req):
        r = actuador.atender(req)
        if req.url.path.endswith("/cerrar"):
            raise httpx.ReadTimeout("la orden ya se ejecutó", request=req)
        return r

    monkeypatch.setattr(brazo, "mock", MockClient(httpx.MockTransport(atender)))
    assert brazo.cerrar_brazo(db, e, "manual")
    assert not e.brazo_abierto and acciones(db) == ["ABRIR", "CERRAR"]


def test_pago_persiste(db, actuador, monkeypatch):
    reg = RegistroParqueo(placa="ABC", espacio_id=1, fecha_entrada=ahora() - timedelta(hours=1))
    db.add(reg)
    db.commit()
    monkeypatch.setattr(registros.pagos_client, "cobrar", lambda *args: {"referencia": "PAGO-1"})
    actuador.caido = True
    salida = registros.registrar_salida(reg.id, db)
    db.expire_all()
    assert not salida.brazo_abierto and reg.fecha_salida and reg.costo > 0
    assert reg.referencia_pago == "PAGO-1"
