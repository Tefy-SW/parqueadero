"""App 2 (Mockus) - Simulador de sensores de ocupacion y de brazos automaticos.

NO hay sensores reales en esta fase: este servicio emite las senales logicas
"puesto LIBRE / OCUPADO" y simula el actuador del brazo (ABIERTO / CERRADO).
El estado vive en memoria; reiniciar el contenedor lo restablece.
"""
import asyncio
import logging
import os
import random
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI, HTTPException

logging.basicConfig(level=logging.INFO, format="%(asctime)s [mock] %(levelname)s %(message)s")
log = logging.getLogger("mock")

TOTAL = int(os.getenv("TOTAL_ESPACIOS", "200"))
ZONAS = [z.strip() for z in os.getenv("ZONAS", "S1,S2,S3").split(",")]
INICIAL_OCUPADOS = int(os.getenv("INICIAL_OCUPADOS", "30"))


def generar_puestos(total, zonas):
    """Misma formula que usa AppWeb para sembrar sus espacios (ids tipo S1-001)."""
    base, resto = divmod(total, len(zonas))
    puestos = []
    for i, zona in enumerate(zonas):
        n = base + (1 if i < resto else 0)
        puestos += [(f"{zona}-{k:03d}", zona) for k in range(1, n + 1)]
    return puestos


def ahora():
    return datetime.now(timezone.utc).isoformat()


class Estado:
    def __init__(self):
        self.sensores, self.brazos = {}, {}
        self.falla = False
        self.auto = {"activo": False, "intervalo": 2.0, "prob_entrada": 0.55}
        self.tarea = None
        self.reiniciar()

    def reiniciar(self, ocupados=INICIAL_OCUPADOS):
        puestos = generar_puestos(TOTAL, ZONAS)
        self.sensores = {p: {"puesto": p, "zona": z, "estado": "LIBRE", "actualizado": ahora()} for p, z in puestos}
        self.brazos = {p: "CERRADO" for p, _ in puestos}
        for p in random.sample(list(self.sensores), min(ocupados, len(self.sensores))):
            self.sensores[p]["estado"] = "OCUPADO"


E = Estado()


def disponible():
    """Dependencia: mientras la falla simulada este activa, todo responde 503."""
    if E.falla:
        raise HTTPException(503, "Mock en falla simulada")


def sensor_o_404(puesto):
    s = E.sensores.get(puesto)
    if not s:
        raise HTTPException(404, f"El puesto {puesto} no existe")
    return s


def cambiar(puesto, estado):
    s = sensor_o_404(puesto)
    if s["estado"] != estado:
        s["estado"], s["actualizado"] = estado, ahora()
        log.info("sensor %s -> %s", puesto, estado)
    return s


async def bucle_auto():
    """Simula vehiculos que entran (LIBRE->OCUPADO) y salen (OCUPADO->LIBRE)."""
    log.info("simulacion automatica iniciada: %s", E.auto)
    while E.auto["activo"]:
        await asyncio.sleep(E.auto["intervalo"])
        if E.falla:
            continue
        entra = random.random() < E.auto["prob_entrada"]
        origen, destino = ("LIBRE", "OCUPADO") if entra else ("OCUPADO", "LIBRE")
        candidatos = [p for p, s in E.sensores.items() if s["estado"] == origen]
        if candidatos:
            cambiar(random.choice(candidatos), destino)
    log.info("simulacion automatica detenida")


@asynccontextmanager
async def lifespan(_app):
    yield
    if E.tarea:
        E.tarea.cancel()


app = FastAPI(title="App 2 - Mock de sensores y brazos", docs_url="/mock/docs",
              openapi_url="/mock/openapi.json", lifespan=lifespan)

# --- Endpoints que dejan de responder cuando hay falla simulada ---
api = APIRouter(prefix="/mock", dependencies=[Depends(disponible)])


@api.get("/sensores", tags=["Sensores"])
def listar_sensores(zona: str | None = None):
    return [s for s in E.sensores.values() if zona is None or s["zona"] == zona]


@api.get("/sensor/{puesto}/estado", tags=["Sensores"])
def estado_sensor(puesto: str):
    return sensor_o_404(puesto)


@api.post("/sensor/{puesto}/ocupar", tags=["Sensores"])
def ocupar(puesto: str):
    return cambiar(puesto, "OCUPADO")


@api.post("/sensor/{puesto}/liberar", tags=["Sensores"])
def liberar(puesto: str):
    return cambiar(puesto, "LIBRE")


@api.get("/brazo/{puesto}/estado", tags=["Brazos"])
def estado_brazo(puesto: str):
    sensor_o_404(puesto)
    return {"puesto": puesto, "estado_brazo": E.brazos[puesto]}


@api.post("/brazo/{puesto}/abrir", tags=["Brazos"])
def abrir_brazo(puesto: str):
    sensor_o_404(puesto)
    E.brazos[puesto] = "ABIERTO"
    log.info("brazo %s ABIERTO", puesto)
    return {"puesto": puesto, "estado_brazo": "ABIERTO"}


@api.post("/brazo/{puesto}/cerrar", tags=["Brazos"])
def cerrar_brazo(puesto: str):
    sensor_o_404(puesto)
    E.brazos[puesto] = "CERRADO"
    log.info("brazo %s CERRADO", puesto)
    return {"puesto": puesto, "estado_brazo": "CERRADO"}


# --- Control del simulador (siempre disponible, incluso en falla) ---
control = APIRouter(prefix="/mock", tags=["Control del simulador"])


@control.get("/simulador")
def estado_simulador():
    return {"falla": E.falla, "auto": E.auto, "total": len(E.sensores)}


@control.post("/auto/iniciar")
async def iniciar_auto(intervalo: float = 2.0, prob_entrada: float = 0.55):
    E.auto.update(activo=True, intervalo=max(0.2, intervalo), prob_entrada=min(max(prob_entrada, 0.0), 1.0))
    if not E.tarea or E.tarea.done():
        E.tarea = asyncio.create_task(bucle_auto())
    return E.auto


@control.post("/auto/detener")
def detener_auto():
    E.auto["activo"] = False
    return E.auto


@control.post("/falla/activar")
def activar_falla():
    E.falla = True
    log.warning("FALLA SIMULADA ACTIVADA: el mock deja de responder")
    return {"falla": True}


@control.post("/falla/desactivar")
def desactivar_falla():
    E.falla = False
    log.warning("falla simulada desactivada")
    return {"falla": False}


@control.post("/reiniciar")
def reiniciar(ocupados: int = INICIAL_OCUPADOS):
    E.reiniciar(ocupados)
    return {"total": len(E.sensores), "ocupados": ocupados}


app.include_router(api)
app.include_router(control)


@app.get("/health")
def health():
    return {"servicio": "mock", "estado": "ok", "falla_simulada": E.falla}
