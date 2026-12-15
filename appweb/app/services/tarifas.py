import math
from datetime import datetime, timezone
from typing import Optional

from ..config import settings


def aware(dt: datetime) -> datetime:
    """SQLite devuelve fechas sin zona; las tratamos como UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def calcular_tarifa(entrada: datetime, salida: Optional[datetime] = None, *, tarifa_hora=None,
                    gracia=None, fraccion=None) -> tuple[int, float]:
    """Devuelve (minutos, costo). Gracia gratis; luego se cobra por fracciones completas."""
    tarifa_hora = settings.TARIFA_HORA if tarifa_hora is None else tarifa_hora
    gracia = settings.MINUTOS_GRATIS if gracia is None else gracia
    fraccion = settings.FRACCION_MIN if fraccion is None else fraccion
    salida = salida or datetime.now(timezone.utc)
    minutos = max(0, math.ceil((aware(salida) - aware(entrada)).total_seconds() / 60))
    if minutos <= gracia:
        return minutos, 0.0
    fracciones = math.ceil(minutos / fraccion)
    return minutos, round(fracciones * tarifa_hora * fraccion / 60, 2)
