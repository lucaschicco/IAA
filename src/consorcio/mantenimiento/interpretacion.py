"""Cómo se interpreta lo que escribe el proveedor y lo que reporta la administración después de la visita. Es la salida
común del baseline y del agente. Quien interpreta no decide: `paso_siguiente` valida la fecha y elige el paso.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel

from .agenda import _Agenda, _motivo
from .tareas import ZONA

Intencion = Literal["acepta", "propone", "ambigua", "pregunta", "rechaza", "cancela"]
Resultado = Literal["realizada", "no_vino", "no_pudo_entrar", "parcial", "requiere_seguimiento"]
Paso = Literal["proponer_fecha", "repreguntar", "escalar", "reprogramar", "cerrar"]


class InterpretacionProveedor(BaseModel):
    intencion: Intencion
    inicio: datetime | None = None  # sin zona: hora de Buenos Aires


class InterpretacionCierre(BaseModel):
    resultado: Resultado
    observacion: str = ""


@dataclass(frozen=True)
class Contexto:
    """Contra qué se valida la fecha del proveedor. En un cierre no hace falta."""

    ahora: datetime
    limite: date | None = None  # la fecha límite, con la tolerancia ya sumada
    duracion: timedelta = timedelta(0)
    horario: dict[int, tuple[time, time]] = field(default_factory=dict)  # 0 es lunes
    ocupados: list[tuple[datetime, datetime]] = field(default_factory=list)
    siguiente: date | None = None  # el vencimiento siguiente del plan


def agenda_de(c: Contexto) -> _Agenda:
    return _Agenda(hoy=c.ahora.astimezone(ZONA).date(), hasta=c.limite, duracion=c.duracion, semana=c.horario,
                   visitas=[{"inicio": desde, "fin": hasta} for desde, hasta in c.ocupados], siguiente=c.siguiente)


def _fecha_valida(inicio: datetime, c: Contexto) -> bool:
    inicio = inicio.replace(tzinfo=ZONA) if inicio.tzinfo is None else inicio.astimezone(ZONA)
    return _motivo(agenda_de(c), inicio) is None


def paso_siguiente(interpretacion: InterpretacionProveedor | InterpretacionCierre, contexto: Contexto) -> Paso:
    if isinstance(interpretacion, InterpretacionCierre):
        if interpretacion.resultado == "realizada":
            return "cerrar"
        return "reprogramar" if interpretacion.resultado == "no_vino" else "escalar"
    if interpretacion.intencion == "rechaza":
        return "escalar"
    if interpretacion.intencion == "cancela":
        return "reprogramar"
    if (interpretacion.intencion in ("acepta", "propone") and interpretacion.inicio is not None
            and _fecha_valida(interpretacion.inicio, contexto)):
        return "proponer_fecha"
    return "repreguntar"
