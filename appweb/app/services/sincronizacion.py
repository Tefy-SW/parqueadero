"""Un lector por base PostgreSQL. SQLite admite un lector local por proceso."""
import asyncio
import logging
from threading import Event, Lock

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..config import settings
from ..database import engine
from ..models import DESCONOCIDO, Espacio, EventoBrazo, ahora
from .brazo import procesar_cierres
from .mock_client import LecturaParcial, MockError, mock

log = logging.getLogger("appweb.sync")
_LOCK_SYNC = 0x4252415A  # "BRAZ", reservado para este servicio en esta base
_local = Lock()


def _aplicar(db, fiables):
    estados = {s["puesto"]: s["estado"] for s in fiables}
    for e in db.scalars(select(Espacio).order_by(Espacio.id)):
        estado = estados.get(e.mock_sensor_id, DESCONOCIDO)
        if e.estado != estado:
            e.estado, e.actualizado_en = estado, ahora()


def _transicion(db, online):
    accion = "MOCK_RECUPERADO" if online else "MOCK_DESCONECTADO"
    ultima = db.scalar(select(EventoBrazo.accion).where(EventoBrazo.espacio_id.is_(None),
                       EventoBrazo.accion.in_(("MOCK_RECUPERADO", "MOCK_DESCONECTADO")))
                       .order_by(EventoBrazo.id.desc()).limit(1))
    if ultima != accion:
        db.add(EventoBrazo(accion=accion, detalle="Inventario disponible" if online
                           else "Inventario sin respuesta confiable"))
        log.info("%s", accion)


def _ciclo(db, fallos, reconciliar, detener):
    esperados = set(db.scalars(select(Espacio.mock_sensor_id)))
    db.commit()
    muestra = ahora()
    try:
        sensores = mock.listar_sensores(esperados)
    except LecturaParcial as exc:
        # Cada identificador ambiguo o ausente pasa a DESCONOCIDO en esta misma muestra.
        sensores = exc.fiables
        fallos += 1
    except MockError:
        fallos += 1
        sensores = [] if fallos >= settings.MOCK_FALLOS_MAX else None
    else:
        reconciliar |= fallos > 0
        fallos = 0
    if sensores is not None:
        _aplicar(db, sensores)
    if fallos == 0 or fallos >= settings.MOCK_FALLOS_MAX:
        _transicion(db, fallos == 0)
    db.commit()
    if fallos == 0:
        completo = procesar_cierres(db, reconciliar, detener, muestra)
        reconciliar = not completo
    else:
        procesar_cierres(db, detener=detener, muestra=muestra, usar_sensor=bool(sensores))
    return fallos, reconciliar


def _lider(detener):
    with engine.connect() as conexion:
        pg = conexion.dialect.name == "postgresql"
        if pg:
            try:
                adquirido = conexion.scalar(text("SELECT pg_try_advisory_lock(:clave)"), {"clave": _LOCK_SYNC})
                conexion.commit()
            except Exception:
                conexion.invalidate()
                raise
        else:
            adquirido = _local.acquire(blocking=False)
        if not adquirido:
            return
        try:
            fallos, reconciliar = 0, True
            while not detener.is_set():
                with Session(bind=conexion) as db:
                    fallos, reconciliar = _ciclo(db, fallos, reconciliar, detener)
                detener.wait(settings.SYNC_INTERVAL)
        finally:
            if pg:
                # Descartar la conexión física libera el lock, incluso con la transacción abortada.
                conexion.invalidate()
            else:
                _local.release()


async def bucle_sincronizacion():
    detener = Event()
    while settings.RUN_SYNC:
        tarea = asyncio.create_task(asyncio.to_thread(_lider, detener))
        try:
            await asyncio.shield(tarea)
        except asyncio.CancelledError:
            detener.set()
            try:
                await tarea
            except Exception:
                log.exception("Error del lector durante la cancelación")
            raise
        except Exception:
            log.exception("Ciclo interrumpido; se disputará nuevamente el liderazgo")
        await asyncio.sleep(settings.SYNC_INTERVAL)
