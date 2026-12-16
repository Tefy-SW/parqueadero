import asyncio
import socket
from time import monotonic

import httpx
import pytest
import uvicorn


def test_timeout_por_http_y_controles_durante_lectura_lenta(crear_cliente):
    app = crear_cliente(inicial=0).app

    async def comprobar():
        recibida = asyncio.Event()

        async def observar(scope, receive, send):
            if scope["type"] == "http" and scope["path"] == "/mock/sensores":
                recibida.set()
            await app(scope, receive, send)

        with socket.socket() as escucha:
            escucha.bind(("127.0.0.1", 0))
            puerto = escucha.getsockname()[1]
            config = uvicorn.Config(observar, log_level="warning", lifespan="on", timeout_graceful_shutdown=5)
            servidor = uvicorn.Server(config)
            tarea = asyncio.create_task(servidor.serve(sockets=[escucha]))
            try:
                async with asyncio.timeout(5):
                    while not servidor.started:
                        if tarea.done():
                            await tarea
                            pytest.fail("Uvicorn terminó antes de aceptar conexiones")
                        await asyncio.sleep(0.01)

                url = f"http://127.0.0.1:{puerto}"
                async with httpx.AsyncClient(base_url=url, timeout=5, trust_env=False) as cliente:
                    assert (await cliente.get("/health")).status_code == 200
                    assert (await cliente.post("/mock/escenarios/respuesta-lenta")).status_code == 200
                    inicio = monotonic()
                    async with asyncio.TaskGroup() as grupo:
                        lectura = grupo.create_task(cliente.get("/mock/sensores"))
                        await asyncio.wait_for(recibida.wait(), timeout=2)
                        control = await cliente.get("/mock/escenarios", timeout=1)
                        assert control.json()["activo"] == "respuesta-lenta"
                        assert not lectura.done()
                        with pytest.raises(httpx.ReadTimeout):
                            await cliente.get("/mock/sensor/S1-001/estado", timeout=2)
                        assert (await cliente.post("/mock/escenarios/normal", timeout=1)).status_code == 200
                        recuperada = await cliente.get("/mock/sensor/S1-001/estado", timeout=1)
                        assert recuperada.json()["estado"] == "LIBRE"
                    assert lectura.result().status_code == 200
                    assert len(lectura.result().json()) == 7
                    assert monotonic() - inicio >= 2.9
            finally:
                servidor.should_exit = True
                await asyncio.wait_for(tarea, timeout=7)

    asyncio.run(comprobar())
