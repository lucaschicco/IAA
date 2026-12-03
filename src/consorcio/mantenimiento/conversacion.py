"""La conversación de cada tarea con su proveedor: el pedido, los mensajes que procesa el agente y lo que hace la
administración desde el detalle de la tarea.

Cada mensaje es un evento de `tareas_eventos` (ver `TIPOS_CHAT`) y cada cambio de estado pasa por `cambiar_estado`.
Una pregunta derivada queda pendiente hasta el siguiente `mensaje_administracion`. El agente (`coordinador.py`) guarda
con sus herramientas en `AlmacenBase`, en la transacción del mensaje; mientras tanto la fila de la tarea queda tomada,
así dos mensajes juntos no se pisan. Cada vez que una visita se confirma, cambia o se cancela, se avisa a `avisos.py`.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, or_, select, update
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
from . import agenda, avisos, coordinador
from .configuracion import DatosInvalidos
from .coordinador import ContextoCoordinador, Trabajo
from .herramientas import fecha_texto, ofrecer
from .interpretacion import Contexto
from .tareas import (
    MOTIVO_PROVEEDOR_RECHAZA,
    MOTIVO_SEGUNDA_CANCELACION,
    ZONA,
    aprueba_fechas,
    avanzar_vencimiento,
    cambiar_estado,
    sumar_meses,
)

log = logging.getLogger("consorcio.mantenimiento")

DE_NOSOTROS = ("pedido", "mensaje_agente", "mensaje_administracion", "llamada")
DEL_PROVEEDOR = ("respuesta_proveedor", "pregunta_derivada")
TIPOS_CHAT = (*DE_NOSOTROS, *DEL_PROVEEDOR)
QUIEN = {"pedido": "nosotros", "mensaje_agente": "nosotros", "llamada": "nosotros", "mensaje_administracion": "administracion",
         "respuesta_proveedor": "proveedor", "pregunta_derivada": "proveedor"}
MAX_HISTORIAL = 30  # mensajes que ve el agente
REPETIDO = timedelta(seconds=60)  # un mensaje idéntico dentro de este lapso se ignora
MAX_MENSAJE = 1000  # caracteres

NO_ACEPTADA = "La administración no puede en esa fecha. ¿Qué otro día y a qué hora podés venir?"
SE_MANTIENE = "Se mantiene la visita del {fecha}."
SIN_PROCESAR = "No pudimos procesar tu mensaje; la administración lo va a ver por acá."
CANCELADA_POR_LA_ADMINISTRACION = "La administración canceló este pedido. Gracias."
CONFIRMADA_POR_LA_ADMINISTRACION = "La administración confirmó tu visita para el {fecha}."


class TareaNoDisponible(LookupError):
    """La tarea no es de este proveedor o de este consorcio, o todavía no tiene el pedido publicado."""


# ------------------------------------------------------------------ interruptor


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
    mensajes = s.execute(select(TareaEvento.tipo, TareaEvento.texto, TareaEvento.final).where(
        TareaEvento.tarea_id == tarea.id, TareaEvento.tipo.in_(TIPOS_CHAT)).order_by(TareaEvento.id.desc())
        .limit(MAX_HISTORIAL)).all()
    cancelaciones = s.scalar(select(func.count()).select_from(TareaEvento).where(
        TareaEvento.tarea_id == tarea.id, TareaEvento.tipo == "cambio_estado", TareaEvento.actor == "proveedor",
        TareaEvento.estado_origen.in_(("confirmada", "fecha_propuesta")), TareaEvento.estado_destino == "esperando_proveedor"))
    fuera_de_tema = 0  # los últimos mensajes del proveedor, seguidos, que el agente marcó fuera de tema
    for tipo, _, final in mensajes:
        if tipo in DEL_PROVEEDOR:
            if not (isinstance(final, dict) and final.get("fuera_de_tema")):
                break
            fuera_de_tema += 1
    # El último paso a la administración: una pregunta derivada o un escalado
    ultimo_paso = s.scalar(select(func.max(TareaEvento.id)).where(TareaEvento.tarea_id == tarea.id, or_(
        TareaEvento.tipo == "pregunta_derivada", TareaEvento.estado_destino == "escalada")))
    respuestas = s.execute(select(TareaEvento.creado_en, TareaEvento.texto).where(
        TareaEvento.tarea_id == tarea.id, TareaEvento.tipo == "mensaje_administracion", TareaEvento.id > ultimo_paso)
        .order_by(TareaEvento.id)).all() if ultimo_paso else []
    return ContextoCoordinador(
        consorcio_id=tarea.consorcio_id,
        agenda=Contexto(ahora=ahora, limite=agenda.fecha_limite(tarea.vencimiento, plan.dias_tolerancia, hoy),
                        duracion=timedelta(minutes=tarea.duracion_minutos or plan.duracion_minutos),
                        horario=agenda._semana(s, tarea.consorcio_id),
                        ocupados=[(v["inicio"], v["fin"]) for v in visitas],
                        siguiente=sumar_meses(tarea.vencimiento, plan.frecuencia_meses)),
        trabajo=Trabajo(plan.equipo, plan.tipo, consorcio.nombre, consorcio.direccion, plan.acceso_lo_da),
        historial=[(QUIEN[tipo], texto or "") for tipo, texto, _ in reversed(mensajes)],
        visita_confirmada=tarea.fecha_confirmada if tarea.estado in ("confirmada", "fecha_propuesta") else None,
        cancelaciones_previas=cancelaciones,
        aprobar_fechas=aprueba_fechas(s, tarea.consorcio_id),
        fuera_de_tema_seguidos=fuera_de_tema,
        tarea_id=tarea.id,
        respuestas_de_la_administracion=[(creado.astimezone(ZONA).date(), texto or "") for creado, texto in respuestas],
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
    plantilla. Una tarea que quedó en `pendiente` por un corte en el medio se publica en la corrida siguiente. Después de
    cada publicación, el SMS al proveedor, si corresponde (`llamadas.mandar_pedido`)."""
    from . import llamadas  # acá y no arriba: llamadas usa este módulo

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
        llamadas.mandar_pedido(tarea_id, ahora)
    return publicados


# ------------------------------------------------------------------ mensaje del proveedor


class AlmacenBase:
    """Lo que guardan las herramientas del agente, sobre la tarea y en la transacción del mensaje."""

    def __init__(self, s: Session, tarea: Tarea, ahora: datetime, aviso_con_el_modelo: bool = True):
        """Sin `aviso_con_el_modelo` (por teléfono), el aviso de una visita confirmada nace con la plantilla y lo termina
        `avisos.redactar_despues`, después de contestarle al proveedor."""
        self.s, self.tarea, self.ahora, self.aviso_con_el_modelo = s, tarea, ahora, aviso_con_el_modelo

    def guardar_fecha(self, inicio: datetime, propuesta: bool) -> None:
        """Propuesta: si había una visita confirmada, sigue en pie hasta que se apruebe la nueva."""
        destino = "fecha_propuesta" if propuesta else "confirmada"
        cambiar_estado(self.s, self.tarea.id, ("esperando_proveedor", "fecha_propuesta", "confirmada"), destino, "proveedor",
                       ahora=self.ahora)
        columna = {"fecha_propuesta": inicio} if propuesta else {"fecha_confirmada": inicio}
        self.s.execute(update(Tarea).where(Tarea.id == self.tarea.id).values(**columna))
        if not propuesta:
            avisos.al_confirmar(self.s, self.tarea.id, inicio, self.ahora, self.aviso_con_el_modelo)

    def cancelar(self) -> None:
        cambiar_estado(self.s, self.tarea.id, ("confirmada", "fecha_propuesta"), "esperando_proveedor", "proveedor",
                       ahora=self.ahora)
        self.s.execute(update(Tarea).where(Tarea.id == self.tarea.id).values(fecha_confirmada=None, fecha_propuesta=None))
        avisos.al_cancelar(self.s, self.tarea.id, self.ahora)

    def escalar(self, motivo: str) -> None:
        abiertas = [e for e in ESTADOS_TAREA_ABIERTA if e != "escalada"]
        cambiar_estado(self.s, self.tarea.id, abiertas, "escalada", "proveedor", motivo=motivo, ahora=self.ahora)
        if motivo in (MOTIVO_SEGUNDA_CANCELACION, MOTIVO_PROVEEDOR_RECHAZA):  # el proveedor no viene a la visita
            self.s.execute(update(Tarea).where(Tarea.id == self.tarea.id).values(fecha_confirmada=None, fecha_propuesta=None))
            avisos.al_cancelar(self.s, self.tarea.id, self.ahora)

    def registrar_duracion(self, minutos: int) -> None:
        self.s.execute(update(Tarea).where(Tarea.id == self.tarea.id).values(duracion_minutos=minutos))
        _evento(self.s, self.tarea, "duracion_informada", "proveedor", f"{minutos} minutos", self.ahora, final={"minutos": minutos})


def es_repetido(s: Session, tarea: Tarea, texto: str, ahora: datetime) -> bool:
    """El mismo texto del proveedor en esta tarea hace menos de `REPETIDO`: un doble envío."""
    return s.scalar(select(TareaEvento.id).where(
        TareaEvento.tarea_id == tarea.id, TareaEvento.tipo.in_(DEL_PROVEEDOR), TareaEvento.texto == texto,
        TareaEvento.creado_en >= ahora - REPETIDO).limit(1)) is not None


def _por_telefono(canal: str) -> dict | None:
    """Lo que se dijo en la llamada (`llamadas.py`) queda marcado en el evento: el chat lo muestra "por teléfono"."""
    return {"telefono": True} if canal == "telefono" else None


def procesar_mensaje(s: Session, tarea: Tarea, texto: str, ahora: datetime,
                     canal: str = "chat") -> coordinador.Resultado | None:
    """La tarea ya está tomada (`FOR UPDATE`) y abierta. Escalada: se guarda y se le contesta con un texto fijo, sin
    pasar por el agente, y devuelve None. El mensaje del proveedor se guarda antes de llamar al agente, así queda antes
    que los cambios de estado que hagan las herramientas; al final se completa con lo que pasó y se devuelve lo que hizo
    el agente. `canal`: "telefono" si lo dijo en la llamada; el agente responde para decirlo por voz."""
    marca = _por_telefono(canal)
    if tarea.estado == "escalada":
        _evento(s, tarea, "respuesta_proveedor", "proveedor", texto, ahora, final=marca)
        _evento(s, tarea, "mensaje_agente", "sistema", coordinador.ESCALADA, ahora, final=marca)
        return None
    contexto = replace(contexto_de_tarea(s, tarea, ahora), canal=canal)
    evento = TareaEvento(consorcio_id=tarea.consorcio_id, tarea_id=tarea.id, tipo="respuesta_proveedor", actor="proveedor",
                         texto=texto, creado_en=ahora)
    s.add(evento)
    s.flush()
    r = coordinador.atender(texto, contexto, AlmacenBase(s, tarea, ahora, aviso_con_el_modelo=canal != "telefono"))
    if r.resumen:
        evento.tipo = "pregunta_derivada"
    evento.final = {"herramientas": r.usadas, "fuera_de_tema": r.fuera_de_tema, "resumen": r.resumen, "error": r.error,
                    **(marca or {})}
    _evento(s, tarea, "mensaje_agente", "sistema", r.respuesta, ahora, final=marca)
    return r


def guardar_sin_procesar(tarea_id: int, texto: str, ahora: datetime, canal: str = "chat") -> None:
    """Falló algo procesando el mensaje y se deshizo todo: se guarda en su propia transacción como pregunta pendiente,
    para que lo vea la administración."""
    with Session(engine()) as s, s.begin():
        tarea = s.scalars(select(Tarea).where(Tarea.id == tarea_id).with_for_update()).one()
        _evento(s, tarea, "pregunta_derivada", "proveedor", texto, ahora, final=_por_telefono(canal))
        _evento(s, tarea, "mensaje_agente", "sistema", SIN_PROCESAR, ahora)


# ------------------------------------------------------------------ lo que muestran el portal y el detalle


def mensajes(s: Session, tarea_id: int) -> list[dict]:
    """`clase`: `proveedor`, `asistente` o `administracion`, para la burbuja. `resumen`: lo que el agente le pasó a la
    administración, solo para el detalle de la tarea. `telefono`: si se dijo en la llamada."""
    filas = s.execute(select(TareaEvento.tipo, TareaEvento.texto, TareaEvento.final, TareaEvento.creado_en).where(
        TareaEvento.tarea_id == tarea_id, TareaEvento.tipo.in_(TIPOS_CHAT)).order_by(TareaEvento.id)).all()
    return [{"clase": {"proveedor": "proveedor", "administracion": "administracion"}.get(QUIEN[tipo], "asistente"),
             "quien": {"proveedor": "Proveedor", "administracion": "Administración"}.get(QUIEN[tipo], "Asistente"),
             "texto": texto or "", "fecha": creado.astimezone(ZONA), "derivada": tipo == "pregunta_derivada",
             "resumen": final.get("resumen") if isinstance(final, dict) else None,
             "telefono": isinstance(final, dict) and bool(final.get("telefono"))} for tipo, texto, final, creado in filas]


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
    """La fecha límite frena al asistente, no a la administración: acá vale también una fecha posterior."""
    motivo = agenda.validar_horario(s, tarea.consorcio_id, tarea.id, inicio, ahora, con_limite=False)
    if motivo:
        raise DatosInvalidos(f"Esa fecha no sirve: {motivo[1]}")


def responder(identidad: Identidad, tarea_id: int, texto: str, ahora: datetime, devolver: bool = False) -> None:
    """Lo ve el proveedor en su portal, y cierra la pregunta pendiente si había una. Con `devolver`, una tarea escalada
    se retoma: el asistente sigue la conversación."""
    texto = _texto(texto)
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        _exigir_estado(tarea, ESTADOS_TAREA_ABIERTA, "La tarea está cerrada: la conversación es solo para leer.")
        _evento(s, tarea, "mensaje_administracion", "administracion", texto, ahora, identidad.usuario_id)
        if devolver and tarea.estado == "escalada":
            _retomar(s, identidad, tarea, ahora)


def _confirmar(s: Session, identidad: Identidad, tarea: Tarea, origenes: tuple[str, ...], inicio: datetime,
               ahora: datetime) -> None:
    cambiar_estado(s, tarea.id, origenes, "confirmada", "administracion", identidad.usuario_id, ahora=ahora)
    s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_confirmada=inicio))
    avisos.al_confirmar(s, tarea.id, inicio, ahora)
    texto = CONFIRMADA_POR_LA_ADMINISTRACION.format(fecha=fecha_texto(inicio.astimezone(ZONA)))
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
            texto = SE_MANTIENE.format(fecha=fecha_texto(tarea.fecha_confirmada.astimezone(ZONA)))
            _evento(s, tarea, "mensaje_agente", "sistema", texto, ahora)
            return
        cambiar_estado(s, tarea.id, ("fecha_propuesta",), "esperando_proveedor", "administracion", identidad.usuario_id,
                       ahora=ahora)
        s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_propuesta=None))
        ofrecidos = ofrecer(contexto_de_tarea(s, tarea, ahora).agenda)
        texto = NO_ACEPTADA + ("\n\n" + coordinador.HORARIOS.format(horarios=", ".join(map(fecha_texto, ofrecidos)))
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


def _retomar(s: Session, identidad: Identidad, tarea: Tarea, ahora: datetime) -> None:
    """Si la visita confirmada sigue en pie (todavía no pasó), la tarea vuelve a `confirmada` con sus avisos; si no, a
    `esperando_proveedor`, sin fecha."""
    vigente = tarea.fecha_confirmada is not None and tarea.fecha_confirmada > ahora
    cambiar_estado(s, tarea.id, ("escalada",), "confirmada" if vigente else "esperando_proveedor", "administracion",
                   identidad.usuario_id, ahora=ahora)
    if vigente:
        s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_propuesta=None))
    else:
        s.execute(update(Tarea).where(Tarea.id == tarea.id).values(fecha_confirmada=None, fecha_propuesta=None))
        avisos.al_cancelar(s, tarea.id, ahora)


def retomar(identidad: Identidad, tarea_id: int, texto: str, ahora: datetime) -> None:
    """La escalada vuelve a manos del asistente (`_retomar`), con un mensaje al proveedor si se escribió uno."""
    texto = texto.strip() and _texto(texto)
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        _exigir_estado(tarea, ("escalada",), "Solo se retoma una tarea escalada.")
        _retomar(s, identidad, tarea, ahora)
        if texto:
            _evento(s, tarea, "mensaje_administracion", "administracion", texto, ahora, identidad.usuario_id)


def cancelar(identidad: Identidad, tarea_id: int, ahora: datetime) -> None:
    with Session(engine()) as s, s.begin():
        tarea = _tarea_de(s, identidad, tarea_id)
        _exigir_estado(tarea, ESTADOS_TAREA_ABIERTA, "La tarea ya está cerrada.")
        publicado = tarea.estado != "pendiente"
        cambiar_estado(s, tarea.id, ESTADOS_TAREA_ABIERTA, "cancelada", "administracion", identidad.usuario_id, ahora=ahora)
        avanzar_vencimiento(s, tarea.id)
        avisos.al_cancelar(s, tarea.id, ahora)
        if publicado:
            _evento(s, tarea, "mensaje_agente", "sistema", CANCELADA_POR_LA_ADMINISTRACION, ahora)

