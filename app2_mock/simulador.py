"""Estado del Mock y simulación automática en el bucle de eventos de FastAPI."""

import asyncio
import logging
import random
from collections import deque
from datetime import datetime, timezone
from typing import Literal, TypedDict


log = logging.getLogger("mock")
EstadoSensor = Literal["LIBRE", "OCUPADO"]
EstadoBrazo = Literal["ABIERTO", "CERRADO"]
Origen = Literal["manual", "automatico", "escenario", "reinicio"]


class Sensor(TypedDict):
    puesto: str
    zona: str
    estado: EstadoSensor
    actualizado: str


class LecturaBrazo(TypedDict):
    puesto: str
    estado_brazo: EstadoBrazo


class EventoSensor(TypedDict):
    puesto: str
    zona: str
    estado_anterior: EstadoSensor
    estado_nuevo: EstadoSensor
    fecha: str
    origen: Origen


class EstadoAuto(TypedDict):
    activo: bool
    intervalo: float
    prob_entrada: float


class PuestoInexistente(Exception):
    def __init__(self, puesto: str) -> None:
        super().__init__(f"El puesto {puesto} no existe")


def generar_puestos(total: int, zonas: list[str]) -> list[tuple[str, str]]:
    """Reparte los puestos con la misma fórmula e IDs que AppWeb."""
    base, resto = divmod(total, len(zonas))
    puestos = []
    for indice, zona in enumerate(zonas):
        cantidad = base + (1 if indice < resto else 0)
        puestos.extend((f"{zona}-{numero:03d}", zona) for numero in range(1, cantidad + 1))
    return puestos


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat()


class Simulador:
    """Las operaciones sobre el inventario se completan sin ceder el bucle."""

    def __init__(
        self, total: int, zonas: list[str], inicial_ocupados: int, retencion: int,
    ) -> None:
        if total < 0:
            raise ValueError("TOTAL_ESPACIOS debe ser mayor o igual a 0")
        if not zonas or not all(zonas) or len(set(zonas)) != len(zonas):
            raise ValueError("ZONAS debe contener nombres no vacíos y únicos")
        if inicial_ocupados < 0:
            raise ValueError("INICIAL_OCUPADOS debe ser mayor o igual a 0")
        if retencion < 1:
            raise ValueError("HISTORIAL_MAX_EVENTOS debe ser mayor o igual a 1")

        puestos = generar_puestos(total, zonas)
        ids = [puesto for puesto, _ in puestos]
        ocupados = set(random.sample(ids, min(inicial_ocupados, len(ids))))
        fecha = ahora()
        self._sensores: dict[str, Sensor] = {
            puesto: {
                "puesto": puesto, "zona": zona, "actualizado": fecha,
                "estado": "OCUPADO" if puesto in ocupados else "LIBRE",
            }
            for puesto, zona in puestos
        }
        self._brazos: dict[str, EstadoBrazo] = {puesto: "CERRADO" for puesto in ids}
        self._historial: deque[EventoSensor] = deque(maxlen=retencion)
        self._auto: EstadoAuto = {"activo": False, "intervalo": 2.0, "prob_entrada": 0.55}
        self._cambio_auto = asyncio.Event()
        self._auto_de_escenario = False
        self.falla = False

    @property
    def total(self) -> int:
        return len(self._sensores)

    @property
    def ocupados(self) -> int:
        return sum(sensor["estado"] == "OCUPADO" for sensor in self._sensores.values())

    def listar_sensores(self, zona: str | None) -> list[Sensor]:
        return [
            sensor.copy() for sensor in self._sensores.values()
            if zona is None or sensor["zona"] == zona
        ]

    def _sensor(self, puesto: str) -> Sensor:
        try:
            return self._sensores[puesto]
        except KeyError:
            raise PuestoInexistente(puesto) from None

    def consultar_sensor(self, puesto: str) -> Sensor:
        return self._sensor(puesto).copy()

    def _cambiar(self, sensor: Sensor, nuevo: EstadoSensor, origen: Origen) -> None:
        anterior = sensor["estado"]
        if anterior == nuevo:
            return
        fecha = ahora()
        sensor["estado"] = nuevo
        sensor["actualizado"] = fecha
        self._historial.append({
            "puesto": sensor["puesto"], "zona": sensor["zona"],
            "estado_anterior": anterior, "estado_nuevo": nuevo,
            "fecha": fecha, "origen": origen,
        })
        nivel = logging.INFO if origen in ("manual", "automatico") else logging.DEBUG
        log.log(nivel, "sensor %s %s -> %s (%s)", sensor["puesto"], anterior, nuevo, origen)

    def cambiar_sensor(self, puesto: str, nuevo: EstadoSensor) -> Sensor:
        sensor = self._sensor(puesto)
        self._cambiar(sensor, nuevo, "manual")
        return sensor.copy()

    def fijar_ocupacion(self, cantidad: int, origen: Literal["escenario", "reinicio"]) -> None:
        puestos = list(self._sensores)
        ocupados = set(random.sample(puestos, min(cantidad, self.total)))
        for puesto, sensor in self._sensores.items():
            estado: EstadoSensor = "OCUPADO" if puesto in ocupados else "LIBRE"
            self._cambiar(sensor, estado, origen)

    def reiniciar(self, ocupados: int) -> None:
        self.fijar_ocupacion(ocupados, "reinicio")
        for puesto in self._brazos:
            self._brazos[puesto] = "CERRADO"
        self._cambio_auto.set()

    def estado_brazo(self, puesto: str) -> LecturaBrazo:
        self._sensor(puesto)
        return {"puesto": puesto, "estado_brazo": self._brazos[puesto]}

    def cambiar_brazo(self, puesto: str, estado: EstadoBrazo) -> LecturaBrazo:
        self._sensor(puesto)
        self._brazos[puesto] = estado
        log.info("brazo %s %s", puesto, estado)
        return {"puesto": puesto, "estado_brazo": estado}

    def historial(self, puesto: str | None, limite: int) -> list[EventoSensor]:
        if puesto is not None:
            self._sensor(puesto)
        eventos = []
        for evento in reversed(self._historial):
            if puesto is None or evento["puesto"] == puesto:
                eventos.append(evento.copy())
                if len(eventos) == limite:
                    break
        return eventos

    def estado_auto(self) -> EstadoAuto:
        return self._auto.copy()

    def iniciar_auto(
        self, intervalo: float, prob_entrada: float, *, de_escenario: bool = False,
    ) -> EstadoAuto:
        self._auto.update(
            activo=True, intervalo=max(0.2, intervalo), prob_entrada=min(max(prob_entrada, 0.0), 1.0),
        )
        self._auto_de_escenario = de_escenario
        self._cambio_auto.set()
        log.info("simulación automática iniciada: %s", self._auto)
        return self.estado_auto()

    def detener_auto(self) -> EstadoAuto:
        if self._auto["activo"]:
            log.info("simulación automática detenida")
        self._auto["activo"] = False
        self._auto_de_escenario = False
        self._cambio_auto.set()
        return self.estado_auto()

    def detener_auto_de_escenario(self) -> None:
        if self._auto_de_escenario:
            self.detener_auto()

    def _simular_paso(self) -> None:
        entrada = random.random() < self._auto["prob_entrada"]
        estados: tuple[EstadoSensor, EstadoSensor] = ("LIBRE", "OCUPADO") if entrada else ("OCUPADO", "LIBRE")
        anterior, nuevo = estados
        candidatos = [sensor for sensor in self._sensores.values() if sensor["estado"] == anterior]
        if candidatos:
            self._cambiar(random.choice(candidatos), nuevo, "automatico")

    async def ejecutar_auto(self) -> None:
        self._cambio_auto = asyncio.Event()
        while True:
            self._cambio_auto.clear()
            if not self._auto["activo"]:
                await self._cambio_auto.wait()
                continue
            try:
                async with asyncio.timeout(self._auto["intervalo"]):
                    await self._cambio_auto.wait()
            except TimeoutError:
                # Una orden puede llegar en el mismo ciclo en que vence el temporizador.
                if not self._cambio_auto.is_set() and not self.falla:
                    self._simular_paso()
