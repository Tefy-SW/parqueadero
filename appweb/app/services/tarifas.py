import math
from datetime import datetime, timezone, timedelta
from typing import Optional

from ..config import settings


def aware(dt: datetime) -> datetime:
    """SQLite devuelve fechas sin zona; las tratamos como UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def calcular_tarifa(entrada: datetime, salida: Optional[datetime] = None, *, tarifa_hora=None,
                    gracia=None, fraccion=None, tipo_vehiculo="auto", multiplicadores=None,
                    tarifa_nocturna=None, inicio_noche=22, fin_noche=6,
                    tope_diario=None) -> tuple[int, float]:
    """Devuelve (minutos, costo). Gracia gratis; luego se cobra por fracciones completas."""
    tarifa_hora = settings.TARIFA_HORA if tarifa_hora is None else tarifa_hora
    gracia = settings.MINUTOS_GRATIS if gracia is None else gracia
    fraccion = settings.FRACCION_MIN if fraccion is None else fraccion
    salida = salida or datetime.now(timezone.utc)
    minutos = max(0, math.ceil((aware(salida) - aware(entrada)).total_seconds() / 60))
    if minutos <= gracia:
        return minutos, 0.0
    multiplicadores = multiplicadores or {"auto": 1.0}
    if tipo_vehiculo not in multiplicadores:
        raise ValueError(f"Tipo de vehiculo desconocido: {tipo_vehiculo}")
    if fraccion <= 0 or (tope_diario is not None and tope_diario < 0):
        raise ValueError("Fraccion y tope diario invalidos")
    factor = multiplicadores[tipo_vehiculo]
    if tarifa_nocturna is not None or tope_diario is not None:
        actual = aware(entrada)
        fin = aware(salida)
        total = 0.0
        bloque_anterior = -1
        acumulado = 0.0
        while actual < fin:
            siguiente = min(actual + timedelta(minutes=fraccion), fin)
            hora = actual.hour
            nocturno = hora >= inicio_noche or hora < fin_noche if inicio_noche > fin_noche else inicio_noche <= hora < fin_noche
            precio = tarifa_nocturna if nocturno and tarifa_nocturna is not None else tarifa_hora
            cargo = precio * factor * fraccion / 60
            if tope_diario is not None:
                # El tope se aplica a cada bloque consecutivo de 24 horas desde la entrada.
                bloque = int((actual - aware(entrada)).total_seconds() // 86400)
                if bloque != bloque_anterior:
                    acumulado = 0.0
                    bloque_anterior = bloque
                cargo = min(cargo, max(0.0, tope_diario - acumulado))
                acumulado += cargo
            total += cargo
            actual = siguiente
        return minutos, round(total, 2)
    fracciones = math.ceil(minutos / fraccion)
    return minutos, round(fracciones * tarifa_hora * factor * fraccion / 60, 2)
