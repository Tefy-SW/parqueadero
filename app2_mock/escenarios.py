"""Nombres de los perfiles y fallas que afectan a las lecturas de sensores."""

from enum import StrEnum


class Escenario(StrEnum):
    NORMAL = "normal"
    HORA_PICO = "hora-pico"
    LLENO = "parqueadero-lleno"
    LENTA = "respuesta-lenta"
    INTERMITENTE = "errores-intermitentes"
    INVALIDA = "respuesta-invalida"


RETRASO_LECTURA = 3.0


class Escenarios:
    def __init__(self) -> None:
        self.activo = Escenario.NORMAL
        self._lecturas = 0

    def activar(self, escenario: Escenario) -> None:
        self.activo = escenario
        self._lecturas = 0

    def falla_de_lectura(self) -> Escenario | None:
        if self.activo in (Escenario.LENTA, Escenario.INVALIDA):
            return self.activo
        if self.activo == Escenario.INTERMITENTE:
            self._lecturas = (self._lecturas + 1) % 3
            if self._lecturas == 0:
                return self.activo
        return None
