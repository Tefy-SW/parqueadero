import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def crear_cliente(monkeypatch):
    def crear(total=7, zonas="S1,S2,S3", inicial=2, retencion=10_000):
        monkeypatch.setenv("TOTAL_ESPACIOS", str(total))
        monkeypatch.setenv("ZONAS", zonas)
        monkeypatch.setenv("INICIAL_OCUPADOS", str(inicial))
        monkeypatch.setenv("HISTORIAL_MAX_EVENTOS", str(retencion))
        modulo = importlib.reload(importlib.import_module("app2_mock.main"))
        return TestClient(modulo.app)

    return crear


@pytest.fixture
def cliente(crear_cliente):
    with crear_cliente() as cliente:
        yield cliente
