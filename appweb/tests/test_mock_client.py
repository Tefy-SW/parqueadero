from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.services.mock_client import LecturaParcial, MockClient, MockError, MockNoDisponible


META = {"zona": "S1", "actualizado": "2026-01-01T00:00:00+00:00"}


@pytest.mark.parametrize("respuesta_http,excepcion", [
    (httpx.Response(200, content=b"{"), MockError),
    (httpx.Response(200, json={"puesto": "A"}), MockError),
    (httpx.Response(200, json={"puesto": "B", "estado": "LIBRE"}), MockError),
    (httpx.Response(200, json={"puesto": "A", "estado": "ABIERTO"}), MockError),
    (httpx.Response(200, json={"puesto": "A", "estado": "LIBRE", "zona": "S1"}), MockError),
    (httpx.Response(200, json={**META, "actualizado": [], "puesto": "A", "estado": "LIBRE"}), MockError),
    (httpx.Response(404), MockError),
    (httpx.Response(503), MockNoDisponible),
])
def test_sensor_rechaza(respuesta_http, excepcion):
    c = MockClient(httpx.MockTransport(lambda req: respuesta_http))
    with pytest.raises(excepcion):
        c.estado("A")
    assert c.ultimo_ok is None


def test_intermitencia_umbral_y_recuperacion():
    valido = httpx.Response(200, json={**META, "puesto": "A", "estado": "LIBRE"})
    respuestas = iter([valido, None, valido, None, None, httpx.Response(200, json={}), valido])

    def atender(req):
        r = next(respuestas)
        if r is None:
            raise httpx.ReadTimeout("sin respuesta", request=req)
        return r

    c = MockClient(httpx.MockTransport(atender))
    for online, fallos in [(True, 0), (True, 1), (True, 0), (True, 1),
                           (True, 2), (False, 3), (True, 0)]:
        if fallos:
            with pytest.raises(MockError):
                c.estado("A")
        else:
            assert c.estado("A")["estado"] == "LIBRE"
        assert (c.online, c.fallos) == (online, fallos)


def test_lote_duplicado_e_invalido():
    fila = {**META, "puesto": "A", "estado": "LIBRE"}
    datos = [fila, fila, {"puesto": "B", "estado": "??"}, {**META, "puesto": "C", "estado": "OCUPADO"}]
    c = MockClient(httpx.MockTransport(lambda req: httpx.Response(200, json=datos)))
    with pytest.raises(LecturaParcial) as err:
        c.listar_sensores({"A", "B", "C", "D"})
    assert err.value.fiables == [datos[-1]]
    assert c.fallos == 1


def test_contador_entre_hilos():
    def desconectado(req):
        raise httpx.ConnectError("sin conexión", request=req)

    c = MockClient(httpx.MockTransport(desconectado))

    def leer(_):
        with pytest.raises(MockNoDisponible):
            c.estado("A")

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(leer, range(48)))
    assert c.fallos == 48 and not c.online
