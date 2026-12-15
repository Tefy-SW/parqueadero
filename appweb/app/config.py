import os


def _env(nombre, defecto):
    return os.getenv(nombre, defecto)


class Settings:
    DATABASE_URL = _env("DATABASE_URL", "postgresql+psycopg2://parking:parking@db:5432/parking")
    MOCK_URL = _env("MOCK_URL", "http://app2_mock:8002")
    PAGOS_URL = _env("PAGOS_URL", "http://app1_pagos:8001")
    TOTAL_ESPACIOS = int(_env("TOTAL_ESPACIOS", "200"))
    ZONAS = [z.strip() for z in _env("ZONAS", "S1,S2,S3").split(",")]
    TARIFA_HORA = float(_env("TARIFA_HORA", "1.00"))       # USD por hora
    MINUTOS_GRATIS = int(_env("MINUTOS_GRATIS", "5"))      # tiempo de gracia
    FRACCION_MIN = int(_env("FRACCION_MIN", "15"))         # se cobra por fracciones
    SYNC_INTERVAL = float(_env("SYNC_INTERVAL", "2"))      # seg entre lecturas al Mock
    MOCK_TIMEOUT = float(_env("MOCK_TIMEOUT", "2"))
    MOCK_FALLOS_MAX = int(_env("MOCK_FALLOS_MAX", "3"))    # fallos seguidos => Mock "caido"
    BRAZO_TIMEOUT = int(_env("BRAZO_TIMEOUT", "30"))       # seg antes de cerrar un brazo olvidado
    RUN_SYNC = _env("RUN_SYNC", "true").lower() == "true"


settings = Settings()


def generar_puestos(total, zonas):
    """Misma formula que el Mock: ids tipo S1-001 repartidos entre las zonas."""
    base, resto = divmod(total, len(zonas))
    puestos = []
    for i, zona in enumerate(zonas):
        n = base + (1 if i < resto else 0)
        puestos += [(f"{zona}-{k:03d}", zona) for k in range(1, n + 1)]
    return puestos
