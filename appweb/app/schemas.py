from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class EspacioCreate(BaseModel):
    zona: str = Field(min_length=1, max_length=10)
    mock_sensor_id: str = Field(min_length=1, max_length=30)


class EspacioUpdate(BaseModel):
    zona: Optional[str] = None
    mock_sensor_id: Optional[str] = None


class EspacioOut(ORM):
    id: int
    zona: str
    estado: str
    mock_sensor_id: str
    brazo_abierto: bool


class EntradaIn(BaseModel):
    placa: str = Field(min_length=3, max_length=12)
    espacio_id: Optional[int] = None          # si se omite, se asigna el primero disponible


class RegistroUpdate(BaseModel):
    placa: str = Field(min_length=3, max_length=12)


class RegistroOut(ORM):
    id: int
    placa: str
    fecha_entrada: datetime
    fecha_salida: Optional[datetime] = None
    espacio_id: int
    puesto: Optional[str] = None
    costo: Optional[float] = None
    referencia_pago: Optional[str] = None


class TarifaOut(BaseModel):
    minutos: int
    costo: float


class SalidaOut(BaseModel):
    registro: RegistroOut
    minutos: int
    costo: float
    brazo_abierto: bool
    mensaje: str


class EventoBrazoOut(ORM):
    id: int
    espacio_id: Optional[int] = None
    accion: str
    detalle: Optional[str] = None
    timestamp: datetime
