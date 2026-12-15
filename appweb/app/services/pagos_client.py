import httpx

from ..config import settings


class PagoError(Exception):
    pass


def cobrar(registro_id: int, placa: str, monto: float) -> dict:
    try:
        r = httpx.post(f"{settings.PAGOS_URL}/pagos", timeout=5,
                       json={"registro_id": registro_id, "placa": placa, "monto": monto})
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError as exc:
        raise PagoError(str(exc)) from exc
