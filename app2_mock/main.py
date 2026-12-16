"""App 2, simulador de sensores de ocupación y brazos automáticos."""

import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

if __package__:
    from . import escenarios, simulador
else:
    import escenarios
    import simulador


logging.basicConfig(level=logging.INFO, format="%(asctime)s [mock] %(levelname)s %(message)s")
log = logging.getLogger("mock")
Escenario = escenarios.Escenario

TOTAL = int(os.getenv("TOTAL_ESPACIOS", "200"))
ZONAS = [zona.strip() for zona in os.getenv("ZONAS", "S1,S2,S3").split(",")]
INICIAL_OCUPADOS = int(os.getenv("INICIAL_OCUPADOS", "30"))
RETENCION = int(os.getenv("HISTORIAL_MAX_EVENTOS", "10000"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    estado = app.state.simulador
    tarea = asyncio.create_task(estado.ejecutar_auto(), name="mock-simulacion-automatica")
    try:
        yield
    finally:
        estado.detener_auto()
        tarea.cancel()
        with suppress(asyncio.CancelledError):
            await tarea


app = FastAPI(
    title="App 2 - Mock de sensores y brazos",
    docs_url="/mock/docs",
    openapi_url="/mock/openapi.json",
    lifespan=lifespan,
)
app.state.simulador = simulador.Simulador(TOTAL, ZONAS, INICIAL_OCUPADOS, RETENCION)
app.state.escenarios = escenarios.Escenarios()


@app.exception_handler(simulador.PuestoInexistente)
async def puesto_inexistente(_request: Request, error: simulador.PuestoInexistente) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(error)})


async def obtener_simulador(request: Request) -> simulador.Simulador:
    return request.app.state.simulador


async def obtener_escenarios(request: Request) -> escenarios.Escenarios:
    return request.app.state.escenarios


EstadoMock = Annotated[simulador.Simulador, Depends(obtener_simulador)]
Perfiles = Annotated[escenarios.Escenarios, Depends(obtener_escenarios)]


async def disponible(estado: EstadoMock) -> None:
    if estado.falla:
        raise HTTPException(503, "Mock en falla simulada")


async def simular_lectura(estado: EstadoMock, perfiles: Perfiles) -> Response | None:
    falla = perfiles.falla_de_lectura()
    if falla == Escenario.LENTA:
        await asyncio.sleep(escenarios.RETRASO_LECTURA)
        await disponible(estado)
    elif falla == Escenario.INTERMITENTE:
        raise HTTPException(503, "Error intermitente simulado")
    elif falla == Escenario.INVALIDA:
        return Response(content='{"lectura":', media_type="application/json")
    return None


FallaLectura = Annotated[Response | None, Depends(simular_lectura)]
api = APIRouter(prefix="/mock", dependencies=[Depends(disponible)])
control = APIRouter(prefix="/mock", tags=["Control del simulador"])


@api.get("/sensores", tags=["Sensores"], response_model=list[simulador.Sensor])
async def listar_sensores(
    estado: EstadoMock, falla: FallaLectura, zona: str | None = None,
) -> list[simulador.Sensor] | Response:
    if falla is not None:
        return falla
    return estado.listar_sensores(zona)


@api.get("/sensor/{puesto}/estado", tags=["Sensores"], response_model=simulador.Sensor)
async def estado_sensor(puesto: str, estado: EstadoMock, falla: FallaLectura) -> simulador.Sensor | Response:
    if falla is not None:
        return falla
    return estado.consultar_sensor(puesto)


@api.post("/sensor/{puesto}/ocupar", tags=["Sensores"])
async def ocupar(puesto: str, estado: EstadoMock) -> simulador.Sensor:
    return estado.cambiar_sensor(puesto, "OCUPADO")


@api.post("/sensor/{puesto}/liberar", tags=["Sensores"])
async def liberar(puesto: str, estado: EstadoMock) -> simulador.Sensor:
    return estado.cambiar_sensor(puesto, "LIBRE")


@api.get("/brazo/{puesto}/estado", tags=["Brazos"])
async def estado_brazo(puesto: str, estado: EstadoMock) -> simulador.LecturaBrazo:
    return estado.estado_brazo(puesto)


@api.post("/brazo/{puesto}/abrir", tags=["Brazos"])
async def abrir_brazo(puesto: str, estado: EstadoMock) -> simulador.LecturaBrazo:
    return estado.cambiar_brazo(puesto, "ABIERTO")


@api.post("/brazo/{puesto}/cerrar", tags=["Brazos"])
async def cerrar_brazo(puesto: str, estado: EstadoMock) -> simulador.LecturaBrazo:
    return estado.cambiar_brazo(puesto, "CERRADO")


@control.get("/simulador")
async def estado_simulador(estado: EstadoMock) -> dict[str, object]:
    return {"falla": estado.falla, "auto": estado.estado_auto(), "total": estado.total}


@control.post("/auto/iniciar")
async def iniciar_auto(
    estado: EstadoMock,
    intervalo: Annotated[float, Query(allow_inf_nan=False)] = 2.0,
    prob_entrada: Annotated[float, Query(allow_inf_nan=False)] = 0.55,
) -> simulador.EstadoAuto:
    return estado.iniciar_auto(intervalo, prob_entrada)


@control.post("/auto/detener")
async def detener_auto(estado: EstadoMock) -> simulador.EstadoAuto:
    return estado.detener_auto()


@control.post("/falla/activar")
async def activar_falla(estado: EstadoMock) -> dict[str, bool]:
    estado.falla = True
    log.warning("Falla total simulada activada")
    return {"falla": True}


@control.post("/falla/desactivar")
async def desactivar_falla(estado: EstadoMock) -> dict[str, bool]:
    estado.falla = False
    log.warning("Falla total simulada desactivada")
    return {"falla": False}


@control.post("/reiniciar")
async def reiniciar(
    estado: EstadoMock, ocupados: Annotated[int, Query(ge=0)] = INICIAL_OCUPADOS,
) -> dict[str, int]:
    estado.reiniciar(ocupados)
    log.info("Sensores reiniciados con %d de %d puestos ocupados", estado.ocupados, estado.total)
    return {"total": estado.total, "ocupados": ocupados}


@control.get("/escenarios")
async def listar_escenarios(perfiles: Perfiles) -> dict[str, Escenario | list[Escenario]]:
    return {"activo": perfiles.activo, "disponibles": list(Escenario)}


@control.post("/escenarios/{nombre}")
async def activar_escenario(nombre: Escenario, estado: EstadoMock, perfiles: Perfiles) -> dict[str, object]:
    if nombre == Escenario.LLENO:
        estado.detener_auto()
        estado.fijar_ocupacion(estado.total, "escenario")
    elif nombre == Escenario.HORA_PICO:
        estado.fijar_ocupacion(85 * estado.total // 100, "escenario")
        estado.iniciar_auto(1.0, 0.8, de_escenario=True)
    else:
        estado.detener_auto_de_escenario()
    perfiles.activar(nombre)
    ocupados = estado.ocupados
    log.info("Escenario %s activado con %d de %d puestos ocupados", nombre, ocupados, estado.total)
    return {"activo": nombre, "total": estado.total, "ocupados": ocupados, "auto": estado.estado_auto()}


@control.get("/historial")
async def historial(
    estado: EstadoMock,
    puesto: Annotated[str | None, Query(min_length=1)] = None,
    limit: Annotated[int, Query(ge=1)] = 100,
) -> list[simulador.EventoSensor]:
    return estado.historial(puesto, limit)


app.include_router(api)
app.include_router(control)


@app.get("/health")
async def health(estado: EstadoMock) -> dict[str, object]:
    return {"servicio": "mock", "estado": "ok", "falla_simulada": estado.falla}
