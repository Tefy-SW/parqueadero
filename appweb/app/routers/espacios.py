from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import PositiveInt
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import DESCONOCIDO, LIBRE, OCUPADO, Espacio, EventoBrazo, RegistroParqueo
from ..schemas import EspacioCreate, EspacioOut, EspacioUpdate

router = APIRouter(prefix="/api/espacios", tags=["Espacios"])


def _get(db, espacio_id):
    e = db.get(Espacio, espacio_id)
    if not e:
        raise HTTPException(404, "Espacio no encontrado")
    return e


@router.get("", response_model=list[EspacioOut])
def listar(
    zona: Optional[str] = Query(None, min_length=1, max_length=10, pattern=r"\S"),
    estado: Optional[str] = None,
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    q = db.query(Espacio)
    if zona:
        q = q.filter(Espacio.zona == zona.strip())
    if estado is not None:
        if estado.upper() not in (LIBRE, OCUPADO, DESCONOCIDO):
            raise HTTPException(422, "Estado inválido. Use LIBRE, OCUPADO o DESCONOCIDO")
        q = q.filter(Espacio.estado == estado.upper())
    return q.order_by(Espacio.id).offset(offset).limit(limit).all()


@router.get("/{espacio_id}", response_model=EspacioOut)
def obtener(espacio_id: PositiveInt, db: Session = Depends(get_db)):
    return _get(db, espacio_id)


def _campos(datos):
    campos = {k: v.strip() for k, v in datos.model_dump(exclude_none=True).items()}
    if not campos:
        raise HTTPException(422, "Indique zona o mock_sensor_id")
    for campo, valor in campos.items():
        limite = getattr(Espacio, campo).type.length
        if not 1 <= len(valor) <= limite:
            raise HTTPException(422, f"{campo} debe tener entre 1 y {limite} caracteres")
    return campos


def _confirmar(db):
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Ya existe un espacio con ese sensor") from exc


@router.post("", response_model=EspacioOut, status_code=201)
def crear(datos: EspacioCreate, db: Session = Depends(get_db)):
    e = Espacio(**_campos(datos))
    db.add(e)
    _confirmar(db)
    return e


@router.put("/{espacio_id}", response_model=EspacioOut)
def actualizar(espacio_id: PositiveInt, datos: EspacioUpdate, db: Session = Depends(get_db)):
    e = _get(db, espacio_id)
    for campo, valor in _campos(datos).items():
        setattr(e, campo, valor)
    _confirmar(db)
    return e


@router.delete("/{espacio_id}", status_code=204)
def eliminar(espacio_id: PositiveInt, db: Session = Depends(get_db)):
    e = _get(db, espacio_id)
    if db.query(RegistroParqueo).filter(RegistroParqueo.espacio_id == espacio_id).first():
        raise HTTPException(409, "El espacio tiene registros historicos; no se puede eliminar")
    if db.query(EventoBrazo).filter_by(espacio_id=espacio_id).first():
        raise HTTPException(409, "El espacio tiene eventos de brazo asociados")
    db.delete(e)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "El espacio tiene historial asociado") from exc
