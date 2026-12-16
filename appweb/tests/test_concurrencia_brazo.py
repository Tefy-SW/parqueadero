"""Integración PostgreSQL. Cada prueba usa un esquema nuevo en una base *_test."""
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Espacio, EventoBrazo, RegistroParqueo
from app.routers.registros import registrar_entrada
from app.schemas import EntradaIn
from app.services import brazo, sincronizacion as sync
from .test_brazo import actuador  # noqa: F401


@pytest.fixture
def pg():
    url = os.getenv("BRAZO_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("requiere BRAZO_TEST_POSTGRES_URL de una base PostgreSQL aislada")
    destino = make_url(url)
    assert destino.get_backend_name() == "postgresql" and destino.database.endswith("_test")
    schema = "brazo_" + uuid4().hex
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    with engine.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
        Base.metadata.create_all(conn)
    with Session(engine) as db:
        db.add(Espacio(zona="S1", mock_sensor_id="A", estado="LIBRE"))
        db.commit()
    yield engine
    engine.dispose()


@pytest.mark.parametrize("entrada", [True, False], ids=["dos_entradas", "dos_aperturas"])
def test_compiten_por_puesto(pg, actuador, entrada):
    inicio = Barrier(2)

    def solicitar(i):
        with Session(pg) as db:
            inicio.wait(timeout=5)
            try:
                if entrada:
                    registrar_entrada(EntradaIn(placa=f"ABC{i}", espacio_id=1), db)
                else:
                    brazo.abrir_brazo(db, db.get(Espacio, 1), "MANUAL")
            except HTTPException as exc:
                return exc.status_code
            return 200

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(solicitar, range(2))) == [200, 409]
    with Session(pg) as db:
        assert db.scalar(select(func.count()).select_from(RegistroParqueo)) == int(entrada)
        assert db.get(Espacio, 1).brazo_abierto
    assert actuador.ordenes == ["/mock/brazo/A/abrir"]


def test_apertura_y_cierre(pg, actuador, monkeypatch):
    dentro, continuar, cerrando = Event(), Event(), Event()
    abrir = brazo.mock.abrir_brazo

    def pausar(puesto):
        dentro.set()
        assert continuar.wait(5)
        return abrir(puesto)

    monkeypatch.setattr(brazo.mock, "abrir_brazo", pausar)

    def operar(apertura):
        with Session(pg) as db:
            e = db.get(Espacio, 1)
            if apertura:
                brazo.abrir_brazo(db, e, "MANUAL")
            else:
                cerrando.set()
                assert brazo.cerrar_brazo(db, e, "manual")

    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(operar, True)
        assert dentro.wait(5)
        c = pool.submit(operar, False)
        assert cerrando.wait(5)
        continuar.set()
        a.result()
        c.result()
    assert actuador.ordenes == ["/mock/brazo/A/abrir", "/mock/brazo/A/cerrar"]
    with Session(pg) as db:
        assert not db.get(Espacio, 1).brazo_abierto


def test_muestra_anterior_a_entrada(pg, actuador, monkeypatch):
    capturada, continuar = Event(), Event()

    def inventario(esperados):
        capturada.set()
        assert continuar.wait(5)
        return [{"puesto": "A", "estado": "OCUPADO"}]

    monkeypatch.setattr(sync.mock, "listar_sensores", inventario)

    def sincronizar():
        with Session(pg) as db:
            sync._ciclo(db, 0, False, Event())

    with ThreadPoolExecutor(1) as pool:
        ciclo = pool.submit(sincronizar)
        assert capturada.wait(5)
        with Session(pg) as db:
            registrar_entrada(EntradaIn(placa="ABC", espacio_id=1), db)
        continuar.set()
        ciclo.result()
    with Session(pg) as db:
        assert db.get(Espacio, 1).brazo_abierto
        assert db.scalar(select(EventoBrazo.id).where(EventoBrazo.accion == "CERRAR")) is None


def test_relevo_tras_perder_proceso_lider(pg, monkeypatch):
    # El hijo adquiere el mismo advisory lock y ejecuta el lector real con un ciclo controlado.
    script = """
from threading import Event
from app.services import sincronizacion as sync
def ciclo(*args):
    print("adquirido", flush=True)
    return 0, False
sync._ciclo = ciclo
sync._lider(Event())
"""
    env = dict(os.environ, DATABASE_URL=os.environ["BRAZO_TEST_POSTGRES_URL"])
    hijo = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True, env=env)
    llamadas = []

    def ciclo(db, fallos, reconciliar, stop):
        llamadas.append(reconciliar)
        stop.set()
        return 0, False

    monkeypatch.setattr(sync, "engine", pg)
    monkeypatch.setattr(sync, "_ciclo", ciclo)
    try:
        with ThreadPoolExecutor(1) as pool:
            linea = pool.submit(hijo.stdout.readline)
            try:
                assert linea.result(timeout=10).strip() == "adquirido"
                sync._lider(Event())
                assert llamadas == []
            finally:
                hijo.terminate()
    finally:
        hijo.wait(timeout=10)
    sync._lider(Event())
    assert llamadas == [True]
