"""Contratos HTTP de App2 y disponibilidad observada por este proceso."""
import logging
from datetime import datetime, timezone
from threading import Lock
from urllib.parse import quote

import httpx

from ..config import settings

log = logging.getLogger("appweb.mock")


class MockError(Exception):
    """Orden rechazada o respuesta incompatible con el contrato."""


class MockNoDisponible(MockError):
    """Transporte interrumpido o error del servidor."""


class LecturaParcial(MockError):
    def __init__(self, fiables):
        super().__init__("Inventario incompleto, duplicado o inválido")
        self.fiables = fiables


def _validar(data, campo, estados, puesto=None):
    if not isinstance(data, dict):
        raise MockError("Se esperaba un objeto JSON")
    clave = data.get("puesto")
    if not isinstance(clave, str) or not clave.strip() or (puesto is not None and clave != puesto):
        raise MockError(f"Identificador incorrecto para {puesto!r}")
    if data.get(campo) not in estados:
        raise MockError(f"Estado inválido en {campo} para {clave}")
    return data


def _sensor(data, puesto=None):
    _validar(data, "estado", ("LIBRE", "OCUPADO"), puesto)
    if not isinstance(data.get("zona"), str) or not data["zona"].strip():
        raise MockError("Zona de sensor inválida")
    try:
        fecha = datetime.fromisoformat(data["actualizado"])
        if fecha.tzinfo is None:
            raise ValueError("fecha sin zona horaria")
    except (KeyError, ValueError, TypeError) as exc:
        raise MockError("Fecha de actualización inválida") from exc
    return data


def _inventario(data, esperados):
    if not isinstance(data, list):
        raise MockError("Se esperaba una lista de sensores")
    fiables, vistos = {}, set()
    parcial = False
    for fila in data:
        try:
            _sensor(fila)
            valida = True
        except MockError:
            parcial = True
            valida = False
        clave = fila.get("puesto") if isinstance(fila, dict) else None
        if not isinstance(clave, str):
            continue
        if clave in vistos:
            fiables.pop(clave, None)
            parcial = True
        elif valida:
            fiables[clave] = fila
        vistos.add(clave)
    if parcial or (esperados is not None and not esperados.issubset(fiables)):
        raise LecturaParcial(list(fiables.values()))
    return data


class MockClient:
    def __init__(self, transport=None):
        self.online = False
        self.fallos = 0
        self.ultimo_ok = None
        self._lock = Lock()
        self._http = httpx.Client(base_url=settings.MOCK_URL, timeout=settings.MOCK_TIMEOUT,
                                  transport=transport)

    def _fallo(self, motivo):
        with self._lock:
            self.fallos += 1
            if self.fallos >= settings.MOCK_FALLOS_MAX:
                self.online = False
            log.warning("Fallo del Mock (%d): %s", self.fallos, motivo)

    def _call(self, metodo, ruta, validar):
        try:
            r = self._http.request(metodo, ruta)
            r.raise_for_status()
            data = validar(r.json())
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500:
                log.warning("%s %s rechazado: HTTP %d", metodo, ruta, exc.response.status_code)
                raise MockError(f"HTTP {exc.response.status_code} en {ruta}") from exc
            self._fallo(exc)
            raise MockNoDisponible(str(exc)) from exc
        except httpx.HTTPError as exc:
            self._fallo(f"{ruta}: {exc}")
            raise MockNoDisponible(str(exc)) from exc
        except (ValueError, MockError) as exc:
            self._fallo(f"{ruta}: {exc}")
            if isinstance(exc, MockError):
                raise
            raise MockError(f"JSON inválido en {ruta}") from exc
        with self._lock:
            if not self.online:
                log.info("Mock disponible")
            self.online = True
            self.fallos = 0
            self.ultimo_ok = datetime.now(timezone.utc)
        return data

    def listar_sensores(self, esperados=None):
        return self._call("GET", "/mock/sensores", lambda data: _inventario(data, esperados))

    def estado(self, puesto):
        return self._call("GET", f"/mock/sensor/{quote(puesto, safe='')}/estado",
                          lambda data: _sensor(data, puesto))

    def _brazo(self, puesto, accion, estados):
        metodo = "GET" if accion == "estado" else "POST"
        return self._call(metodo, f"/mock/brazo/{quote(puesto, safe='')}/{accion}",
                          lambda data: _validar(data, "estado_brazo", estados, puesto))

    def estado_brazo(self, puesto):
        return self._brazo(puesto, "estado", ("ABIERTO", "CERRADO"))

    def abrir_brazo(self, puesto):
        return self._brazo(puesto, "abrir", ("ABIERTO",))

    def cerrar_brazo(self, puesto):
        return self._brazo(puesto, "cerrar", ("CERRADO",))


mock = MockClient()
