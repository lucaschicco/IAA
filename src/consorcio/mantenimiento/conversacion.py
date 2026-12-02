"""La conversación de cada tarea con su proveedor: el pedido, los mensajes que procesa el agente y lo que hace la
administración desde el detalle de la tarea.

Cada mensaje es un evento de `tareas_eventos` (ver `TIPOS_CHAT`) y cada cambio de estado pasa por `cambiar_estado`.
Una pregunta derivada queda pendiente hasta el siguiente `mensaje_administracion`. El agente (`coordinador.py`) dice qué
hacer y acá se aplica; mientras tanto la fila de la tarea queda tomada, así dos mensajes juntos no se pisan.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    ESTADOS_TAREA_ABIERTA,
    AjustesMantenimiento,
    Consorcio,
    PlanMantenimiento,
    Tarea,
    TareaEvento,
    crear_tablas,
    engine,
)
from ..config import config
from ..identidad import Identidad
from ..llm import Contador
from . import agenda, coordinador
from .configuracion import DatosInvalidos
from .coordinador import ContextoCoordinador, Resultado, Trabajo
from .interpretacion import Contexto
from .tareas import ZONA, avanzar_vencimiento, cambiar_estado

log = logging.getLogger("consorcio.mantenimiento")

DE_NOSOTROS = ("pedido", "mensaje_agente", "mensaje_administracion")
DEL_PROVEEDOR = ("respuesta_proveedor", "pregunta_derivada")
TIPOS_CHAT = (*DE_NOSOTROS, *DEL_PROVEEDOR)
MAX_HISTORIAL = 10  # mensajes que ve el agente
MAX_MENSAJE = 1000  # caracteres

NO_ACEPTADA = "La administración no puede en esa fecha. ¿Qué otro día y a qué hora podés venir?"
SE_MANTIENE = "Se mantiene la visita del {fecha}."
SIN_PROCESAR = "No pudimos procesar tu mensaje; la administración lo va a ver por acá."
CANCELADA_POR_LA_ADMINISTRACION = "La administración canceló este pedido. Gracias."
CONFIRMADA_POR_LA_ADMINISTRACION = "La administración confirmó tu visita para el {fecha}."


class TareaNoDisponible(LookupError):
    """La tarea no es de este proveedor o de este consorcio, o todavía no tiene el pedido publicado."""


# ------------------------------------------------------------------ interruptor


def aprueba_fechas(s: Session, consorcio_id: str) -> bool:
    return bool(s.scalar(select(AjustesMantenimiento.aprobar_fechas).where(AjustesMantenimiento.consorcio_id == consorcio_id)))


def aprobar_fechas(identidad: Identidad) -> bool:
    crear_tablas()
    with Session(engine()) as s:
        return aprueba_fechas(s, identidad.consorcio_id)


def cambiar_aprobar_fechas(identidad: Identidad, valor: bool) -> None:
    crear_tablas()
    with Session(engine()) as s, s.begin():
        ajustes = s.get(AjustesMantenimiento, identidad.consorcio_id)
        if ajustes is None:
            s.add(AjustesMantenimiento(consorcio_id=identidad.consorcio_id, aprobar_fechas=valor))
        else:
            ajustes.aprobar_fechas = valor


# ------------------------------------------------------------------ contexto del agente


def contexto_de_tarea(s: Session, tarea: Tarea, ahora: datetime) -> ContextoCoordinador:
    plan = s.get(PlanMantenimiento, tarea.plan_id)
    consorcio = s.get(Consorcio, tarea.consorcio_id)
    hoy = ahora.astimezone(ZONA).date()
    visitas = [v for v in agenda._visitas(s, tarea.consorcio_id) if v["tarea_id"] != tarea.id]
    mensajes = s.execute(select(TareaEvento.tipo, TareaEvento.texto).where(
        TareaEvento.tarea_id == tarea.id, TareaEvento.tipo.in_(TIPOS_CHAT)).order_by(TareaEvento.id.desc())
        .limit(MAX_HISTORIAL)).all()
    cancelaciones = s.scalar(select(func.count()).select_from(TareaEvento).where(
        TareaEvento.tarea_id == tarea.id, TareaEvento.tipo == "cambio_estado", TareaEvento.actor == "proveedor",
        TareaEvento.estado_origen == "confirmada", TareaEvento.estado_destino == "esperando_proveedor"))
    return ContextoCoordinador(
        consorcio_id=tarea.consorcio_id,
        agenda=Contexto(ahora=ahora, limite=agenda.fecha_limite(tarea.vencimiento, plan.dias_tolerancia, hoy),
                        duracion=timedelta(minutes=plan.duracion_minutos), horario=agenda._semana(s, tarea.consorcio_id),
                        ocupados=[(v["inicio"], v["fin"]) for v in visitas]),
        trabajo=Trabajo(plan.equipo, plan.tipo, consorcio.nombre, consorcio.direccion, plan.acceso_lo_da),
        historial=[("nosotros" if tipo in DE_NOSOTROS else "proveedor", texto or "") for tipo, texto in reversed(mensajes)],
        visita_confirmada=tarea.fecha_confirmada if tarea.estado in ("confirmada", "fecha_propuesta") else None,
        cancelaciones_previas=cancelaciones,
        aprobar_fechas=aprueba_fechas(s, tarea.consorcio_id),
    )


def _evento(s: Session, tarea: Tarea, tipo: str, actor: str, texto: str, ahora: datetime, usuario_id: int | None = None,
            **extra) -> None:
    s.add(TareaEvento(consorcio_id=tarea.consorcio_id, tarea_id=tarea.id, tipo=tipo, actor=actor, usuario_id=usuario_id,
                      texto=texto, creado_en=ahora, **extra))
    s.flush()


# ------------------------------------------------------------------ pedido


def publicar_pedidos(consorcio_id: str, ahora: datetime) -> int:
    """El pedido de cada tarea `pendiente` del consorcio: queda como primer mensaje y la tarea pasa a
    `esperando_proveedor`. Lo redacta el modelo fuera de la transacción, para no tener la base trabada; si falla, va la
    plantilla. Una tarea que quedó en `pendiente` por un corte en el medio se publica en la corrida siguiente."""
    crear_tablas()
    with Session(engine()) as s:
        tareas = s.scalars(select(Tarea.id).where(Tarea.consorcio_id == consorcio_id, Tarea.estado == "pendiente")
                           .order_by(Tarea.id)).all()
    publicados = 0
    for tarea_id in tareas:
        with Session(engine()) as s:
            contexto = contexto_de_tarea(s, s.get(Tarea, tarea_id), ahora)
        # Con el modelo simulado (la demo sin clave) no se le pide nada: el simulado no redacta. Con Haiku no cambia nada
        propuesto = None if config.proveedor_mantenimiento == "fake" else coordinador.redactar_pedido(
            contexto, Contador(consorcio_id=consorcio_id))
        texto = propuesto or coordinador.pedido_plantilla(contexto)
        with Session(engine()) as s, s.begin():
            tarea = s.scalars(select(Tarea).where(Tarea.id == tarea_id).with_for_update()).one()
            if tarea.estado != "pendiente":
                continue
            _evento(s, tarea, "pedido", "sistema", texto, ahora, propuesto=propuesto, final=texto)
            cambiar_estado(s, tarea.id, ("pendiente",), "esperando_proveedor", "sistema", ahora=ahora)
            publicados += 1
    return publicados


# ------------------------------------------------------------------ mensaje del proveedor


def _aplicar(s: Session, tarea: Tarea, texto: str, r: Resultado, ahora: datetime) -> None:
    """Lo que dijo el agente, sobre la tarea: el mensaje del proveedor, el cambio de estado y la respuesta."""
    tipo = "pregunta_derivada" if r.paso == "derivar_a_administracion" else "respuesta_proveedor"
    final = {"paso": r.paso, "inicio": r.inicio.isoformat() if r.inicio else None, "motivo": r.motivo}
    _evento(s, tarea, tipo, "proveedor", texto, ahora,
            propuesto=r.interpretacion.model_dump(mode="json") if r.interpretacion else None, final=final)
    if r.paso == "confirmar":
        cambiar_estado(s, tarea.id, ("esperando_proveedor", "fecha_propuesta", "confirmada"), "confirmada", "proveedor",
                       ahora=ahora)
        s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_confirmada=r.inicio))
    elif r.paso == "proponer_fecha":
        cambiar_estado(s, tarea.id, ("esperando_proveedor", "fecha_propuesta", "confirmada"), "fecha_propuesta", "proveedor",
                       ahora=ahora)
        # Si había una visita confirmada, sigue en pie hasta que se apruebe la nueva
        s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_propuesta=r.inicio))
    elif r.paso == "reprogramar":
        cambiar_estado(s, tarea.id, ("confirmada", "fecha_propuesta"), "esperando_proveedor", "proveedor", ahora=ahora)
        s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_confirmada=None, fecha_propuesta=None))
    elif r.paso == "escalar":
        abiertas = [e for e in ESTADOS_TAREA_ABIERTA if e != "escalada"]
        cambiar_estado(s, tarea.id, abiertas, "escalada", "proveedor", motivo=r.motivo, ahora=ahora)
    _evento(s, tarea, "mensaje_agente", "sistema", r.respuesta, ahora)


def procesar_mensaje(s: Session, tarea: Tarea, texto: str, ahora: datetime) -> None:
    """La tarea ya está tomada (`FOR UPDATE`) y abierta. Escalada: se guarda y se le contesta con un texto fijo, sin
    pasar por el agente."""
    if tarea.estado == "escalada":
        _evento(s, tarea, "respuesta_proveedor", "proveedor", texto, ahora)
        _evento(s, tarea, "mensaje_agente", "sistema", coordinador.ESCALADA, ahora)
        return
    _aplicar(s, tarea, texto, coordinador.coordinar(texto, contexto_de_tarea(s, tarea, ahora)), ahora)


def guardar_sin_procesar(tarea_id: int, texto: str, ahora: datetime) -> None:
    """Falló algo procesando el mensaje y se deshizo todo: se guarda en su propia transacción como pregunta pendiente,
    para que lo vea la administración."""
    with Session(engine()) as s, s.begin():
        tarea = s.scalars(select(Tarea).where(Tarea.id == tarea_id).with_for_update()).one()
        _evento(s, tarea, "pregunta_derivada", "proveedor", texto, ahora)
        _evento(s, tarea, "mensaje_agente", "sistema", SIN_PROCESAR, ahora)


# ------------------------------------------------------------------ lo que muestran el portal y el detalle


def mensajes(s: Session, tarea_id: int) -> list[dict]:
    filas = s.execute(select(TareaEvento.tipo, TareaEvento.actor, TareaEvento.texto, TareaEvento.creado_en).where(
        TareaEvento.tarea_id == tarea_id, TareaEvento.tipo.in_(TIPOS_CHAT)).order_by(TareaEvento.id)).all()
    return [{"de_nosotros": tipo in DE_NOSOTROS, "quien": "Proveedor" if tipo in DEL_PROVEEDOR else
             "Administración" if tipo == "mensaje_administracion" else "Asistente", "texto": texto or "",
             "fecha": creado.astimezone(ZONA), "derivada": tipo == "pregunta_derivada"} for tipo, _, texto, creado in filas]


def pregunta_pendiente(s: Session, tarea_id: int) -> bool:
    ultima = {tipo: s.scalar(select(func.max(TareaEvento.creado_en)).where(TareaEvento.tarea_id == tarea_id,
                                                                            TareaEvento.tipo == tipo))
              for tipo in ("pregunta_derivada", "mensaje_administracion")}
    return ultima["pregunta_derivada"] is not None and (
        ultima["mensaje_administracion"] is None or ultima["pregunta_derivada"] > ultima["mensaje_administracion"])


# ------------------------------------------------------------------ acciones de la administración


def _tarea_de(s: Session, identidad: Identidad, tarea_id: int) -> Tarea:
    tarea = s.scalars(select(Tarea).where(Tarea.id == tarea_id, Tarea.consorcio_id == identidad.consorcio_id)
                      .with_for_update()).first()
    if tarea is None:
        raise TareaNoDisponible(tarea_id)
    return tarea


def _exigir_estado(tarea: Tarea, estados: tuple[str, ...], mensaje: str) -> None:
    if tarea.estado not in estados:
        raise DatosInvalidos(mensaje)


def _texto(texto: str) -> str:
    texto = texto.strip()
    if not texto:
        raise DatosInvalidos("Escribí el mensaje.")
    if len(texto) > MAX_MENSAJE:
        raise DatosInvalidos(f"El mensaje no puede tener más de {MAX_MENSAJE} caracteres.")
    return texto


def _validar(s: Session, tarea: Tarea, inicio: datetime, ahora: datetime) -> None:
    motivo = agenda.validar_horario(s, tarea.consorcio_id, tarea.id, inicio, ahora)
    if motivo:
        raise DatosInvalidos(f"Esa fecha no sirve: {motivo[1]}")


def responder(identidad: Identidad, tarea_id: int, texto: str, ahora: datetime) -> None:
    """Lo ve el proveedor en su portal, y cierra la pregunta pendiente si había una."""
    texto = _texto(texto)
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        _exigir_estado(tarea, ESTADOS_TAREA_ABIERTA, "La tarea está cerrada: la conversación es solo para leer.")
        _evento(s, tarea, "mensaje_administracion", "administracion", texto, ahora, identidad.usuario_id)


def _confirmar(s: Session, identidad: Identidad, tarea: Tarea, origenes: tuple[str, ...], inicio: datetime,
               ahora: datetime) -> None:
    cambiar_estado(s, tarea.id, origenes, "confirmada", "administracion", identidad.usuario_id, ahora=ahora)
    s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_confirmada=inicio))
    texto = CONFIRMADA_POR_LA_ADMINISTRACION.format(fecha=coordinador._fecha(inicio.astimezone(ZONA)))
    _evento(s, tarea, "mensaje_agente", "sistema", texto, ahora)


def aprobar_fecha(identidad: Identidad, tarea_id: int, ahora: datetime) -> None:
    """La fecha se vuelve a validar: desde que la propuso pudo confirmarse otra visita o cambiar el horario."""
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        _exigir_estado(tarea, ("fecha_propuesta",), "La tarea no tiene una fecha propuesta.")
        _validar(s, tarea, tarea.fecha_propuesta, ahora)
        _confirmar(s, identidad, tarea, ("fecha_propuesta",), tarea.fecha_propuesta, ahora)


def no_aceptar_fecha(identidad: Identidad, tarea_id: int, ahora: datetime) -> None:
    """Si había una visita confirmada, la tarea vuelve a ella; si no, se le ofrecen otros horarios."""
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        _exigir_estado(tarea, ("fecha_propuesta",), "La tarea no tiene una fecha propuesta.")
        if tarea.fecha_confirmada:
            cambiar_estado(s, tarea.id, ("fecha_propuesta",), "confirmada", "administracion", identidad.usuario_id, ahora=ahora)
            s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_propuesta=None))
            texto = SE_MANTIENE.format(fecha=coordinador._fecha(tarea.fecha_confirmada.astimezone(ZONA)))
            _evento(s, tarea, "mensaje_agente", "sistema", texto, ahora)
            return
        cambiar_estado(s, tarea.id, ("fecha_propuesta",), "esperando_proveedor", "administracion", identidad.usuario_id,
                       ahora=ahora)
        s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_propuesta=None))
        ofrecidos = coordinador._ofrecidos(contexto_de_tarea(s, tarea, ahora))
        texto = NO_ACEPTADA + ("\n\n" + coordinador.HORARIOS.format(horarios=", ".join(map(coordinador._fecha, ofrecidos)))
                               if ofrecidos else "")
        _evento(s, tarea, "mensaje_agente", "sistema", texto, ahora)


def cargar_fecha(identidad: Identidad, tarea_id: int, fecha: str, hora: str, ahora: datetime) -> None:
    """Una fecha acordada por fuera. Queda confirmada aunque el interruptor esté prendido: la carga la administración."""
    try:
        inicio = datetime.combine(date.fromisoformat(fecha), time.fromisoformat(hora), ZONA)
    except ValueError as e:
        raise DatosInvalidos("Elegí la fecha y la hora.") from e
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        origenes = ("pendiente", "esperando_proveedor", "fecha_propuesta", "escalada", "confirmada")
        _exigir_estado(tarea, origenes, "La tarea está cerrada.")
        _validar(s, tarea, inicio, ahora)
        _confirmar(s, identidad, tarea, origenes, inicio, ahora)


def retomar(identidad: Identidad, tarea_id: int, texto: str, ahora: datetime) -> None:
    """La escalada vuelve a `esperando_proveedor`, con un mensaje al proveedor si se escribió uno."""
    texto = texto.strip() and _texto(texto)
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        _exigir_estado(tarea, ("escalada",), "Solo se retoma una tarea escalada.")
        cambiar_estado(s, tarea.id, ("escalada",), "esperando_proveedor", "administracion", identidad.usuario_id, ahora=ahora)
        s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_confirmada=None, fecha_propuesta=None))
        if texto:
            _evento(s, tarea, "mensaje_administracion", "administracion", texto, ahora, identidad.usuario_id)


def cancelar(identidad: Identidad, tarea_id: int, ahora: datetime) -> None:
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        _exigir_estado(tarea, ESTADOS_TAREA_ABIERTA, "La tarea ya está cerrada.")
        publicado = tarea.estado != "pendiente"
        cambiar_estado(s, tarea.id, ESTADOS_TAREA_ABIERTA, "cancelada", "administracion", identidad.usuario_id, ahora=ahora)
        avanzar_vencimiento(s, tarea.id)
        if publicado:
            _evento(s, tarea, "mensaje_agente", "sistema", CANCELADA_POR_LA_ADMINISTRACION, ahora)

