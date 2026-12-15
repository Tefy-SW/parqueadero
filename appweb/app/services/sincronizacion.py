"""Bucle que lee los sensores del Mock, actualiza la BDD y cierra brazos. Es la unica fuente
del estado LIBRE/OCUPADO. Si el Mock cae, los puestos pasan a DESCONOCIDO (estado seguro)."""
import asyncio
import logging

from sqlalchemy import update

from ..config import settings
from ..database import SessionLocal
from ..models import DESCONOCIDO, Espacio, EventoBrazo, ahora
from .brazo import procesar_cierres
from .mock_client import MockError, mock

log = logging.getLogger("appweb.sync")


def aplicar_estados(sensores):
    with SessionLocal() as db:
        mapa = {e.mock_sensor_id: e for e in db.query(Espacio).all()}
        for s in sensores:
            e = mapa.get(s["puesto"])
            if e and e.estado != s["estado"]:
                e.estado, e.actualizado_en = s["estado"], ahora()
        db.commit()
        procesar_cierres(db)


def registrar_cambio(online: bool, previo):
    with SessionLocal() as db:
        if online:
            accion, detalle = "MOCK_RECUPERADO", "Se restablecio la comunicacion con el Mock"
        else:
            accion, detalle = "MOCK_DESCONECTADO", "Mock sin respuesta: puestos en estado DESCONOCIDO, brazos bloqueados"
            db.execute(update(Espacio).values(estado=DESCONOCIDO))
        db.add(EventoBrazo(espacio_id=None, accion=accion, detalle=detalle))
        db.commit()
    (log.info if online else log.error)("%s", detalle)


async def bucle_sincronizacion():
    previo = None
    while True:
        try:
            sensores = await asyncio.to_thread(mock.listar_sensores)
            await asyncio.to_thread(aplicar_estados, sensores)
        except MockError:
            pass                      # ya contado en mock_client; el estado se evalua abajo
        except Exception:             # nunca matar el bucle
            log.exception("error inesperado en la sincronizacion")
        if mock.online != previo:
            try:
                await asyncio.to_thread(registrar_cambio, mock.online, previo)
            except Exception:
                log.exception("no se pudo registrar el cambio de estado del Mock")
            previo = mock.online
        await asyncio.sleep(settings.SYNC_INTERVAL)
