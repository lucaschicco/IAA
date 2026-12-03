"""Revisión diaria del mantenimiento: `consorcio revisar-mantenimiento`. Sin modelo, salvo el pedido de cada tarea
nueva, que se redacta después de la transacción (`conversacion.publicar_pedidos`).

Recorre todos los consorcios, cada uno en su transacción: si uno falla, se deshace solo lo suyo y sigue con los
demás. Cada paso mira el estado que dejó el anterior, y todo lo que hace queda registrado en la base: correrla dos
veces con el mismo `ahora` no duplica tareas, recordatorios ni escalados. `ahora` puede ser simulado, y es la fecha
de todo lo que crea.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    ESTADOS_TAREA_ABIERTA,
    Aviso,
    Consorcio,
    PlanMantenimiento,
    Tarea,
    TareaEvento,
    crear_tablas,
    engine,
)
from . import avisos
from .conversacion import publicar_pedidos
from .tareas import (
    MOTIVO_AVISO_SIN_APROBAR,
    MOTIVO_PROVEEDOR_SIN_RESPUESTA,
    MOTIVO_SIN_FECHA_CONFIRMADA,
    MOTIVO_SIN_REPORTE,
    MOTIVO_VENCIMIENTO_PROXIMO,
    MOTIVO_VENCIMIENTO_SIGUIENTE,
    ZONA,
    cambiar_estado,
    sumar_meses,
)

ESPERA_RESPUESTA = timedelta(hours=48)  # sin respuesta del proveedor: un recordatorio
ESPERA_TRAS_RECORDATORIO = timedelta(hours=48)  # sin respuesta después del recordatorio: se escala

ANTES_DE_CONFIRMAR = ("pendiente", "esperando_proveedor", "fecha_propuesta")

log = logging.getLogger("consorcio.mantenimiento")


def revisar(ahora: datetime) -> dict:
    """Devuelve `{"tareas_creadas", "pedidos_publicados", "recordatorios", "avisos_publicados", "escalados": {motivo: cantidad},
    "planes_salteados": [...], "tareas_salteadas": [...], "consorcios_con_error": [...]}`. De un consorcio que falló no se cuenta nada: lo suyo
    se deshizo."""
    crear_tablas()
    total = {"tareas_creadas": 0, "pedidos_publicados": 0, "recordatorios": 0, "avisos_publicados": 0, "escalados": {},
             "planes_salteados": [], "tareas_salteadas": [], "consorcios_con_error": []}
    with Session(engine()) as s:
        consorcios = s.scalars(select(Consorcio.id).order_by(Consorcio.id)).all()
    for cid in consorcios:
        try:
            resumen = revisar_consorcio(cid, ahora)
        except Exception:
            log.exception("falló la revisión de mantenimiento de %s", cid)
            total["consorcios_con_error"].append(cid)
            continue
        total["tareas_creadas"] += resumen["tareas_creadas"]
        total["pedidos_publicados"] += resumen["pedidos_publicados"]
        total["recordatorios"] += resumen["recordatorios"]
        total["avisos_publicados"] += resumen["avisos_publicados"]
        total["planes_salteados"] += resumen["planes_salteados"]
        total["tareas_salteadas"] += resumen["tareas_salteadas"]
        for motivo, cantidad in resumen["escalados"].items():
            total["escalados"][motivo] = total["escalados"].get(motivo, 0) + cantidad
    return total


def revisar_consorcio(cid: str, ahora: datetime) -> dict:
    """Un solo consorcio, en su transacción: el mismo resumen que `revisar`, sin `consorcios_con_error`."""
    hoy = ahora.astimezone(ZONA).date()
    resumen = {"tareas_creadas": 0, "pedidos_publicados": 0, "recordatorios": 0, "avisos_publicados": 0, "escalados": {},
               "planes_salteados": [], "tareas_salteadas": []}
    with Session(engine()) as s, s.begin():
        _crear_tareas(s, cid, hoy, ahora, resumen)
        _proveedor_sin_respuesta(s, cid, ahora, resumen)
        _sin_fecha_a_tiempo(s, cid, hoy, ahora, resumen)
        _sin_reporte(s, cid, hoy, ahora, resumen)
        _avisos(s, cid, ahora, resumen)
        _vencimiento_siguiente(s, cid, hoy, ahora, resumen)
    try:  # fuera de la transacción: el pedido lo redacta el modelo. Si falla, queda en `pendiente` y sale mañana
        resumen["pedidos_publicados"] = publicar_pedidos(cid, ahora)
    except Exception:
        log.exception("no se pudieron publicar los pedidos de %s", cid)
    return resumen


def _crear_tareas(s: Session, cid: str, hoy: date, ahora: datetime, resumen: dict) -> None:
    con_tarea_abierta = select(Tarea.plan_id).where(Tarea.estado.in_(ESTADOS_TAREA_ABIERTA))
    planes = s.scalars(select(PlanMantenimiento).where(
        PlanMantenimiento.consorcio_id == cid, PlanMantenimiento.activo,
        PlanMantenimiento.id.not_in(con_tarea_abierta)).order_by(PlanMantenimiento.id)).all()
    for plan in planes:
        if plan.proximo_vencimiento - timedelta(days=plan.plazo_coordinacion_dias) > hoy:
            continue
        repetida = s.scalar(select(Tarea.id).where(Tarea.plan_id == plan.id,
                                                   Tarea.vencimiento == plan.proximo_vencimiento))
        if repetida is not None:
            # No debería pasar: cerrar una tarea avanza el vencimiento. Se saltea para no frenar a los demás
            log.warning("el plan %s de %s ya tiene una tarea cerrada con vencimiento %s: se saltea", plan.id,
                        plan.consorcio_id, plan.proximo_vencimiento)
            resumen["planes_salteados"].append({"consorcio": plan.consorcio_id, "plan_id": plan.id,
                                                "plan": f"{plan.equipo} ({plan.tipo})"})
            continue
        tarea = Tarea(consorcio_id=plan.consorcio_id, plan_id=plan.id, proveedor_id=plan.proveedor_id,
                      vencimiento=plan.proximo_vencimiento, estado="pendiente", creado_en=ahora)
        s.add(tarea)
        s.flush()
        s.add(TareaEvento(consorcio_id=plan.consorcio_id, tarea_id=tarea.id, tipo="cambio_estado",
                          estado_destino="pendiente", actor="sistema", motivo=MOTIVO_VENCIMIENTO_PROXIMO,
                          creado_en=ahora))
        resumen["tareas_creadas"] += 1


def _escalar(s: Session, tarea_id: int, origenes: tuple[str, ...], motivo: str, ahora: datetime, resumen: dict) -> bool:
    if not cambiar_estado(s, tarea_id, origenes, "escalada", "sistema", motivo=motivo, ahora=ahora):
        return False
    resumen["escalados"][motivo] = resumen["escalados"].get(motivo, 0) + 1
    return True


def _saltear_tarea(s: Session, cid: str, tarea_id: int, estado: str, resumen: dict) -> None:
    """A la tarea le falta el evento que la pasó a `estado`: no hay desde cuándo medir. No debería pasar
    (`cambiar_estado` siempre lo registra); se saltea ese control para no frenar al resto."""
    log.warning("la tarea %s de %s no tiene el evento que la pasó a %s: se saltea", tarea_id, cid, estado)
    equipo, tipo = s.execute(select(PlanMantenimiento.equipo, PlanMantenimiento.tipo)
                             .join(Tarea, Tarea.plan_id == PlanMantenimiento.id).where(Tarea.id == tarea_id)).one()
    resumen["tareas_salteadas"].append({"consorcio": cid, "tarea_id": tarea_id, "tarea": f"{equipo} ({tipo})"})


def _proveedor_sin_respuesta(s: Session, cid: str, ahora: datetime, resumen: dict) -> None:
    esperando = select(Tarea).where(Tarea.consorcio_id == cid, Tarea.estado == "esperando_proveedor")
    for tarea in s.scalars(esperando).all():
        espera_desde = s.scalar(select(func.max(TareaEvento.creado_en)).where(
            TareaEvento.tarea_id == tarea.id, TareaEvento.tipo == "cambio_estado",
            TareaEvento.estado_destino == "esperando_proveedor"))
        if espera_desde is None:
            _saltear_tarea(s, cid, tarea.id, "esperando_proveedor", resumen)
            continue
        recordado_en = s.scalar(select(func.max(TareaEvento.creado_en)).where(
            TareaEvento.tarea_id == tarea.id, TareaEvento.tipo == "recordatorio",
            TareaEvento.creado_en >= espera_desde))
        if recordado_en is None and ahora - espera_desde >= ESPERA_RESPUESTA:
            s.add(TareaEvento(consorcio_id=tarea.consorcio_id, tarea_id=tarea.id, tipo="recordatorio",
                              actor="sistema", creado_en=ahora))
            resumen["recordatorios"] += 1
        elif recordado_en is not None and ahora - recordado_en >= ESPERA_TRAS_RECORDATORIO:
            _escalar(s, tarea.id, ("esperando_proveedor",), MOTIVO_PROVEEDOR_SIN_RESPUESTA, ahora, resumen)


def _sin_fecha_a_tiempo(s: Session, cid: str, hoy: date, ahora: datetime, resumen: dict) -> None:
    filas = s.execute(select(Tarea.id, Tarea.vencimiento, PlanMantenimiento.plazo_escalado_dias)
                      .join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
                      .where(Tarea.consorcio_id == cid, Tarea.estado.in_(ANTES_DE_CONFIRMAR))).all()
    for tarea_id, vencimiento, plazo in filas:
        if hoy >= vencimiento - timedelta(days=plazo):
            _escalar(s, tarea_id, ANTES_DE_CONFIRMAR, MOTIVO_SIN_FECHA_CONFIRMADA, ahora, resumen)


def _sin_reporte(s: Session, cid: str, hoy: date, ahora: datetime, resumen: dict) -> None:
    """Sin un `reporte_visita` posterior al último paso a `confirmada`: uno de una visita anterior no cuenta."""
    confirmadas = s.execute(select(Tarea.id, Tarea.fecha_confirmada).where(
        Tarea.consorcio_id == cid, Tarea.estado == "confirmada", Tarea.fecha_confirmada.is_not(None))).all()
    for tarea_id, fecha_confirmada in confirmadas:
        if fecha_confirmada.astimezone(ZONA).date() >= hoy:
            continue
        confirmada_en = s.scalar(select(func.max(TareaEvento.creado_en)).where(
            TareaEvento.tarea_id == tarea_id, TareaEvento.tipo == "cambio_estado",
            TareaEvento.estado_destino == "confirmada"))
        if confirmada_en is None:
            _saltear_tarea(s, cid, tarea_id, "confirmada", resumen)
            continue
        reportada = s.scalar(select(TareaEvento.id).where(
            TareaEvento.tarea_id == tarea_id, TareaEvento.tipo == "reporte_visita",
            TareaEvento.creado_en > confirmada_en).limit(1))
        if reportada is None and _escalar(s, tarea_id, ("confirmada",), MOTIVO_SIN_REPORTE, ahora, resumen):
            s.execute(update(Tarea).where(Tarea.id == tarea_id).values(sin_reporte=True))


def _avisos(s: Session, cid: str, ahora: datetime, resumen: dict) -> None:
    """Los avisos a los que ya les toca salir (`avisos.le_toca`): el aprobado se publica; el borrador no sale y la tarea
    confirmada escala con `aviso_sin_aprobar`. Solo los avisos sin publicar están en `borrador` o `aprobado`, así que cada
    uno es el vigente de su tarea."""
    filas = s.execute(select(Aviso, PlanMantenimiento)
                      .join(Tarea, Tarea.id == Aviso.tarea_id).join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
                      .where(Aviso.consorcio_id == cid, Aviso.estado.in_(("borrador", "aprobado")),
                             Tarea.estado.in_(("confirmada", "fecha_propuesta")))
                      .order_by(Aviso.id).with_for_update(of=Aviso)).all()
    for aviso, plan in filas:
        if not avisos.le_toca(aviso, plan.plazo_aviso_horas, ahora):
            continue
        if aviso.estado == "aprobado":
            avisos.publicar(s, aviso, ahora)
            resumen["avisos_publicados"] += 1
        else:
            _escalar(s, aviso.tarea_id, ("confirmada",), MOTIVO_AVISO_SIN_APROBAR, ahora, resumen)


def _vencimiento_siguiente(s: Session, cid: str, hoy: date, ahora: datetime, resumen: dict) -> None:
    origenes = (*ANTES_DE_CONFIRMAR, "confirmada")
    filas = s.execute(select(Tarea.id, Tarea.vencimiento, PlanMantenimiento.frecuencia_meses)
                      .join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
                      .where(Tarea.consorcio_id == cid, Tarea.estado.in_(origenes))).all()
    for tarea_id, vencimiento, frecuencia in filas:
        if hoy > sumar_meses(vencimiento, frecuencia):
            _escalar(s, tarea_id, origenes, MOTIVO_VENCIMIENTO_SIGUIENTE, ahora, resumen)
