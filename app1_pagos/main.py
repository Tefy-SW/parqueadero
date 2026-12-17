"""App 1 - Servicio externo de pagos / facturacion (simulado, en memoria)."""
import logging
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s [pagos] %(levelname)s %(message)s")
log = logging.getLogger("pagos")

app = FastAPI(title="App 1 - Pagos y facturacion")
PAGOS: dict[str, dict] = {}
POR_REGISTRO: dict[int, str] = {}
ESTADO = {"falla": False}


class PagoIn(BaseModel):
    registro_id: int
    placa: str
    monto: float = Field(ge=0)


@app.post("/pagos", status_code=201)
def cobrar(pago: PagoIn):
    if pago.registro_id in POR_REGISTRO:
        anterior = PAGOS[POR_REGISTRO[pago.registro_id]]
        if anterior["placa"] != pago.placa or anterior["monto"] != pago.monto:
            raise HTTPException(409, "El registro ya tiene un pago con datos diferentes")
        return anterior
    if ESTADO["falla"]:
        raise HTTPException(503, "Pasarela de pagos en falla simulada")
    referencia = f"FAC-{uuid.uuid4().hex[:10].upper()}"
    PAGOS[referencia] = {**pago.model_dump(), "referencia": referencia, "estado": "APROBADO",
                         "fecha": datetime.now(timezone.utc).isoformat()}
    POR_REGISTRO[pago.registro_id] = referencia
    log.info("pago aprobado %s placa=%s monto=%.2f", referencia, pago.placa, pago.monto)
    return PAGOS[referencia]


@app.get("/pagos")
def listar():
    return list(PAGOS.values())


@app.get("/facturas/{referencia}")
def factura(referencia: str):
    if referencia not in PAGOS:
        raise HTTPException(404, "Factura no encontrada")
    return PAGOS[referencia]


@app.post("/pagos/falla/{activo}")
def simular_falla(activo: bool):
    ESTADO["falla"] = activo
    return ESTADO


@app.get("/health")
def health():
    return {"servicio": "pagos", "estado": "ok"}
