"""Serializa órdenes por puesto y conserva la última confirmación del actuador."""
import logging

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import LIBRE, OCUPADO, Espacio, EventoBrazo, ahora
from .mock_client import MockError, MockNoDisponible, mock
from .tarifas import aware

log = logging.getLogger("appweb.brazo")
ACCIONES_FISICAS = ("ABRIR", "CERRAR", "CIERRE_PENDIENTE")


def _bloquear(db, espacio_id):
    consulta = (select(Espacio).where(Espacio.id == espacio_id).with_for_update()
                .execution_options(populate_existing=True))
    espacio = db.scalar(consulta)
    if espacio is None:
        raise HTTPException(404, "Espacio no encontrado")
    return espacio


def _ultima_orden(db, espacio_id):
    return db.scalar(select(EventoBrazo).where(EventoBrazo.espacio_id == espacio_id,
                     EventoBrazo.accion.in_(ACCIONES_FISICAS)).order_by(EventoBrazo.id.desc()).limit(1))


def _evento(db, accion, espacio_id, detalle):
    evento = EventoBrazo(espacio_id=espacio_id, accion=accion, detalle=detalle[:255])
    db.add(evento)
    log.info("%s | espacio=%s | %s", accion, espacio_id, detalle)
    return evento


def _denegar(db, espacio_id, motivo, detalle, status, pendiente=False, anterior=None):
    db.rollback()  # registrar_entrada ya hizo flush; registrar_salida ya confirmó el pago.
    _bloquear(db, espacio_id)
    if pendiente:
        ultima = _ultima_orden(db, espacio_id)
        if (ultima.id if ultima else None) == anterior:
            _evento(db, "CIERRE_PENDIENTE", espacio_id, detalle)
    _evento(db, "ABRIR_DENEGADO", espacio_id, f"{motivo}: {detalle}")
    db.commit()
    raise HTTPException(status, detalle)


def _confirmar_cierre(puesto):
    try:
        mock.cerrar_brazo(puesto)
        return True
    except MockError as exc:
        log.warning("Cierre sin confirmación para %s: %s", puesto, exc)
    try:
        return mock.estado_brazo(puesto)["estado_brazo"] == "CERRADO"
    except MockError:
        return False


def abrir_brazo(db: Session, espacio: Espacio, motivo: str):
    espacio = _bloquear(db, espacio.id)
    puesto, eid = espacio.mock_sensor_id, espacio.id
    ultima = _ultima_orden(db, eid)
    if motivo not in ("ENTRADA", "SALIDA", "MANUAL"):
        _denegar(db, eid, motivo, "Motivo de apertura inválido", 422)
    if espacio.brazo_abierto or (ultima and ultima.accion == "CIERRE_PENDIENTE"):
        _denegar(db, eid, motivo, "Hay una operación de brazo en curso", 409)
    if motivo == "ENTRADA":
        try:
            libre = mock.estado(puesto)["estado"] == LIBRE
        except MockError as exc:
            _denegar(db, eid, motivo, str(exc), 503 if isinstance(exc, MockNoDisponible) else 502)
        if not libre:
            _denegar(db, eid, motivo, f"El sensor {puesto} indica OCUPADO", 409)
    try:
        mock.abrir_brazo(puesto)
    except MockError as exc:
        try:
            cerrado = mock.estado_brazo(puesto)["estado_brazo"] == "CERRADO"
        except MockError:
            cerrado = False
        if not cerrado:
            cerrado = _confirmar_cierre(puesto)
        detalle = "Apertura sin confirmar. " + ("Cierre confirmado" if cerrado else "Cierre pendiente")
        _denegar(db, eid, motivo, detalle, 503 if isinstance(exc, MockNoDisponible) else 502,
                 pendiente=not cerrado, anterior=ultima.id if ultima else None)
    espacio.brazo_abierto, espacio.brazo_motivo = True, motivo
    espacio.brazo_abierto_desde = ahora()
    anterior = ultima.id if ultima else None
    evento = _evento(db, "ABRIR", eid, f"{motivo}: apertura confirmada")
    orden_id = None
    try:
        db.flush()
        orden_id = evento.id
        db.commit()
    except Exception:
        # Un COMMIT interrumpido puede tener resultado incierto. El cierre es idempotente.
        db.rollback()
        espacio = _bloquear(db, eid)
        vigente = _ultima_orden(db, eid)
        if (vigente.id if vigente else None) in (anterior, orden_id):
            cerrar_brazo(db, espacio, "compensación por error al confirmar la transacción")
        else:
            db.rollback()
        raise


def _guardar_cierre(db, espacio, razon, confirmado, ultima):
    if confirmado:
        espacio.brazo_abierto, espacio.brazo_motivo, espacio.brazo_abierto_desde = False, None, None
        if not ultima or ultima.accion != "CERRAR":
            _evento(db, "CERRAR", espacio.id, razon)
    elif not ultima or ultima.accion != "CIERRE_PENDIENTE":
        _evento(db, "CIERRE_PENDIENTE", espacio.id, razon)
    db.commit()
    return confirmado


def cerrar_brazo(db: Session, espacio: Espacio, razon: str) -> bool:
    espacio = _bloquear(db, espacio.id)
    ultima = _ultima_orden(db, espacio.id)
    return _guardar_cierre(db, espacio, razon, _confirmar_cierre(espacio.mock_sensor_id), ultima)


def procesar_cierres(db: Session, reconciliar=False, detener=None, muestra=None, usar_sensor=True):
    """Revalida bajo bloqueo cada candidato. La recuperación revisa también brazos sin evento."""
    consulta = select(Espacio.id).order_by(Espacio.id)
    if not reconciliar:
        ultimas = (select(func.max(EventoBrazo.id)).where(EventoBrazo.accion.in_(ACCIONES_FISICAS))
                   .group_by(EventoBrazo.espacio_id))
        pendientes = select(EventoBrazo.espacio_id).where(EventoBrazo.id.in_(ultimas),
                                                          EventoBrazo.accion == "CIERRE_PENDIENTE")
        consulta = consulta.where(Espacio.brazo_abierto.is_(True) | Espacio.id.in_(pendientes))
    ids = db.scalars(consulta).all()
    completo = True
    consultar_fisico = reconciliar
    for eid in ids:
        if detener and detener.is_set():
            return False
        e = _bloquear(db, eid)
        ultima = _ultima_orden(db, eid)
        pendiente = ultima and ultima.accion == "CIERRE_PENDIENTE"
        if consultar_fisico and not pendiente:
            try:
                fisico = mock.estado_brazo(e.mock_sensor_id)["estado_brazo"]
            except MockError:
                completo = False
                consultar_fisico = mock.online
                # El fallo del GET no debe aplazar un cierre ya exigible.
            else:
                if fisico == "CERRADO" and e.brazo_abierto:
                    _guardar_cierre(db, e, "cierre observado al reconciliar", True, ultima)
                    continue
                pendiente = fisico == "ABIERTO" and not e.brazo_abierto
        desde = aware(e.brazo_abierto_desde) if e.brazo_abierto_desde else None
        lectura_vigente = usar_sensor and (not muestra or not desde or muestra >= desde)
        if pendiente:
            razon = "reintento o apertura física sin autorización vigente"
        elif not e.brazo_abierto:
            db.rollback()
            continue
        elif lectura_vigente and e.brazo_motivo == "ENTRADA" and e.estado == OCUPADO:
            razon = "vehículo detectado en el puesto"
        elif lectura_vigente and e.brazo_motivo == "SALIDA" and e.estado == LIBRE:
            razon = "el vehículo salió del puesto"
        elif desde is None or (ahora() - desde).total_seconds() >= settings.BRAZO_TIMEOUT:
            razon = f"timeout de {settings.BRAZO_TIMEOUT}s"
        else:
            db.rollback()
            continue
        cerrar_brazo(db, e, razon)
    return completo
