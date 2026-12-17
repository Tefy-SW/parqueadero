import re
from datetime import date, datetime, time, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import PositiveInt, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from ..database import get_db
from ..models import LIBRE, OCUPADO, Espacio, RegistroParqueo
from ..schemas import EntradaIn, RegistroOut, RegistroUpdate, SalidaOut, TarifaOut
from ..services import brazo, pagos_client
from ..services.tarifas import calcular_tarifa

router = APIRouter(prefix="/api/registros", tags=["Registros de parqueo"])


def _get(db, registro_id):
    r = db.get(RegistroParqueo, registro_id)
    if not r:
        raise HTTPException(404, "Registro no encontrado")
    return r


def _reservados(db):
    return db.query(RegistroParqueo.espacio_id).filter(RegistroParqueo.fecha_salida.is_(None))


def _elegir_espacio(db, espacio_id):
    if espacio_id is not None:
        e = db.query(Espacio).filter(Espacio.id == espacio_id).with_for_update().first()
        if not e:
            raise HTTPException(404, "Espacio no encontrado")
        if e.estado == OCUPADO:
            raise HTTPException(409, f"El puesto {e.mock_sensor_id} esta ocupado")
        if db.query(RegistroParqueo).filter(RegistroParqueo.espacio_id == e.id,
                                             RegistroParqueo.fecha_salida.is_(None)).first():
            raise HTTPException(409, f"El puesto {e.mock_sensor_id} ya esta asignado a otro vehiculo")
        if e.estado != LIBRE:
            raise HTTPException(409, "El puesto no tiene lectura de sensor disponible")
        return e
    e = (db.query(Espacio).filter(Espacio.estado == LIBRE, ~Espacio.id.in_(_reservados(db)))
         .order_by(Espacio.id).with_for_update(skip_locked=True).first())
    if not e:
        raise HTTPException(409, "No hay puestos disponibles (o no hay lectura de sensores)")
    return e


def _placa(valor: str) -> str:
    valor = valor.strip()
    if not re.fullmatch(r"[A-Za-z]{2,3}-?(?:[0-9]{3,4}|[0-9]{2}[A-Za-z])", valor):
        raise HTTPException(422, "Placa inválida. Ejemplos válidos: ABC123, ABC-1234, QA-123 o ABC12D")
    return valor.upper().replace("-", "")


class EntradaValidada(EntradaIn):
    espacio_id: Optional[PositiveInt] = None
    validar = field_validator("placa")(_placa)


class CorreccionValidada(RegistroUpdate):
    validar = field_validator("placa")(_placa)


def _misma_placa(placa):
    # Los registros anteriores pueden conservar el guion.
    return func.replace(func.upper(RegistroParqueo.placa), "-", "") == placa


def _verificar_disponible(db, placa, excluir=None):
    q = db.query(RegistroParqueo).filter(_misma_placa(placa), RegistroParqueo.fecha_salida.is_(None))
    if excluir is not None:
        q = q.filter(RegistroParqueo.id != excluir)
    if q.first():
        raise HTTPException(409, f"La placa {placa} ya tiene un ingreso activo")


@router.get("", response_model=list[RegistroOut])
def listar(
    activos: Optional[bool] = None,
    placa: Optional[str] = None,
    zona: Optional[str] = Query(None, min_length=1, max_length=10, pattern=r"\S"),
    desde: Optional[date] = None,
    hasta: Optional[date] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """Filtra por fecha de entrada en UTC, incluyendo ambos días."""
    if desde and hasta and desde > hasta:
        raise HTTPException(422, "desde no puede ser posterior a hasta")
    q = db.query(RegistroParqueo).options(joinedload(RegistroParqueo.espacio))
    if zona:
        q = q.join(RegistroParqueo.espacio).filter(Espacio.zona == zona.strip())
    if desde:
        q = q.filter(RegistroParqueo.fecha_entrada >= datetime.combine(desde, time.min, timezone.utc))
    if hasta:
        q = q.filter(RegistroParqueo.fecha_entrada <= datetime.combine(hasta, time.max, timezone.utc))
    if activos is True:
        q = q.filter(RegistroParqueo.fecha_salida.is_(None))
    if activos is False:
        q = q.filter(RegistroParqueo.fecha_salida.isnot(None))
    if placa is not None:
        q = q.filter(_misma_placa(_placa(placa)))
    return q.order_by(RegistroParqueo.id.desc()).offset(offset).limit(limit).all()


@router.get("/{registro_id}", response_model=RegistroOut)
def obtener(registro_id: PositiveInt, db: Session = Depends(get_db)):
    return _get(db, registro_id)


@router.post("/entrada", response_model=RegistroOut, status_code=201)
def registrar_entrada(datos: EntradaValidada, db: Session = Depends(get_db)):
    placa = datos.placa
    _verificar_disponible(db, placa)
    espacio = _elegir_espacio(db, datos.espacio_id)
    reg = RegistroParqueo(placa=placa, espacio_id=espacio.id, fecha_entrada=datetime.now(timezone.utc))
    db.add(reg)
    db.flush()                                  # reserva el puesto dentro de la transaccion
    brazo.abrir_brazo(db, espacio, "ENTRADA")   # confirma con el Mock; si falla hace rollback del registro
    db.refresh(reg)
    return reg


@router.get("/{registro_id}/tarifa", response_model=TarifaOut)
def ver_tarifa(registro_id: PositiveInt, db: Session = Depends(get_db)):
    r = _get(db, registro_id)
    minutos, costo = calcular_tarifa(r.fecha_entrada, r.fecha_salida)
    return TarifaOut(minutos=minutos, costo=r.costo if r.costo is not None else costo)


@router.post("/{registro_id}/salida", response_model=SalidaOut)
def registrar_salida(registro_id: PositiveInt, db: Session = Depends(get_db)):
    reg = _get(db, registro_id)
    if reg.fecha_salida:
        raise HTTPException(409, "El registro ya tiene salida")
    ahora = datetime.now(timezone.utc)
    minutos, costo = calcular_tarifa(reg.fecha_entrada, ahora)
    referencia = None
    if costo > 0:
        try:
            referencia = pagos_client.cobrar(reg.id, reg.placa, costo)["referencia"]
        except pagos_client.PagoError as exc:
            raise HTTPException(502, f"Pago no aprobado, el brazo no se abre: {exc}")
    reg.fecha_salida, reg.costo, reg.referencia_pago = ahora, costo, referencia
    db.commit()
    try:
        brazo.abrir_brazo(db, reg.espacio, "SALIDA")
        abierto, mensaje = True, "Salida autorizada"
    except HTTPException as exc:
        abierto = False
        mensaje = f"Pago registrado pero el brazo no abrio ({exc.detail}). Reintente con POST /api/brazo/{reg.espacio_id}/abrir"
    db.refresh(reg)
    return SalidaOut(registro=RegistroOut.model_validate(reg), minutos=minutos, costo=costo,
                     brazo_abierto=abierto, mensaje=mensaje)


@router.patch("/{registro_id}", response_model=RegistroOut)
def corregir_placa(registro_id: PositiveInt, datos: CorreccionValidada, db: Session = Depends(get_db)):
    r = _get(db, registro_id)
    if r.fecha_salida is None:
        _verificar_disponible(db, datos.placa, excluir=r.id)
    r.placa = datos.placa
    db.commit()
    return r


@router.delete("/{registro_id}", status_code=204)
def eliminar(registro_id: PositiveInt, db: Session = Depends(get_db)):
    db.delete(_get(db, registro_id))
    db.commit()
