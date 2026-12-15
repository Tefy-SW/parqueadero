import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .routers import brazo, espacios, panel, registros
from .seed import init_db
from .services.mock_client import mock
from .services.sincronizacion import bucle_sincronizacion

logging.basicConfig(level=logging.INFO, format="%(asctime)s [appweb] %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_app):
    await asyncio.to_thread(init_db)
    tarea = asyncio.create_task(bucle_sincronizacion()) if settings.RUN_SYNC else None
    yield
    if tarea:
        tarea.cancel()


app = FastAPI(title="Parqueadero Inteligente - AppWeb", version="1.0.0",
              docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

for r in (espacios.router, registros.router, panel.router, brazo.router):
    app.include_router(r)


@app.get("/api/health", tags=["Sistema"])
def health():
    return {"servicio": "appweb", "estado": "ok", "mock_online": mock.online}
