from datetime import datetime, timedelta

import pytest


PUESTO = "S1-001"


def test_listado_filtro_y_contrato_de_sensor(cliente):
    respuesta = cliente.get("/mock/sensores")
    assert respuesta.status_code == 200
    sensores = respuesta.json()
    assert [s["puesto"] for s in sensores] == [
        "S1-001", "S1-002", "S1-003", "S2-001", "S2-002", "S3-001", "S3-002"
    ]
    assert sum(s["estado"] == "OCUPADO" for s in sensores) == 2
    for sensor in sensores:
        assert set(sensor) == {"puesto", "zona", "estado", "actualizado"}
        assert sensor["estado"] in {"LIBRE", "OCUPADO"}
        assert datetime.fromisoformat(sensor["actualizado"]).utcoffset() == timedelta(0)
    assert cliente.get("/mock/sensores", params={"zona": "S2"}).json() == sensores[3:5]
    assert cliente.get("/mock/sensores", params={"zona": "s2"}).json() == []
    individual = cliente.get(f"/mock/sensor/{PUESTO}/estado")
    assert individual.status_code == 200
    assert individual.json() == sensores[0]


def test_ocupacion_y_liberacion_manuales(cliente):
    for accion, estado in [("ocupar", "OCUPADO"), ("liberar", "LIBRE")]:
        ruta = f"/mock/sensor/{PUESTO}/{accion}"
        respuesta = cliente.post(ruta)
        assert respuesta.status_code == 200
        sensor = respuesta.json()
        assert sensor["estado"] == estado
        assert cliente.get(f"/mock/sensor/{PUESTO}/estado").json() == sensor
        assert cliente.post(ruta).json() == sensor


def test_consulta_apertura_y_cierre_del_brazo(cliente):
    ruta = f"/mock/brazo/{PUESTO}"
    cerrado = {"puesto": PUESTO, "estado_brazo": "CERRADO"}
    abierto = {"puesto": PUESTO, "estado_brazo": "ABIERTO"}
    assert cliente.get(f"{ruta}/estado").json() == cerrado
    for operacion, confirmacion in [("abrir", abierto), ("cerrar", cerrado)]:
        respuesta = cliente.post(f"{ruta}/{operacion}")
        assert respuesta.status_code == 200
        assert respuesta.json() == confirmacion
        assert cliente.get(f"{ruta}/estado").json() == confirmacion


@pytest.mark.parametrize(("metodo", "recurso", "accion"), [
    ("GET", "sensor", "estado"), ("POST", "sensor", "ocupar"),
    ("POST", "sensor", "liberar"), ("GET", "brazo", "estado"),
    ("POST", "brazo", "abrir"), ("POST", "brazo", "cerrar"),
])
def test_puesto_inexistente(cliente, metodo, recurso, accion):
    respuesta = cliente.request(metodo, f"/mock/{recurso}/X-999/{accion}")
    assert respuesta.status_code == 404
    assert respuesta.json() == {"detail": "El puesto X-999 no existe"}


def test_caida_total_prioridad_y_recuperacion(cliente):
    assert cliente.post("/mock/falla/activar").json() == {"falla": True}
    rutas = [
        ("GET", "/mock/sensores"), ("GET", "/mock/sensor/X-999/estado"),
        ("POST", f"/mock/sensor/{PUESTO}/ocupar"),
        ("GET", f"/mock/brazo/{PUESTO}/estado"),
        ("POST", f"/mock/brazo/{PUESTO}/abrir"),
        ("POST", f"/mock/brazo/{PUESTO}/cerrar"),
    ]
    for metodo, ruta in rutas:
        respuesta = cliente.request(metodo, ruta)
        assert respuesta.status_code == 503
        assert respuesta.json() == {"detail": "Mock en falla simulada"}
    assert cliente.get("/mock/simulador").json()["falla"] is True
    assert cliente.get("/health").json() == {
        "servicio": "mock", "estado": "ok", "falla_simulada": True,
    }
    assert cliente.post("/mock/falla/desactivar").json() == {"falla": False}
    assert cliente.get("/mock/sensores").status_code == 200
    assert cliente.get(f"/mock/brazo/{PUESTO}/estado").json()["estado_brazo"] == "CERRADO"


def test_controles_de_dashboard_y_documentacion(cliente):
    simulador = cliente.get("/mock/simulador").json()
    assert simulador["total"] == 7
    assert simulador["falla"] is False
    assert simulador["auto"] == {"activo": False, "intervalo": 2.0, "prob_entrada": 0.55}
    auto = cliente.post("/mock/auto/iniciar", params={"intervalo": 1.5, "prob_entrada": 0.75})
    assert auto.json() == {"activo": True, "intervalo": 1.5, "prob_entrada": 0.75}
    assert cliente.post("/mock/auto/detener").json() == {**auto.json(), "activo": False}
    assert cliente.post(f"/mock/brazo/{PUESTO}/abrir").status_code == 200
    assert cliente.post("/mock/reiniciar", params={"ocupados": 3}).json() == {"total": 7, "ocupados": 3}
    assert sum(s["estado"] == "OCUPADO" for s in cliente.get("/mock/sensores").json()) == 3
    assert cliente.get(f"/mock/brazo/{PUESTO}/estado").json()["estado_brazo"] == "CERRADO"
    assert cliente.get("/mock/docs").status_code == 200
    assert "/mock/sensores" in cliente.get("/mock/openapi.json").json()["paths"]
