from datetime import datetime, timedelta, timezone

from app.services.tarifas import calcular_tarifa

T0 = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
MULTIPLICADORES = {"auto": 1.0, "moto": 0.5, "camioneta": 1.5}


def test_tope_diario():
    assert calcular_tarifa(T0, T0 + timedelta(hours=3), tarifa_hora=2,
                          gracia=0, fraccion=60, tope_diario=3) == (180, 3.0)
    assert calcular_tarifa(T0, T0 + timedelta(hours=25), tarifa_hora=2,
                          gracia=0, fraccion=60, tope_diario=3) == (1500, 5.0)


def test_tarifa_nocturna():
    inicio = T0.replace(hour=21)
    assert calcular_tarifa(inicio, inicio + timedelta(hours=3), tarifa_hora=2,
                          tarifa_nocturna=1, gracia=0, fraccion=60) == (180, 4.0)


def test_tarifa_auto():
    assert calcular_tarifa(T0, T0 + timedelta(hours=1), tarifa_hora=2,
                          gracia=0, fraccion=60, tipo_vehiculo="auto",
                          multiplicadores=MULTIPLICADORES) == (60, 2.0)


def test_tarifa_moto():
    assert calcular_tarifa(T0, T0 + timedelta(hours=1), tarifa_hora=2,
                          gracia=0, fraccion=60, tipo_vehiculo="moto",
                          multiplicadores=MULTIPLICADORES) == (60, 1.0)


def test_tarifa_camioneta():
    assert calcular_tarifa(T0, T0 + timedelta(hours=1), tarifa_hora=2,
                          gracia=0, fraccion=60, tipo_vehiculo="camioneta",
                          multiplicadores=MULTIPLICADORES) == (60, 3.0)


def test_limite_gracia():
    assert calcular_tarifa(T0, T0 + timedelta(minutes=5), tarifa_hora=1,
                          gracia=5, fraccion=15) == (5, 0.0)
    assert calcular_tarifa(T0, T0 + timedelta(minutes=6), tarifa_hora=1,
                          gracia=5, fraccion=15) == (6, 0.25)


def test_fracciones():
    assert calcular_tarifa(T0, T0 + timedelta(minutes=15), tarifa_hora=1,
                          gracia=0, fraccion=15) == (15, 0.25)
    assert calcular_tarifa(T0, T0 + timedelta(minutes=16), tarifa_hora=1,
                          gracia=0, fraccion=15) == (16, 0.5)
