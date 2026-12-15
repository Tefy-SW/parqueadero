from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Espacio, RegistroParqueo
from ..schemas import EspacioCreate, EspacioOut, EspacioUpdate

router = APIRouter(prefix="/api/espacios", tags=["Espacios"])


def _get(db, espacio_id):
    e = db.get(Espacio, espacio_id)
    if not e:
        raise HTTPException(404, "Espacio no encontrado")
    return e


@router.get("", response_model=list[EspacioOut])
def listar(zona: Optional[str] = None, estado: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(Espacio)
    if zona:
        q = q.filter(Espacio.zona == zona)
    if estado:
        q = q.filter(Espacio.estado == estado.upper())
    return q.order_by(Espacio.id).all()


@router.get("/{espacio_id}", response_model=EspacioOut)
def obtener(espacio_id: int, db: Session = Depends(get_db)):
    return _get(db, espacio_id)


@router.post("", response_model=EspacioOut, status_code=201)
def crear(datos: EspacioCreate, db: Session = Depends(get_db)):
    if db.query(Espacio).filter(Espacio.mock_sensor_id == datos.mock_sensor_id).first():
        raise HTTPException(409, "Ya existe un espacio con ese sensor")
    e = Espacio(zona=datos.zona, mock_sensor_id=datos.mock_sensor_id)
    db.add(e)
    db.commit()
    return e


@router.put("/{espacio_id}", response_model=EspacioOut)
def actualizar(espacio_id: int, datos: EspacioUpdate, db: Session = Depends(get_db)):
    e = _get(db, espacio_id)
    for campo, valor in datos.model_dump(exclude_none=True).items():
        setattr(e, campo, valor)
    db.commit()
    return e


@router.delete("/{espacio_id}", status_code=204)
def eliminar(espacio_id: int, db: Session = Depends(get_db)):
    e = _get(db, espacio_id)
    if db.query(RegistroParqueo).filter(RegistroParqueo.espacio_id == espacio_id).first():
        raise HTTPException(409, "El espacio tiene registros historicos; no se puede eliminar")
    db.delete(e)
    db.commit()
