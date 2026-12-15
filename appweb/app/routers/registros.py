from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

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
    if espacio_id:
        e = db.query(Espacio).filter(Espacio.id == espacio_id).with_for_update().first()
        if not e:
            raise HTTPException(404, "Espacio no encontrado")
        if e.estado == OCUPADO:
            raise HTTPException(409, f"El puesto {e.mock_sensor_id} esta ocupado")
        if db.query(RegistroParqueo).filter(RegistroParqueo.espacio_id == e.id,
                                             RegistroParqueo.fecha_salida.is_(None)).first():
            raise HTTPException(409, f"El puesto {e.mock_sensor_id} ya esta asignado a otro vehiculo")
        return e
    e = (db.query(Espacio).filter(Espacio.estado == LIBRE, ~Espacio.id.in_(_reservados(db)))
         .order_by(Espacio.id).with_for_update(skip_locked=True).first())
    if not e:
        raise HTTPException(409, "No hay puestos disponibles (o no hay lectura de sensores)")
    return e


@router.get("", response_model=list[RegistroOut])
def listar(activos: Optional[bool] = None, placa: Optional[str] = None, limit: int = 100,
           db: Session = Depends(get_db)):
    q = db.query(RegistroParqueo)
    if activos is True:
        q = q.filter(RegistroParqueo.fecha_salida.is_(None))
    if activos is False:
        q = q.filter(RegistroParqueo.fecha_salida.isnot(None))
    if placa:
        q = q.filter(RegistroParqueo.placa == placa.strip().upper())
    return q.order_by(RegistroParqueo.id.desc()).limit(min(limit, 500)).all()


@router.get("/{registro_id}", response_model=RegistroOut)
def obtener(registro_id: int, db: Session = Depends(get_db)):
    return _get(db, registro_id)


@router.post("/entrada", response_model=RegistroOut, status_code=201)
def registrar_entrada(datos: EntradaIn, db: Session = Depends(get_db)):
    placa = datos.placa.strip().upper()
    if db.query(RegistroParqueo).filter(RegistroParqueo.placa == placa,
                                         RegistroParqueo.fecha_salida.is_(None)).first():
        raise HTTPException(409, f"La placa {placa} ya tiene un ingreso activo")
    espacio = _elegir_espacio(db, datos.espacio_id)
    reg = RegistroParqueo(placa=placa, espacio_id=espacio.id, fecha_entrada=datetime.now(timezone.utc))
    db.add(reg)
    db.flush()                                  # reserva el puesto dentro de la transaccion
    brazo.abrir_brazo(db, espacio, "ENTRADA")   # confirma con el Mock; si falla hace rollback del registro
    db.refresh(reg)
    return reg


@router.get("/{registro_id}/tarifa", response_model=TarifaOut)
def ver_tarifa(registro_id: int, db: Session = Depends(get_db)):
    r = _get(db, registro_id)
    minutos, costo = calcular_tarifa(r.fecha_entrada, r.fecha_salida)
    return TarifaOut(minutos=minutos, costo=r.costo if r.costo is not None else costo)


@router.post("/{registro_id}/salida", response_model=SalidaOut)
def registrar_salida(registro_id: int, db: Session = Depends(get_db)):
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
def corregir_placa(registro_id: int, datos: RegistroUpdate, db: Session = Depends(get_db)):
    r = _get(db, registro_id)
    r.placa = datos.placa.strip().upper()
    db.commit()
    return r


@router.delete("/{registro_id}", status_code=204)
def eliminar(registro_id: int, db: Session = Depends(get_db)):
    db.delete(_get(db, registro_id))
    db.commit()
