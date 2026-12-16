from datetime import datetime, timezone
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import Espacio, RegistroParqueo
from app.routers import espacios, registros
from app.services import brazo, pagos_client

E = "/api/espacios"
R = "/api/registros"


@pytest.fixture
def api(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sesiones = sessionmaker(engine, expire_on_commit=False, autoflush=False)

    def conexion():
        with sesiones() as db:
            yield db

    with sesiones.begin() as db:
        for i, zona in enumerate(("A", "A", "B"), 1):
            db.add(Espacio(id=i, zona=zona, mock_sensor_id=f"S{i}", estado="LIBRE"))

    sensor = Mock()
    sensor.estado.return_value = {"estado": "LIBRE"}
    monkeypatch.setattr(brazo, "mock", sensor)
    monkeypatch.setattr(pagos_client, "cobrar", Mock(return_value={"referencia": "P1"}))
    app = FastAPI()
    app.include_router(espacios.router)
    app.include_router(registros.router)
    app.dependency_overrides[get_db] = conexion
    with TestClient(app) as cliente:
        yield cliente, sesiones, sensor
    engine.dispose()


def error(respuesta, codigo):
    assert respuesta.status_code == codigo, respuesta.text
    assert respuesta.json()["detail"]


def test_espacios(api):
    c, _, _ = api
    pagina = c.get(E + "?zona=A&estado=libre&limit=1&offset=1").json()
    assert [e["id"] for e in pagina] == [2]
    datos = {"zona": "C", "mock_sensor_id": "S4"}
    nuevo = c.post(E, json=datos)
    assert nuevo.status_code == 201
    url = f"{E}/{nuevo.json()['id']}"
    assert c.get(url).json()["estado"] == "DESCONOCIDO"
    error(c.post(E, json=datos), 409)
    error(c.put(url, json={"mock_sensor_id": "S1"}), 409)
    error(c.put(url, json={"zona": " "}), 422)
    error(c.put(url, json={}), 422)
    assert c.put(url, json={"zona": "D"}).json()["zona"] == "D"
    error(c.post(R + "/entrada", json={"placa": "ABC123", "espacio_id": 4}), 409)
    assert c.delete(url).status_code == 204
    error(c.get(url), 404)


@pytest.mark.parametrize("url", [E + "?estado=otro", E + "?offset=-1", E + "?limit=0",
                                 R + "?limit=501", R + "?desde=2026-02-30", R + "?placa=!!!",
                                 R + "?desde=2026-03-02&hasta=2026-03-01", R + "/0"])
def test_parametros_invalidos(api, url):
    error(api[0].get(url), 422)


def test_entrada_y_correccion(api):
    c, _, sensor = api
    entrada = R + "/entrada"
    error(c.post(entrada, json={"placa": "123456"}), 422)
    error(c.post(entrada, json={"placa": "ABC123", "espacio_id": 0}), 422)
    error(c.post(entrada, json={"placa": "ABC123", "espacio_id": 99}), 404)
    sensor.estado.assert_not_called()
    r = c.post(entrada, json={"placa": " abc-1234 "})
    assert r.status_code == 201 and r.json()["placa"] == "ABC1234"
    sensor.abrir_brazo.assert_called_once_with("S1")
    error(c.post(entrada, json={"placa": "ABC1234"}), 409)
    error(c.post(entrada, json={"placa": "QA-123", "espacio_id": 1}), 409)
    error(c.delete(E + "/1"), 409)
    assert c.post(entrada, json={"placa": "QA-123"}).status_code == 201
    url = R + "/1"
    error(c.patch(url, json={"placa": "qa123"}), 409)
    error(c.patch(url, json={"placa": "ABC!"}), 422)
    assert c.patch(url, json={"placa": "abc12d"}).json()["placa"] == "ABC12D"
    assert c.get(url).json()["puesto"] == "S1"
    assert c.delete(url).status_code == 204
    error(c.get(url), 404)
    error(c.delete(E + "/1"), 409)


def test_sensor_no_disponible(api):
    c, _, sensor = api
    sensor.estado.side_effect = brazo.MockNoDisponible("Sin conexión")
    error(c.post(R + "/entrada", json={"placa": "ABC123"}), 503)
    assert c.get(R).json() == []
    sensor.abrir_brazo.assert_not_called()


def test_filtros_tarifa_y_salida(api):
    c, sesiones, sensor = api
    with sesiones.begin() as db:
        for espacio, dia, hora in [(1, 1, 0), (1, 2, 0), (2, 2, 23), (3, 2, 12), (1, 3, 0)]:
            fecha = datetime(2020, 1, dia, hora, tzinfo=timezone.utc)
            db.add(RegistroParqueo(espacio_id=espacio, placa="ABC-123", fecha_entrada=fecha,
                                   fecha_salida=fecha if dia != 3 else None))
    url = R + "?zona=A&desde=2020-01-02&hasta=2020-01-02&activos=false&placa=abc123"
    assert [r["id"] for r in c.get(url).json()] == [3, 2]
    assert c.get(url + "&limit=1&offset=1").json()[0]["id"] == 2
    assert len(c.get(R + "?activos=true").json()) == 1
    assert c.get(R + "/5/tarifa").json()["costo"] > 0
    salida = c.post(R + "/5/salida").json()
    assert salida["brazo_abierto"] and salida["registro"]["referencia_pago"] == "P1"
    sensor.abrir_brazo.assert_called_once_with("S1")
    error(c.post(R + "/5/salida"), 409)
    pagos_client.cobrar.assert_called_once()
