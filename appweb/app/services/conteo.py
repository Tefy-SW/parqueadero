from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import LIBRE, OCUPADO, DESCONOCIDO, Espacio, RegistroParqueo
from .mock_client import mock


def _activos(db):
    return {r.espacio_id: r.placa for r in db.query(RegistroParqueo).filter(RegistroParqueo.fecha_salida.is_(None))}


def resumen(db: Session) -> dict:
    """total / ocupados / libres (segun sensor) y disponibles (libres - reservados por un registro activo)."""
    filas = db.query(Espacio.zona, Espacio.estado, Espacio.id).all()
    activos = _activos(db)
    zonas, g = {}, {"total": 0, "ocupados": 0, "libres": 0, "desconocidos": 0, "reservados": 0}
    for zona, estado, eid in filas:
        z = zonas.setdefault(zona, {"total": 0, "ocupados": 0, "libres": 0, "desconocidos": 0, "reservados": 0})
        for d in (z, g):
            d["total"] += 1
            if estado == OCUPADO:
                d["ocupados"] += 1
            elif estado == LIBRE:
                d["libres"] += 1
                if eid in activos:
                    d["reservados"] += 1
            else:
                d["desconocidos"] += 1
    for d in [g, *zonas.values()]:
        d["disponibles"] = d["libres"] - d["reservados"]
    return {**g, "zonas": zonas, "mock_online": mock.online,
            "ultima_lectura": mock.ultimo_ok.isoformat() if mock.ultimo_ok else None}


def plano(db: Session) -> list[dict]:
    activos = _activos(db)
    return [{"id": e.id, "puesto": e.mock_sensor_id, "zona": e.zona, "estado": e.estado,
             "brazo_abierto": e.brazo_abierto, "reservado": e.id in activos, "placa": activos.get(e.id)}
            for e in db.query(Espacio).order_by(Espacio.id)]
