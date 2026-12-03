"""El link permanente de cada proveedor, el link de una sola tarea (el que va por SMS) y lo que ve en su portal, sin
login.

Como en `invitaciones`: el token se muestra una sola vez y a la base va solo su hash, así que el link no se puede volver
a ver; si se pierde, se genera otro y el anterior queda anulado. El token es la autorización: un token inválido,
anulado o de un proveedor dado de baja, y una tarea de otro proveedor, dan siempre lo mismo (None).
"""
from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    ESTADOS_TAREA_ABIERTA,
    Consorcio,
    LinkProveedor,
    LinkTarea,
    PlanMantenimiento,
    Proveedor,
    Tarea,
    TareaEvento,
    crear_tablas,
    engine,
)
from ..auth.seguridad import hash_token
from ..identidad import Identidad
from . import conversacion
from .consulta_tareas import ROTULOS_ESTADO
from .tareas import ZONA

log = logging.getLogger("consorcio.mantenimiento")

MAX_POR_MINUTO = 5  # mensajes del proveedor, en todas sus tareas
MAX_POR_DIA = 40  # por día calendario de Buenos Aires
MAX_CERRADAS = 10
SIN_CUPO_MINUTO = "Mandaste varios mensajes seguidos. Esperá un minuto y escribí de nuevo."
SIN_CUPO_DIA = f"Llegaste al máximo de {MAX_POR_DIA} mensajes por hoy. Mañana podés seguir escribiendo por acá."


class PedidoCerrado(ValueError):
    """La tarea está cerrada o cancelada: la conversación es solo para leer."""


@dataclass(frozen=True)
class ProveedorDelLink:
    id: int
    consorcio_id: str
    nombre: str
    token_hash: str


# ------------------------------------------------------------------ administración


def generar_link(identidad: Identidad, proveedor_id: int) -> str | None:
    """Anula el link activo, si había, y crea otro. Devuelve el token, o None si el proveedor no es de este consorcio."""
    token = secrets.token_urlsafe(32)
    crear_tablas()
    with Session(engine()) as s, s.begin():
        proveedor = s.scalars(select(Proveedor).where(Proveedor.id == proveedor_id,
                                                      Proveedor.consorcio_id == identidad.consorcio_id)).first()
        if proveedor is None:
            return None
        s.execute(update(LinkProveedor).where(LinkProveedor.proveedor_id == proveedor.id, LinkProveedor.anulado_en.is_(None))
                  .values(anulado_en=datetime.now(UTC)))
        s.add(LinkProveedor(consorcio_id=identidad.consorcio_id, proveedor_id=proveedor.id, token_hash=hash_token(token)))
    return token


def link_de_tarea(s: Session, tarea: Tarea) -> str:
    """Un link nuevo al chat de esta tarea, en la transacción de quien llama. Devuelve el token."""
    token = secrets.token_urlsafe(32)
    s.add(LinkTarea(consorcio_id=tarea.consorcio_id, tarea_id=tarea.id, proveedor_id=tarea.proveedor_id,
                    token_hash=hash_token(token)))
    return token


def con_link_activo(identidad: Identidad) -> set[int]:
    crear_tablas()
    with Session(engine()) as s:
        return set(s.scalars(select(LinkProveedor.proveedor_id).where(
            LinkProveedor.consorcio_id == identidad.consorcio_id, LinkProveedor.anulado_en.is_(None))))


# ------------------------------------------------------------------ portal


def proveedor_del_link(token: str) -> ProveedorDelLink | None:
    crear_tablas()
    with Session(engine()) as s:
        fila = s.execute(
            select(Proveedor.id, Proveedor.consorcio_id, Proveedor.nombre, LinkProveedor.token_hash)
            .join(LinkProveedor, LinkProveedor.proveedor_id == Proveedor.id)
            .where(LinkProveedor.token_hash == hash_token(token), LinkProveedor.anulado_en.is_(None), Proveedor.activo)
        ).first()
    return ProveedorDelLink(*fila) if fila else None


def pedido_del_link(token: str) -> tuple[ProveedorDelLink, int] | None:
    """El proveedor y la tarea de un link por tarea, mientras la tarea siga abierta y sea de ese proveedor. Da acceso solo
    a esa tarea; el CSRF se ata a este link, no al permanente."""
    crear_tablas()
    with Session(engine()) as s:
        fila = s.execute(
            select(Proveedor.id, Proveedor.consorcio_id, Proveedor.nombre, LinkTarea.token_hash, Tarea.id)
            .join(LinkTarea, LinkTarea.proveedor_id == Proveedor.id).join(Tarea, Tarea.id == LinkTarea.tarea_id)
            .where(LinkTarea.token_hash == hash_token(token), Proveedor.activo, Tarea.proveedor_id == Proveedor.id,
                   Tarea.estado.in_(ESTADOS_TAREA_ABIERTA))
        ).first()
    return (ProveedorDelLink(*fila[:4]), fila[4]) if fila else None


def _sus_tareas(proveedor: ProveedorDelLink):
    """Las de este proveedor con el pedido ya publicado."""
    return (select(Tarea, PlanMantenimiento.equipo, PlanMantenimiento.tipo, Consorcio.nombre)
            .join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id).join(Consorcio, Consorcio.id == Tarea.consorcio_id)
            .where(Tarea.proveedor_id == proveedor.id, Tarea.consorcio_id == proveedor.consorcio_id,
                   Tarea.estado != "pendiente"))


def _fila(t: Tarea, equipo: str, tipo: str, edificio: str) -> dict:
    return {"id": t.id, "equipo": equipo, "tipo": tipo, "edificio": edificio, "estado": ROTULOS_ESTADO[t.estado],
            "abierta": t.estado in ESTADOS_TAREA_ABIERTA, "vencimiento": t.vencimiento,
            "fecha_confirmada": t.fecha_confirmada and t.fecha_confirmada.astimezone(ZONA)}


def pedidos(proveedor: ProveedorDelLink) -> dict:
    crear_tablas()
    with Session(engine()) as s:
        abiertos = s.execute(_sus_tareas(proveedor).where(Tarea.estado.in_(ESTADOS_TAREA_ABIERTA))
                             .order_by(Tarea.vencimiento, Tarea.id)).all()
        cerrados = s.execute(_sus_tareas(proveedor).where(Tarea.estado.not_in(ESTADOS_TAREA_ABIERTA))
                             .order_by(Tarea.vencimiento.desc(), Tarea.id.desc()).limit(MAX_CERRADAS)).all()
        return {"abiertos": [_fila(*f) for f in abiertos], "cerrados": [_fila(*f) for f in cerrados]}


def pedido(proveedor: ProveedorDelLink, tarea_id: int) -> dict | None:
    crear_tablas()
    with Session(engine()) as s:
        fila = s.execute(_sus_tareas(proveedor).where(Tarea.id == tarea_id)).first()
        return {**_fila(*fila), "mensajes": conversacion.mensajes(s, tarea_id)} if fila else None


def _sin_cupo(s: Session, proveedor: ProveedorDelLink, ahora: datetime) -> str | None:
    def desde(momento: datetime) -> int:
        return s.scalar(select(func.count()).select_from(TareaEvento).join(Tarea, Tarea.id == TareaEvento.tarea_id).where(
            Tarea.proveedor_id == proveedor.id, TareaEvento.actor == "proveedor",
            TareaEvento.tipo.in_(conversacion.DEL_PROVEEDOR), TareaEvento.creado_en >= momento))

    if desde(ahora - timedelta(minutes=1)) >= MAX_POR_MINUTO:
        return SIN_CUPO_MINUTO
    if desde(datetime.combine(ahora.astimezone(ZONA).date(), datetime.min.time(), ZONA)) >= MAX_POR_DIA:
        return SIN_CUPO_DIA
    return None


def escribir(proveedor: ProveedorDelLink, tarea_id: int, texto: str, ahora: datetime) -> str | None:
    """El mensaje del proveedor, procesado por el agente. Devuelve un aviso si no se pudo procesar; sin cupo, el mensaje no
    se guarda y no se llama al modelo. `TareaNoDisponible` si la tarea no es suya; `PedidoCerrado` si está cerrada. Si algo
    falla al procesarlo, el mensaje se guarda igual, como pregunta pendiente para la administración."""
    texto = texto.replace("\x00", "").strip()
    if not texto:
        return "Escribí un mensaje."
    if len(texto) > conversacion.MAX_MENSAJE:
        return f"El mensaje no puede tener más de {conversacion.MAX_MENSAJE} caracteres."
    crear_tablas()
    try:
        with Session(engine()) as s, s.begin():
            tarea = s.scalars(select(Tarea).where(Tarea.id == tarea_id, Tarea.proveedor_id == proveedor.id,
                                                  Tarea.consorcio_id == proveedor.consorcio_id, Tarea.estado != "pendiente")
                              .with_for_update()).first()
            if tarea is None:
                raise conversacion.TareaNoDisponible(tarea_id)
            if tarea.estado not in ESTADOS_TAREA_ABIERTA:
                raise PedidoCerrado(tarea_id)
            if conversacion.es_repetido(s, tarea, texto, ahora):  # un doble envío: se ignora y no cuenta para los límites
                return None
            aviso = _sin_cupo(s, proveedor, ahora)
            if aviso:
                return aviso
            conversacion.procesar_mensaje(s, tarea, texto, ahora)
    except (conversacion.TareaNoDisponible, PedidoCerrado):
        raise
    except Exception:
        log.exception("no se pudo procesar el mensaje del proveedor en la tarea %s", tarea_id)
        conversacion.guardar_sin_procesar(tarea_id, texto, ahora)
    return None
