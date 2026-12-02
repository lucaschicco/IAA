"""Lo del mantenimiento que se ve en la Bandeja, en el contador del menú y en el Panel. Solo lectura, desde las tareas.

Todo filtra por los consorcios que recibe: salen de las membresías de administración de la persona, nunca del
cliente. Las fechas con hora salen en hora de Buenos Aires.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from ..almacen.postgres import (
    ESTADOS_TAREA_ABIERTA,
    Consorcio,
    PlanMantenimiento,
    Proveedor,
    Tarea,
    TareaEvento,
    crear_tablas,
    engine,
)
from ..identidad import Identidad
from . import agenda
from .consulta_tareas import ROTULOS_MOTIVO
from .tareas import ZONA

DIAS = 7  # hacia adelante, las próximas visitas; hacia atrás, las novedades
MAX_NOVEDADES = 10
ESPERAN_A_LA_ADMINISTRACION = {"fecha_propuesta": "Aprobar la fecha propuesta", "escalada": "Escalada",
                               "esperando_proveedor": "El proveedor no responde"}
PREGUNTA = "Responder una pregunta del proveedor"
NOVEDADES = {"fecha_propuesta": "Fecha propuesta", "confirmada": "Visita confirmada", "realizada": "Tarea realizada",
             "cancelada": "Tarea cancelada", "escalada": "Escalada"}
OTRAS_NOVEDADES = {"recordatorio": "El proveedor no responde", "pregunta_derivada": "Pregunta derivada a la administración",
                   "mensaje_administracion": "Respuesta de la administración"}


def _pregunta_pendiente():
    """Una pregunta derivada sin un mensaje de la administración después."""
    pregunta, respuesta = aliased(TareaEvento), aliased(TareaEvento)
    ultima_respuesta = select(func.max(respuesta.creado_en)).where(
        respuesta.tarea_id == Tarea.id, respuesta.tipo == "mensaje_administracion").correlate(Tarea).scalar_subquery()
    return exists().where(pregunta.tarea_id == Tarea.id, pregunta.tipo == "pregunta_derivada",
                          or_(ultima_respuesta.is_(None), pregunta.creado_en > ultima_respuesta))


def _para_atender():
    """Qué tareas necesitan a la administración: es la única definición, la usan el contador y la lista. La fecha
    propuesta cuenta siempre: solo existe si el interruptor estuvo prendido, y apagarlo no la tiene que esconder."""
    paso, recordatorio = aliased(TareaEvento), aliased(TareaEvento)
    esperando_desde = select(func.max(paso.creado_en)).where(
        paso.tarea_id == Tarea.id, paso.tipo == "cambio_estado",
        paso.estado_destino == "esperando_proveedor").correlate(Tarea).scalar_subquery()
    recordada = exists().where(recordatorio.tarea_id == Tarea.id, recordatorio.tipo == "recordatorio",
                               recordatorio.creado_en >= esperando_desde)
    return or_(Tarea.estado.in_(("fecha_propuesta", "escalada")), and_(Tarea.estado == "esperando_proveedor", recordada),
               and_(Tarea.estado.in_(ESTADOS_TAREA_ABIERTA), _pregunta_pendiente()))


def para_atender_por_consorcio(consorcio_ids: list[str]) -> dict[str, int]:
    """Como `pendientes_por_consorcio`, en una sola consulta."""
    if not consorcio_ids:
        return {}
    crear_tablas()
    with Session(engine()) as s:
        filas = s.execute(select(Tarea.consorcio_id, func.count())
                          .where(Tarea.consorcio_id.in_(consorcio_ids), _para_atender())
                          .group_by(Tarea.consorcio_id)).all()
    return {cid: n for cid, n in filas}


def para_atender(identidad: Identidad) -> list[dict]:
    """Las escaladas primero y después por vencimiento. `desde` es la pregunta pendiente, si hay; si no, el último paso a su
    estado o, si el proveedor no responde, el recordatorio."""
    desde = select(func.max(TareaEvento.creado_en)).where(
        TareaEvento.tarea_id == Tarea.id,
        or_(and_(TareaEvento.tipo == "cambio_estado", TareaEvento.estado_destino == Tarea.estado),
            and_(TareaEvento.tipo == "recordatorio", Tarea.estado == "esperando_proveedor")),
    ).correlate(Tarea).scalar_subquery()
    preguntada = select(func.max(TareaEvento.creado_en)).where(
        TareaEvento.tarea_id == Tarea.id, TareaEvento.tipo == "pregunta_derivada").correlate(Tarea).scalar_subquery()
    crear_tablas()
    with Session(engine()) as s:
        filas = s.execute(
            select(Tarea, PlanMantenimiento.equipo, PlanMantenimiento.tipo, Proveedor.nombre,
                   func.coalesce(desde, Tarea.creado_en), _pregunta_pendiente(), preguntada)
            .join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
            .join(Proveedor, Proveedor.id == Tarea.proveedor_id)
            .where(Tarea.consorcio_id == identidad.consorcio_id, _para_atender())
            .order_by(Tarea.estado != "escalada", Tarea.vencimiento, Tarea.id)
        ).all()
        return [{"tarea_id": t.id, "equipo": equipo, "tipo": tipo, "proveedor": proveedor,
                 "vencimiento": t.vencimiento,
                 "espera": PREGUNTA if pregunta else _rotulo(ESPERAN_A_LA_ADMINISTRACION, t.estado, t.motivo_escalado),
                 "desde": (preguntada if pregunta else creado_en).astimezone(ZONA)}
                for t, equipo, tipo, proveedor, creado_en, pregunta, preguntada in filas]


def _rotulo(rotulos: dict[str, str], estado: str, motivo: str | None) -> str:
    if estado == "escalada":
        return f"{rotulos[estado]}: {ROTULOS_MOTIVO.get(motivo, motivo)}"
    return rotulos[estado]


def proximas_visitas(identidades: list[Identidad], ahora: datetime) -> list[dict]:
    """Las confirmadas de los próximos `DIAS` días, por fecha."""
    visitas = []
    for identidad in identidades:
        visitas += [{**v, "consorcio_id": identidad.consorcio_id} for v in agenda.proximas_visitas(identidad, ahora)
                    if v["inicio"] < ahora + timedelta(days=DIAS)]
    nombres = _nombres(identidades)
    return sorted(({**v, "consorcio": nombres[v["consorcio_id"]]} for v in visitas), key=lambda v: v["inicio"])


def _nombres(identidades: list[Identidad]) -> dict[str, str]:
    crear_tablas()
    with Session(engine()) as s:
        filas = s.execute(select(Consorcio.id, Consorcio.nombre)
                          .where(Consorcio.id.in_([i.consorcio_id for i in identidades]))).all()
    return {cid: nombre for cid, nombre in filas}


def novedades(identidades: list[Identidad], ahora: datetime) -> list[dict]:
    """Lo que pasó en los últimos `DIAS` días, lo más nuevo primero: hasta `MAX_NOVEDADES`."""
    creada = and_(TareaEvento.estado_origen.is_(None), TareaEvento.estado_destino == "pendiente")
    crear_tablas()
    with Session(engine()) as s:
        filas = s.execute(
            select(TareaEvento, PlanMantenimiento.equipo, PlanMantenimiento.tipo, Consorcio.nombre)
            .join(Tarea, Tarea.id == TareaEvento.tarea_id)
            .join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
            .join(Consorcio, Consorcio.id == TareaEvento.consorcio_id)
            .where(TareaEvento.consorcio_id.in_([i.consorcio_id for i in identidades]),
                   TareaEvento.creado_en >= ahora - timedelta(days=DIAS),
                   or_(TareaEvento.tipo.in_(("recordatorio", "pregunta_derivada", "mensaje_administracion", "duracion_informada")),
                       and_(TareaEvento.tipo == "cambio_estado",
                            or_(creada, TareaEvento.estado_destino.in_(NOVEDADES)))))
            .order_by(TareaEvento.creado_en.desc(), TareaEvento.id.desc()).limit(MAX_NOVEDADES)
        ).all()
        return [{"consorcio_id": e.consorcio_id, "consorcio": consorcio, "tarea_id": e.tarea_id, "equipo": equipo,
                 "tipo": tipo, "fecha": e.creado_en.astimezone(ZONA), "que": _novedad(e)}
                for e, equipo, tipo, consorcio in filas]


def _novedad(evento: TareaEvento) -> str:
    if evento.tipo == "duracion_informada":
        return f"Duración informada por el proveedor: {evento.texto}"
    if evento.tipo in OTRAS_NOVEDADES:
        return OTRAS_NOVEDADES[evento.tipo]
    if evento.estado_origen == evento.estado_destino == "confirmada":
        return "Cambio de fecha"
    if evento.estado_destino == "pendiente":
        return "Tarea creada"
    return _rotulo(NOVEDADES, evento.estado_destino, evento.motivo)


def resumen_consorcio(identidad: Identidad) -> dict:
    """Tareas abiertas, escaladas y el próximo vencimiento de los mantenimientos programados activos (o None)."""
    cid = identidad.consorcio_id
    crear_tablas()
    with Session(engine()) as s:
        abiertas, escaladas = s.execute(
            select(func.count().filter(Tarea.estado.in_(ESTADOS_TAREA_ABIERTA)),
                   func.count().filter(Tarea.estado == "escalada")).where(Tarea.consorcio_id == cid)).one()
        proximo = s.scalar(select(func.min(PlanMantenimiento.proximo_vencimiento)).where(
            PlanMantenimiento.consorcio_id == cid, PlanMantenimiento.activo))
    return {"abiertas": abiertas, "escaladas": escaladas, "proximo_vencimiento": proximo}
