"""Cliente HTTP del Mock (App 2). Lleva la cuenta de fallos para saber si esta 'online'."""
import logging
from datetime import datetime, timezone

import httpx

from ..config import settings

log = logging.getLogger("appweb.mock")


class MockError(Exception):
    """Respuesta 4xx del Mock (peticion invalida)."""


class MockNoDisponible(MockError):
    """El Mock no responde o responde 5xx (caido, desconectado, en falla)."""


class MockClient:
    def __init__(self):
        self.online = False
        self.fallos = 0
        self.ultimo_ok = None
        self._http = httpx.Client(base_url=settings.MOCK_URL, timeout=settings.MOCK_TIMEOUT)

    def _fallo(self, motivo):
        self.fallos += 1
        if self.fallos >= settings.MOCK_FALLOS_MAX and self.online:
            self.online = False
            log.error("Mock marcado como NO DISPONIBLE tras %s fallos: %s", self.fallos, motivo)

    def _call(self, metodo, ruta):
        try:
            r = self._http.request(metodo, ruta)
            r.raise_for_status()
            data = r.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500:
                raise MockError(f"{exc.response.status_code}: {exc.response.text}") from exc
            self._fallo(exc)
            raise MockNoDisponible(str(exc)) from exc
        except (httpx.HTTPError, ValueError) as exc:
            self._fallo(exc)
            raise MockNoDisponible(str(exc)) from exc
        self.fallos = 0
        self.ultimo_ok = datetime.now(timezone.utc)
        if not self.online:
            self.online = True
            log.info("Mock disponible")
        return data

    def listar_sensores(self):
        return self._call("GET", "/mock/sensores")

    def estado(self, puesto):
        return self._call("GET", f"/mock/sensor/{puesto}/estado")

    def abrir_brazo(self, puesto):
        return self._call("POST", f"/mock/brazo/{puesto}/abrir")

    def cerrar_brazo(self, puesto):
        return self._call("POST", f"/mock/brazo/{puesto}/cerrar")


mock = MockClient()
