import hashlib
import logging
import os
import time
from pathlib import Path

from alembic import command
from alembic.config import Config

from sqlalchemy.exc import OperationalError

from .config import generar_puestos, settings
from .database import SessionLocal
from .models import Espacio, Usuario

log = logging.getLogger("appweb.seed")


def hash_password(password: str, salt: bytes = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 120_000)
    return f"{salt.hex()}${digest.hex()}"


def init_db(reintentos: int = 30):
    for intento in range(1, reintentos + 1):
        try:
            configuracion = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
            command.upgrade(configuracion, "head")
            break
        except OperationalError:
            log.warning("BDD no lista (%s/%s)", intento, reintentos)
            time.sleep(2)
    else:
        raise RuntimeError("No fue posible conectar con la base de datos")
    with SessionLocal() as db:
        if db.query(Espacio).count() == 0:
            db.add_all(Espacio(zona=z, mock_sensor_id=p) for p, z in generar_puestos(settings.TOTAL_ESPACIOS, settings.ZONAS))
            log.info("sembrados %s espacios", settings.TOTAL_ESPACIOS)
        if db.query(Usuario).count() == 0:   # SOLO DEMO: cambiar en produccion
            db.add_all([Usuario(username="admin", password_hash=hash_password("admin123"), rol="admin"),
                        Usuario(username="portero", password_hash=hash_password("portero123"), rol="portero")])
        db.commit()
