from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Espacio, EventoBrazo
from ..schemas import EventoBrazoOut
from ..services import brazo

router = APIRouter(prefix="/api/brazo", tags=["Brazo automatico"])


def _espacio(db, espacio_id):
    e = db.get(Espacio, espacio_id)
    if not e:
        raise HTTPException(404, "Espacio no encontrado")
    return e


@router.get("/eventos", response_model=list[EventoBrazoOut])
def eventos(limit: int = 30, db: Session = Depends(get_db)):
    return db.query(EventoBrazo).order_by(EventoBrazo.id.desc()).limit(min(limit, 200)).all()


@router.post("/{espacio_id}/abrir")
def abrir_manual(espacio_id: int, db: Session = Depends(get_db)):
    """Apertura manual desde porteria. Igual requiere que el Mock confirme la orden."""
    brazo.abrir_brazo(db, _espacio(db, espacio_id), "MANUAL")
    return {"mensaje": "Brazo abierto (se cerrara automaticamente)"}


@router.post("/{espacio_id}/cerrar")
def cerrar_manual(espacio_id: int, db: Session = Depends(get_db)):
    e = _espacio(db, espacio_id)
    if not brazo.cerrar_brazo(db, e, "cierre manual"):
        raise HTTPException(503, "No se pudo confirmar el cierre; se reintentara automaticamente")
    return {"mensaje": "Brazo cerrado"}
