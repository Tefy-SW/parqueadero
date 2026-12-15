from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import relationship

from .database import Base

LIBRE, OCUPADO, DESCONOCIDO = "LIBRE", "OCUPADO", "DESCONOCIDO"


def ahora():
    return datetime.now(timezone.utc)


class Espacio(Base):
    __tablename__ = "espacios"
    id = Column(Integer, primary_key=True)
    zona = Column(String(10), nullable=False, index=True)
    estado = Column(String(15), nullable=False, default=DESCONOCIDO)   # lo fija el Mock
    mock_sensor_id = Column(String(30), unique=True, nullable=False)   # ej. S1-001
    actualizado_en = Column(DateTime(timezone=True), default=ahora, onupdate=ahora)
    # Estado del brazo automatico asociado al puesto
    brazo_abierto = Column(Boolean, nullable=False, default=False)
    brazo_motivo = Column(String(15))                                  # ENTRADA | SALIDA | MANUAL
    brazo_abierto_desde = Column(DateTime(timezone=True))
    registros = relationship("RegistroParqueo", back_populates="espacio")


class RegistroParqueo(Base):
    __tablename__ = "registros_parqueo"
    id = Column(Integer, primary_key=True)
    placa = Column(String(12), nullable=False, index=True)
    fecha_entrada = Column(DateTime(timezone=True), nullable=False, default=ahora)
    fecha_salida = Column(DateTime(timezone=True), index=True)
    espacio_id = Column(Integer, ForeignKey("espacios.id"), nullable=False)
    costo = Column(Numeric(10, 2))
    referencia_pago = Column(String(60))
    espacio = relationship("Espacio", back_populates="registros")

    @property
    def puesto(self):
        return self.espacio.mock_sensor_id if self.espacio else None


class EventoBrazo(Base):
    __tablename__ = "eventos_brazo"
    id = Column(Integer, primary_key=True)
    espacio_id = Column(Integer, ForeignKey("espacios.id"), nullable=True)  # null = evento del sistema
    accion = Column(String(30), nullable=False)   # ABRIR, CERRAR, ABRIR_DENEGADO, MOCK_DESCONECTADO...
    detalle = Column(String(255))
    timestamp = Column(DateTime(timezone=True), nullable=False, default=ahora, index=True)


class Usuario(Base):
    __tablename__ = "usuarios"
    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False)
    password_hash = Column(String(200), nullable=False)
    rol = Column(String(20), nullable=False, default="portero")   # admin | portero
    activo = Column(Boolean, nullable=False, default=True)
