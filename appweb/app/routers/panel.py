from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..services import conteo

router = APIRouter(prefix="/api/panel", tags=["Panel / Monitoreo"])


@router.get("/resumen")
def resumen(db: Session = Depends(get_db)):
    """Contadores para Porteria (Total/Disponibles/Ocupados) y Dashboard (P total/Ocupados/Libres)."""
    return conteo.resumen(db)


@router.get("/plano")
def plano(db: Session = Depends(get_db)):
    """Estado de cada celda/sensor para dibujar el plano por zonas (S1, S2, S3)."""
    return conteo.plano(db)
