from datetime import datetime, timedelta, timezone

from app.services.tarifas import calcular_tarifa

T0 = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)


def test_gracia_es_gratis():
    assert calcular_tarifa(T0, T0 + timedelta(minutes=4), tarifa_hora=1, gracia=5, fraccion=15) == (4, 0.0)


def test_cobra_por_fracciones_completas():
    # 16 min => 2 fracciones de 15 => 0.50 con tarifa 1.00/h
    assert calcular_tarifa(T0, T0 + timedelta(minutes=16), tarifa_hora=1, gracia=5, fraccion=15) == (16, 0.5)


def test_una_hora_exacta():
    assert calcular_tarifa(T0, T0 + timedelta(hours=1), tarifa_hora=1, gracia=5, fraccion=15)[1] == 1.0
