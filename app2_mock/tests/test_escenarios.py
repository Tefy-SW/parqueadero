from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import pytest

from app2_mock import escenarios


RUTA_ESCENARIOS = "/mock/escenarios"
SENSORES = "/mock/sensores"
SENSOR = "/mock/sensor/S1-001/estado"


def test_catalogo_y_escenario_inexistente(cliente):
    catalogo = cliente.get(RUTA_ESCENARIOS).json()
    assert catalogo == {
        "activo": "normal",
        "disponibles": [
            "normal", "hora-pico", "parqueadero-lleno", "respuesta-lenta",
            "errores-intermitentes", "respuesta-invalida",
        ],
    }
    assert cliente.post(f"{RUTA_ESCENARIOS}/inexistente").status_code == 422
    assert cliente.get(RUTA_ESCENARIOS).json() == catalogo


@pytest.mark.parametrize(("total", "distribucion", "hora_pico"), [
    (0, [0, 0, 0], 0), (1, [1, 0, 0], 0), (2, [1, 1, 0], 1),
    (7, [3, 2, 2], 5), (200, [67, 67, 66], 170), (500, [167, 167, 166], 425),
])
def test_capacidad_y_perfiles_de_ocupacion(crear_cliente, total, distribucion, hora_pico):
    zonas = ["A", "B", "C"]
    with crear_cliente(total=total, zonas="A, B, C", inicial=0) as cliente:
        ids = [
            f"{zona}-{n:03d}" for zona, cantidad in zip(zonas, distribucion, strict=True)
            for n in range(1, cantidad + 1)
        ]
        pico = cliente.post(f"{RUTA_ESCENARIOS}/hora-pico").json()
        assert pico == {
            "activo": "hora-pico", "total": total, "ocupados": hora_pico,
            "auto": {"activo": True, "intervalo": 1.0, "prob_entrada": 0.8},
        }
        assert cliente.get(RUTA_ESCENARIOS).json()["activo"] == "hora-pico"

        lleno = cliente.post(f"{RUTA_ESCENARIOS}/parqueadero-lleno").json()
        assert lleno["activo"] == "parqueadero-lleno"
        assert lleno["total"] == lleno["ocupados"] == total
        assert lleno["auto"]["activo"] is False
        sensores = cliente.get(SENSORES).json()
        assert [s["puesto"] for s in sensores] == ids
        assert all(s["estado"] == "OCUPADO" for s in sensores)


def test_lleno_cancela_ciclo_pendiente_y_permite_cambio_manual(cliente):
    cliente.post("/mock/brazo/S1-001/abrir")
    cliente.post("/mock/auto/iniciar", params={"intervalo": 0.2, "prob_entrada": 0})
    cliente.post(f"{RUTA_ESCENARIOS}/parqueadero-lleno")
    foto = cliente.get(SENSORES).json()
    historial = cliente.get("/mock/historial").json()
    sleep(0.3)
    assert cliente.get(SENSORES).json() == foto
    assert cliente.get("/mock/historial").json() == historial
    assert cliente.get("/mock/brazo/S1-001/estado").json()["estado_brazo"] == "ABIERTO"
    assert cliente.post("/mock/sensor/S1-001/liberar").json()["estado"] == "LIBRE"


def test_normal_conserva_lecturas_y_detiene_el_auto_del_perfil(cliente):
    cliente.post(f"{RUTA_ESCENARIOS}/hora-pico")
    foto = cliente.get(SENSORES).json()
    normal = cliente.post(f"{RUTA_ESCENARIOS}/normal").json()
    assert normal["activo"] == "normal"
    assert normal["auto"]["activo"] is False
    assert cliente.get(SENSORES).json() == foto

    cliente.post(f"{RUTA_ESCENARIOS}/hora-pico")
    cliente.post("/mock/auto/iniciar", params={"intervalo": 30, "prob_entrada": 0})
    estado = cliente.post(f"{RUTA_ESCENARIOS}/normal").json()
    assert estado["auto"] == {"activo": True, "intervalo": 30, "prob_entrada": 0}


def test_intermitencia_predecible_y_reinicio_del_contador(cliente):
    activar = f"{RUTA_ESCENARIOS}/errores-intermitentes"
    assert cliente.post(activar).status_code == 200
    respuestas = [cliente.get(ruta) for ruta in [SENSORES, SENSOR] * 3]
    assert [r.status_code for r in respuestas] == [200, 200, 503, 200, 200, 503]
    assert respuestas[2].json() == {"detail": "Error intermitente simulado"}
    assert cliente.get(SENSOR).status_code == 200
    assert cliente.post(activar).status_code == 200
    assert [cliente.get(SENSORES).status_code for _ in range(3)] == [200, 200, 503]
    assert cliente.post(f"{RUTA_ESCENARIOS}/normal").status_code == 200
    assert [cliente.get(SENSORES).status_code for _ in range(3)] == [200, 200, 200]


def test_json_invalido_y_recuperacion_sin_alterar_inventario(cliente):
    foto = cliente.get(SENSORES).json()
    cliente.post(f"{RUTA_ESCENARIOS}/respuesta-invalida")
    for ruta in (SENSORES, SENSOR):
        respuesta = cliente.get(ruta)
        assert respuesta.status_code == 200
        assert respuesta.headers["content-type"] == "application/json"
        with pytest.raises(ValueError):
            respuesta.json()
    assert cliente.get("/mock/brazo/S1-001/estado").status_code == 200
    assert cliente.get("/mock/historial").json() == []
    assert cliente.post(f"{RUTA_ESCENARIOS}/normal").status_code == 200
    assert cliente.get(SENSORES).json() == foto
    assert cliente.get(SENSOR).json() == foto[0]


def test_espera_de_lecturas_en_memoria(cliente, monkeypatch):
    monkeypatch.setattr(escenarios, "RETRASO_LECTURA", 0.05)
    cliente.post(f"{RUTA_ESCENARIOS}/respuesta-lenta")
    for ruta in (SENSORES, SENSOR):
        inicio = monotonic()
        assert cliente.get(ruta).status_code == 200
        assert monotonic() - inicio >= 0.045


@pytest.mark.parametrize("perfil", ["respuesta-lenta", "respuesta-invalida", "errores-intermitentes"])
def test_caida_total_prevalece_y_se_desactiva_independientemente(cliente, perfil):
    cliente.post(f"{RUTA_ESCENARIOS}/{perfil}")
    cliente.post("/mock/falla/activar")
    for ruta in (SENSORES, SENSOR):
        respuesta = cliente.get(ruta)
        assert respuesta.status_code == 503
        assert respuesta.json() == {"detail": "Mock en falla simulada"}
    assert cliente.get(RUTA_ESCENARIOS).json()["activo"] == perfil
    assert cliente.get("/mock/historial").status_code == 200
    cliente.post(f"{RUTA_ESCENARIOS}/normal")
    assert cliente.get(SENSORES).status_code == 503
    cliente.post("/mock/falla/desactivar")
    assert cliente.get(SENSORES).status_code == 200


def test_lecturas_concurrentes_ven_inventarios_completos(crear_cliente):
    with crear_cliente(total=500, inicial=0) as cliente, ThreadPoolExecutor(max_workers=8) as ejecutor:
        lecturas = [ejecutor.submit(cliente.get, SENSORES) for _ in range(8)]
        cambio = ejecutor.submit(cliente.post, f"{RUTA_ESCENARIOS}/parqueadero-lleno")
        lecturas.extend(ejecutor.submit(cliente.get, SENSORES) for _ in range(8))
        assert cambio.result().status_code == 200
        for lectura in lecturas:
            sensores = lectura.result().json()
            assert len(sensores) == 500
            assert len({s["puesto"] for s in sensores}) == 500
            assert len({s["estado"] for s in sensores}) == 1
