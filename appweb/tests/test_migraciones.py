import os
from pathlib import Path
import subprocess
import sys

from sqlalchemy import create_engine, inspect, text


APPWEB = Path(__file__).resolve().parents[1]


def alembic(base, *argumentos):
    entorno = os.environ.copy()
    entorno["DATABASE_URL"] = f"sqlite:///{base.as_posix()}"
    subprocess.run(
        [sys.executable, "-m", "alembic", *argumentos],
        cwd=APPWEB, env=entorno, check=True, capture_output=True, text=True,
    )


def test_migracion_crea_tablas_y_puede_repetirse(tmp_path):
    base = tmp_path / "nueva.db"
    alembic(base, "upgrade", "head")
    alembic(base, "upgrade", "head")
    engine = create_engine(f"sqlite:///{base.as_posix()}")
    inspector = inspect(engine)
    assert {"espacios", "registros_parqueo", "eventos_brazo", "usuarios"}.issubset(inspector.get_table_names())
    assert "ix_registros_parqueo_fecha_salida" in {i["name"] for i in inspector.get_indexes("registros_parqueo")}
    with engine.connect() as conexion:
        assert conexion.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0002_fecha_salida"


def test_actualizacion_conserva_datos_existentes(tmp_path):
    base = tmp_path / "existente.db"
    alembic(base, "upgrade", "0001_inicial")
    engine = create_engine(f"sqlite:///{base.as_posix()}")
    with engine.begin() as conexion:
        conexion.execute(text("INSERT INTO usuarios (username, password_hash, rol, activo) VALUES ('prueba', 'hash', 'portero', 1)"))
        conexion.execute(text("DROP TABLE alembic_version"))
    alembic(base, "stamp", "0001_inicial")
    alembic(base, "upgrade", "head")
    with engine.connect() as conexion:
        assert conexion.execute(text("SELECT username FROM usuarios")).scalar_one() == "prueba"
    assert "ix_registros_parqueo_fecha_salida" in {i["name"] for i in inspect(engine).get_indexes("registros_parqueo")}
