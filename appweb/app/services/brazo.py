"""Control del brazo automatico. REGLA DE SEGURIDAD: el brazo solo se abre con confirmacion
del Mock; si el Mock no responde o el sensor contradice la operacion, el brazo NO se abre."""
import logging
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..models import LIBRE, OCUPADO, Espacio, EventoBrazo
from .mock_client import MockError, MockNoDisponible, mock
from .tarifas import aware

log = logging.getLogger("appweb.brazo")


def registrar(db: Session, accion: str, espacio_id, detalle: str = ""):
    db.add(EventoBrazo(espacio_id=espacio_id, accion=accion, detalle=detalle[:255]))
    db.commit()
    log.info("evento brazo | %s | espacio=%s | %s", accion, espacio_id, detalle)


def _denegar(db, espacio_id, motivo, detalle, status, mensaje):
    db.rollback()   # descarta cualquier cambio pendiente (p. ej. un registro de entrada sin brazo)
    registrar(db, "ABRIR_DENEGADO", espacio_id, f"{motivo}: {detalle}")
    raise HTTPException(status, mensaje)


def abrir_brazo(db: Session, espacio: Espacio, motivo: str):
    """motivo: ENTRADA (exige sensor LIBRE) | SALIDA | MANUAL."""
    espacio_id, puesto = espacio.id, espacio.mock_sensor_id
    try:
        if motivo == "ENTRADA":
            lectura = mock.estado(puesto)
            if lectura["estado"] != LIBRE:
                _denegar(db, espacio_id, motivo, f"sensor {puesto} reporta {lectura['estado']}", 409,
                         f"El puesto {puesto} no esta libre segun el sensor")
        resp = mock.abrir_brazo(puesto)
    except MockNoDisponible as exc:
        _denegar(db, espacio_id, motivo, f"Mock no disponible ({exc})", 503,
                 "Simulador de sensores no disponible: el brazo permanece cerrado")
    except MockError as exc:
        _denegar(db, espacio_id, motivo, f"Mock rechazo la orden ({exc})", 502, "El Mock rechazo la orden")
    if resp.get("estado_brazo") != "ABIERTO":
        _denegar(db, espacio_id, motivo, "sin confirmacion de apertura", 502, "El brazo no confirmo la apertura")

    espacio = db.get(Espacio, espacio_id)
    espacio.brazo_abierto, espacio.brazo_motivo = True, motivo
    espacio.brazo_abierto_desde = datetime.now(timezone.utc)
    registrar(db, "ABRIR", espacio_id, f"{motivo}: brazo {puesto} abierto y confirmado")


def cerrar_brazo(db: Session, espacio: Espacio, razon: str) -> bool:
    try:
        mock.cerrar_brazo(espacio.mock_sensor_id)
    except MockError as exc:
        log.warning("no se pudo cerrar el brazo %s (se reintenta): %s", espacio.mock_sensor_id, exc)
        return False
    espacio.brazo_abierto, espacio.brazo_motivo, espacio.brazo_abierto_desde = False, None, None
    registrar(db, "CERRAR", espacio.id, f"brazo {espacio.mock_sensor_id} cerrado: {razon}")
    return True


def procesar_cierres(db: Session):
    """Cierra automaticamente: entrada -> sensor OCUPADO; salida -> sensor LIBRE; o por timeout."""
    ahora = datetime.now(timezone.utc)
    for e in db.query(Espacio).filter(Espacio.brazo_abierto.is_(True)).all():
        desde = aware(e.brazo_abierto_desde) if e.brazo_abierto_desde else None
        transcurrido = (ahora - desde).total_seconds() if desde else float("inf")
        if e.brazo_motivo == "ENTRADA" and e.estado == OCUPADO:
            razon = "vehiculo detectado en el puesto"
        elif e.brazo_motivo == "SALIDA" and e.estado == LIBRE:
            razon = "el vehiculo salio del puesto"
        elif transcurrido > settings.BRAZO_TIMEOUT:
            razon = f"timeout de {settings.BRAZO_TIMEOUT}s"
        else:
            continue
        cerrar_brazo(db, e, razon)
