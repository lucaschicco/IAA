"""Cambios de estado de una tarea y avance del próximo vencimiento de su plan. Los usan la revisión diaria y las
pantallas. Las funciones reciben la sesión: quien llama decide qué entra en la misma transacción.
"""
from __future__ import annotations

from calendar import monthrange
from collections.abc import Iterable
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..almacen.postgres import AjustesMantenimiento, PlanMantenimiento, Tarea, TareaEvento

ZONA = ZoneInfo("America/Argentina/Buenos_Aires")

# Motivos de los cambios de estado (`tareas_eventos.motivo`)
MOTIVO_VENCIMIENTO_PROXIMO = "vencimiento_proximo"
MOTIVO_PLAN_DESACTIVADO = "plan_desactivado"
# Los de los escalados son también `tareas.motivo_escalado` (MOTIVOS_ESCALADO)
MOTIVO_PROVEEDOR_SIN_RESPUESTA = "proveedor_sin_respuesta"
MOTIVO_PROVEEDOR_RECHAZA = "proveedor_rechaza"
MOTIVO_SIN_FECHA_CONFIRMADA = "sin_fecha_confirmada"
MOTIVO_SIN_REPORTE = "sin_reporte"
MOTIVO_VENCIMIENTO_SIGUIENTE = "vencimiento_siguiente"
MOTIVO_SEGUNDA_CANCELACION = "segunda_cancelacion"
MOTIVO_AVISO_SIN_APROBAR = "aviso_sin_aprobar"
# El cierre de la visita: "no se presentó" vuelve a esperar al proveedor; los otros tres escalan
MOTIVO_NO_VINO = "no_vino"


def cambiar_estado(
    s: Session, tarea_id: int, origenes: Iterable[str], destino: str, actor: str, usuario_id: int | None = None,
    motivo: str | None = None, ahora: datetime | None = None,
) -> bool:
    """Pasa la tarea a `destino` solo si está en alguno de los estados de `origenes`, y registra el evento. Devuelve
    si el cambio ocurrió. Al escalar, `motivo` es el motivo_escalado; en cualquier otro destino, se limpia.

    Como en `agente/bandeja.py`, el control es el UPDATE condicional sobre `estado`: de dos cambios en paralelo
    gana uno. El SELECT ... FOR UPDATE lee antes de qué estado sale, para el evento."""
    origenes = tuple(origenes)
    filtro = (Tarea.id == tarea_id, Tarea.estado.in_(origenes))
    fila = s.execute(select(Tarea.consorcio_id, Tarea.estado).where(*filtro).with_for_update()).first()
    if fila is None:
        return False
    cambio = s.execute(update(Tarea).where(*filtro).values(
        estado=destino, motivo_escalado=motivo if destino == "escalada" else None))
    if cambio.rowcount == 0:
        return False
    s.add(TareaEvento(consorcio_id=fila.consorcio_id, tarea_id=tarea_id, tipo="cambio_estado",
                      estado_origen=fila.estado, estado_destino=destino, actor=actor, usuario_id=usuario_id,
                      motivo=motivo, creado_en=ahora or datetime.now(UTC)))
    s.flush()
    return True


def aprueba_fechas(s: Session, consorcio_id: str) -> bool:
    """El interruptor "quiero aprobar las fechas y los avisos antes de que salgan". Sin fila, apagado."""
    return bool(s.scalar(select(AjustesMantenimiento.aprobar_fechas).where(AjustesMantenimiento.consorcio_id == consorcio_id)))


def sumar_meses(fecha: date, meses: int) -> date:
    """Si el día no existe en el mes de destino, va el último de ese mes: 31/1 más un mes es 28/2 (o 29/2)."""
    total = fecha.month - 1 + meses
    anio, mes = fecha.year + total // 12, total % 12 + 1
    return date(anio, mes, min(fecha.day, monthrange(anio, mes)[1]))


def avanzar_vencimiento(s: Session, tarea_id: int) -> None:
    """El próximo vencimiento del plan pasa a ser el de la tarea más la frecuencia: desde la fecha prevista y no
    desde la real, para que el calendario no se corra. Si la administración ya lo editó, queda como está."""
    tarea = s.get(Tarea, tarea_id)
    plan = s.get(PlanMantenimiento, tarea.plan_id)
    if plan.proximo_vencimiento == tarea.vencimiento:
        plan.proximo_vencimiento = sumar_meses(tarea.vencimiento, plan.frecuencia_meses)
        s.flush()
