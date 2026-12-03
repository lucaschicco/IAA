"""Reinicio de la demo del mantenimiento: `consorcio reiniciar-demo-mantenimiento` y el botón de la pantalla de Tareas.

Solo en modo demo (`habilitada`) y solo sobre los consorcios que crea `sembrar-demo`. Borra las
tareas, sus eventos, sus avisos, sus llamadas y sus links por tarea, y deja los mantenimientos programados de la siembra
como recién sembrados: activos, con su proveedor, con sus destinatarios y con el vencimiento contado desde hoy
(`semilla.PLANES`). No toca proveedores, links permanentes, horario de visitas, usuarios ni el libro de gastos.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..agente.semilla import CONSORCIOS, PLANES
from ..almacen.postgres import (
    Aviso,
    AvisoLectura,
    LinkTarea,
    LlamadaProveedor,
    PlanMantenimiento,
    Proveedor,
    Tarea,
    TareaEvento,
    crear_tablas,
    engine,
)
from ..config import config
from .tareas import ZONA


class DemoNoDisponible(RuntimeError):
    """No está en modo demo (`habilitada`) o el consorcio no es de la demo."""


def habilitada() -> bool:
    """El selector de usuarios (modo desarrollo) o `MANTENIMIENTO_DEMO`, que muestra estas herramientas sin abrir el acceso
    a la web."""
    return config.web_selector_usuarios or config.mantenimiento_demo


def reiniciar(consorcios: list[str] | None = None) -> dict:
    """Sin `consorcios`, los dos de la demo. Devuelve cuántas tareas, eventos y avisos borró."""
    consorcios = list(CONSORCIOS) if consorcios is None else consorcios
    if not habilitada():
        raise DemoNoDisponible("El reinicio de la demo solo funciona con WEB_SELECTOR_USUARIOS=true o MANTENIMIENTO_DEMO=true.")
    if not set(consorcios) <= set(CONSORCIOS):
        raise DemoNoDisponible("Solo se reinician los consorcios de la demo.")
    hoy = datetime.now(ZONA).date()
    crear_tablas()
    with Session(engine()) as s, s.begin():
        resumen = borrar_tareas(s, consorcios)
        for cid in consorcios:
            for equipo, tipo, _meses, dias, proveedor, _minutos, vecinos in PLANES:
                proveedor_id = select(Proveedor.id).where(Proveedor.consorcio_id == cid, Proveedor.nombre == proveedor)
                s.execute(update(PlanMantenimiento).where(
                    PlanMantenimiento.consorcio_id == cid, PlanMantenimiento.equipo == equipo, PlanMantenimiento.tipo == tipo,
                ).values(proximo_vencimiento=hoy + timedelta(days=dias), activo=True, avisar_vecinos=vecinos,
                         proveedor_id=proveedor_id.scalar_subquery()))
    return resumen


def borrar_tareas(s: Session, consorcios: list[str]) -> dict:
    """Las tareas de esos consorcios, con sus eventos, avisos, llamadas y links por tarea, en la transacción de quien llama.
    También la usan los guiones (`guiones.py`), sobre la base de tests."""
    tareas = select(Tarea.id).where(Tarea.consorcio_id.in_(consorcios))
    avisos = select(Aviso.id).where(Aviso.tarea_id.in_(tareas))
    s.execute(delete(AvisoLectura).where(AvisoLectura.aviso_id.in_(avisos)))
    resumen = {"avisos": s.execute(delete(Aviso).where(Aviso.tarea_id.in_(tareas))).rowcount,
               "eventos": s.execute(delete(TareaEvento).where(TareaEvento.tarea_id.in_(tareas))).rowcount}
    s.execute(delete(LlamadaProveedor).where(LlamadaProveedor.tarea_id.in_(tareas)))
    s.execute(delete(LinkTarea).where(LinkTarea.tarea_id.in_(tareas)))
    return {"tareas": s.execute(delete(Tarea).where(Tarea.consorcio_id.in_(consorcios))).rowcount, **resumen}
