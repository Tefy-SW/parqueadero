from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Espacio, EventoBrazo
from ..schemas import EventoBrazoOut
from ..services import brazo

router = APIRouter(prefix="/api/brazo", tags=["Brazo automatico"])
EspacioId = Annotated[int, Path(gt=0)]


def _espacio(db, espacio_id):
    e = db.get(Espacio, espacio_id)
    if e is None:
        raise HTTPException(404, "Espacio no encontrado")
    return e


@router.get("/eventos", response_model=list[EventoBrazoOut])
def eventos(limit: Annotated[int, Query(ge=1, le=200)] = 30, db: Session = Depends(get_db)):
    return db.query(EventoBrazo).order_by(EventoBrazo.id.desc()).limit(limit).all()


@router.post("/{espacio_id}/abrir")
def abrir_manual(espacio_id: EspacioId, db: Session = Depends(get_db)):
    brazo.abrir_brazo(db, _espacio(db, espacio_id), "MANUAL")
    return {"mensaje": "Brazo abierto (se cerrara automaticamente)"}


@router.post("/{espacio_id}/cerrar")
def cerrar_manual(espacio_id: EspacioId, db: Session = Depends(get_db)):
    if not brazo.cerrar_brazo(db, _espacio(db, espacio_id), "cierre manual"):
        raise HTTPException(503, "Cierre sin confirmar. Se reintentará automáticamente")
    return {"mensaje": "Brazo cerrado"}
