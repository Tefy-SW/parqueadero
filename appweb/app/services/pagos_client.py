import httpx
import time

from ..config import settings


class PagoError(Exception):
    pass


def cobrar(registro_id: int, placa: str, monto: float) -> dict:
    for intento in range(3):
        try:
            r = httpx.post(f"{settings.PAGOS_URL}/pagos", timeout=5,
                           json={"registro_id": registro_id, "placa": placa, "monto": monto})
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (429, 502, 503, 504) or intento == 2:
                raise PagoError(str(exc)) from exc
        except httpx.RequestError as exc:
            if intento == 2:
                raise PagoError(str(exc)) from exc
        time.sleep(0.2 * (intento + 1))
