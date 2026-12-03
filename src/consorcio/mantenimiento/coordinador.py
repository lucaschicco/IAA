"""Agente coordinador: un mensaje del proveedor, respondido por un agente con herramientas.

    START → modelo ─┬→ herramientas → modelo …   (hasta MAX_HERRAMIENTAS llamadas por mensaje)
                    └→ END                         (responde, falla o se pasa del límite)

- El modelo ve el skill, los datos del trabajo y la conversación, y decide qué herramienta usar (`herramientas.py`): ver
  horarios libres, verificar uno, confirmar la visita, registrar una cancelación, pasar a la administración, escalar o
  marcar el mensaje fuera de tema.
- Las fechas las valida el código y los estados los cambian las herramientas, con el almacén que les pasan.
- El código pone la última palabra sobre lo guardado: si `confirmar_visita` guardó una fecha, agrega una línea fija con la
  fecha exacta; si la respuesta afirma que algo quedó confirmado, no se guardó nada y no hay una visita confirmada
  vigente, la reemplaza por una que pide día y hora.

También están acá `interpretar_cierre` (para la parte 8) y el pedido inicial. El contexto, el contador y las herramientas
no van en el estado del grafo sino por afuera: lo que está en el estado aparece en las trazas, y ahí los datos personales
se tapan solo en los textos.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from ..config import config
from ..ingesta.skill import cargar_skill
from ..llm import Contador, _texto_de, invocar_estructurado, invocar_texto, obtener_llm
from ..texto import normalizar
from ..tope import tope_excedido
from . import baseline
from .agenda import DIAS
from .herramientas import (
    Almacen,
    Herramientas,
    fecha_hablada,
    fecha_texto,
    franjas,
    libres_filtrados,
    ofrecer,
)
from .interpretacion import Contexto, InterpretacionCierre
from .tareas import ZONA
from .trazas import trazar_paso

log = logging.getLogger("consorcio.mantenimiento")

MAX_MENSAJE = 1000  # caracteres de un mensaje que llegan al modelo
MAX_HERRAMIENTAS = 10  # llamadas por mensaje: un freno contra bucles
MAX_TOKENS_RESPUESTA = 2000  # incluye lo que piensa el modelo antes de responder (Haiku 5.5 piensa por defecto)
MAX_REDACTADO = 600  # caracteres del pedido
DIAS_CALENDARIO = 28  # los que ve el modelo para ubicar un día de la semana

PEDIDO = ("Hola, te escribimos de {edificio} por {trabajo} ({equipo}). Se puede hacer hasta el {limite}. ¿Qué día y a qué hora "
          "podés venir?")
ESCALADA = "Gracias, la administración te responde por acá."
ESCALADA_POR_TELEFONO = "Gracias. La administración te responde por el link que te compartió."
PEDIR_DIA_Y_HORA = "¿Qué día y a qué hora podés venir?"
HORARIOS = "Estos horarios están libres: {horarios}."
OPCIONES_EN_EL_CHAT = 3  # los horarios de la respuesta fija que pide día y hora
LINEA_CONFIRMADA = "Visita confirmada: {fecha}."
LINEA_PROPUESTA = "Fecha propuesta, la administración la confirma: {fecha}."
CANAL_TELEFONO = "Teléfono: lo que respondas se le dice por voz al proveedor, en una llamada."
# Por teléfono cada segundo se escucha: menos pensamiento (solo con Anthropic; el chat, que es lo evaluado, no cambia)
PENSAMIENTO_POR_TELEFONO = {"thinking": {"type": "disabled"}}  # en Haiku 5.5, "effort": "low" casi no lo bajaba
# La respuesta fija que pide día y hora, por teléfono: primero el día, sin listas de horarios
PEDIR_DIA = "¿Qué día podés venir?"
TENGO = "Tengo {dias}."
DIAS_POR_TELEFONO = 2
# Afirmar que algo quedó confirmado o agendado (sin tildes ni mayúsculas: se compara con `normalizar`). No una pregunta
# ("¿te confirmo el jueves?") ni una intención ("lo verifico para dejarlo confirmado")
AFIRMA_CONFIRMADO = re.compile(r"\b(?:queda|quedo|quedan|quedaron|esta|estan|ya esta)\b(?:\s+\w+){0,4}\s+(?:confirmad|agendad|reservad)"
                               r"|\bte esperamos el\b|\b(?:visita|turno) (?:confirmad|agendad)|\bconfirmad[oa]s? (?:para|el)\b")

# Decirle al proveedor que algo le pasó o le queda a la administración, o que la administración le responde (sin tildes ni
# mayúsculas: se compara con `normalizar`). No una pregunta ("¿querés que se lo pase a la administración?")
PROMETE_ADMINISTRACION = re.compile(
    r"\b(?:pase|paso|pasamos|deje|dejo|dejamos|derive|derivo|derivamos|anote|avise|consulto|consulte)\b(?:\s+\w+){0,3}"
    r"\s+(?:a|con) la administracion|\badministracion (?:que )?(?:te |le |se )?(?:va a |lo va a |lo )?"
    r"(?:respond|contest|escrib|comunic|llam)")
RESULTADO_POR_EL_CODIGO = "La respuesta le decía al proveedor que la administración le responde: lo pasó el código"

# "La semana que viene", "la próxima semana", "la semana siguiente"… (se compara con `normalizar`)
PROXIMA_SEMANA = re.compile(r"\b(?:semana (?:que viene|proxima|siguiente)|(?:proxima|siguiente) semana)\b")

ACCESO = {"encargado": "el encargado", "administracion": "la administración", "unidad": "una unidad del edificio",
          None: "no hace falta que nadie dé acceso"}


class ModeloNoDisponible(RuntimeError):
    """El tope de gasto está excedido: no se llama al modelo."""


@dataclass(frozen=True)
class Trabajo:
    """Lo que el agente puede contarle al proveedor."""

    equipo: str
    tipo: str
    edificio: str
    direccion: str | None = None
    acceso_lo_da: str | None = None


@dataclass(frozen=True)
class ContextoCoordinador:
    consorcio_id: str
    agenda: Contexto  # `ocupados` no incluye la visita de esta tarea
    trabajo: Trabajo
    historial: list[tuple[Literal["nosotros", "administracion", "proveedor"], str]] = field(default_factory=list)
    visita_confirmada: datetime | None = None
    cancelaciones_previas: int = 0
    aprobar_fechas: bool = False  # el interruptor del consorcio
    fuera_de_tema_seguidos: int = 0  # mensajes anteriores del proveedor, seguidos, marcados fuera de tema
    tarea_id: int | None = None  # solo para MLflow: la conversación de la tarea es la sesión de la traza
    canal: Literal["chat", "telefono"] = "chat"  # por teléfono, la respuesta se dice por voz (`llamadas.py`)
    # Todo lo que escribió la administración en la conversación de la tarea, con la fecha de cada mensaje
    respuestas_de_la_administracion: list[tuple[date, str]] = field(default_factory=list)

    @property
    def mensaje_previo(self) -> str:
        return next((texto for quien, texto in reversed(self.historial) if quien != "proveedor"), "")

    def lo_propuso_la_administracion(self, dia: date) -> bool:
        """La administración nombró ese día (su número o su día de la semana), o dijo "la semana que viene" y el día cae
        de lunes a domingo de la semana siguiente a su mensaje, en cualquier mensaje de la conversación de la tarea
        (un paso posterior a la administración no lo anula): el agente puede confirmarlo aunque sea posterior a la fecha
        límite."""
        for escrito, texto in self.respuestas_de_la_administracion:
            lunes = escrito + timedelta(days=7 - escrito.weekday())
            if ({dia.day, normalizar(DIAS[dia.weekday()])} & _numeros_y_dias(texto)
                    or (PROXIMA_SEMANA.search(normalizar(texto)) and lunes <= dia < lunes + timedelta(days=7))):
                return True
        return False


@dataclass(frozen=True)
class Resultado:
    respuesta: str
    guardado: tuple[datetime, bool] | None  # inicio y si quedó propuesta
    cancelada: bool
    motivo: str | None  # si escaló
    resumen: str | None  # si quedó como pregunta para la administración
    fuera_de_tema: bool
    usadas: list[dict]  # herramientas, con sus argumentos y resultados
    error: bool  # el modelo falló, el tope está excedido o se pasó del límite de herramientas
    costo: dict
    cortar: bool = False  # por teléfono: el agente dio por terminada la conversación (`cortar_llamada`)


class EstadoAgente(TypedDict):
    mensajes: Annotated[list, add_messages]
    llamadas: int  # herramientas usadas en este mensaje
    fallo: bool


# ------------------------------------------------------------------ modelo


def _exigir_tope() -> None:
    if tope_excedido():
        raise ModeloNoDisponible("tope de gasto excedido")


def _bloque(nombre: str, texto: str) -> str:
    """Un texto delimitado como dato: no puede cerrar el bloque que lo marca."""
    return f"<{nombre}>\n{texto.replace('<', '‹')}\n</{nombre}>"


def interpretar_cierre(texto: str, contador: Contador | None = None) -> InterpretacionCierre:
    """Lo que cuenta la administración después de la visita. Si el modelo falla, la excepción la maneja quien llama."""
    _exigir_tope()
    contador = contador or Contador()
    with trazar_paso("reporte-visita", contador.consorcio_id, contador=contador):
        return invocar_estructurado(contador, "mantenimiento_cierre", cargar_skill("interpretar_cierre", "mantenimiento"),
                                    _bloque("reporte", texto[:MAX_MENSAJE]), InterpretacionCierre,
                                    modelo=config.modelo_mantenimiento, proveedor=config.proveedor_mantenimiento)


def redactar_pedido(contexto: ContextoCoordinador, contador: Contador) -> str | None:
    """El primer mensaje al proveedor. None si el modelo falló o escribió un número que no está en los datos."""
    datos = _datos(contexto)
    try:
        _exigir_tope()
        with trazar_paso("pedido", contexto.consorcio_id, contexto.tarea_id, contador=contador):
            texto = invocar_texto(contador, "mantenimiento_pedido", cargar_skill("redactar_pedido", "mantenimiento"),
                                  _bloque("datos", datos), modelo=config.modelo_mantenimiento,
                                  max_tokens=MAX_TOKENS_RESPUESTA, proveedor=config.proveedor_mantenimiento).strip()
    except Exception as e:
        log.warning("no se pudo redactar el pedido: %s", type(e).__name__)
        return None
    return texto if 0 < len(texto) <= MAX_REDACTADO and _numeros_y_dias(texto) <= _numeros_y_dias(datos) else None


def pedido_plantilla(contexto: ContextoCoordinador) -> str:
    """El pedido si el modelo no está o no lo pudo redactar."""
    t = contexto.trabajo
    return PEDIDO.format(edificio=t.edificio, trabajo=t.tipo.lower(), equipo=t.equipo,
                         limite=contexto.agenda.limite.strftime("%d/%m/%Y"))


def _numeros_y_dias(texto: str) -> set:
    plano = normalizar(texto)
    return {int(n) for n in re.findall(r"\d+", plano)} | {d for d in map(normalizar, DIAS) if re.search(rf"\b{d}s?\b", plano)}


# ------------------------------------------------------------------ lo que ve el agente


def _dia(fecha: date) -> str:
    return DIAS[fecha.weekday()].lower()


def _datos(contexto: ContextoCoordinador) -> str:
    t, a = contexto.trabajo, contexto.agenda
    minutos = int(a.duracion.total_seconds() // 60)
    horario = ", ".join(f"{DIAS[dia].lower()} de {desde:%H:%M} a {hasta:%H:%M}" for dia, (desde, hasta) in sorted(a.horario.items()))
    lineas = [f"Trabajo: {t.equipo}, {t.tipo}", f"Edificio: {t.edificio}",
              f"Duración estimada: {minutos} minutos ({minutos / 60:g} horas)", f"Quién da el acceso: {ACCESO[t.acceso_lo_da]}",
              f"Horario de visitas: {horario}", f"Fecha límite: {_dia(a.limite)} {a.limite:%d/%m/%Y}"]
    if t.direccion:
        lineas.insert(2, f"Dirección: {t.direccion}")
    return "\n".join(lineas)


def _situacion(contexto: ContextoCoordinador) -> str:
    """Los datos del trabajo y en qué está la coordinación. El calendario evita que el modelo calcule en qué fecha cae un
    día de la semana."""
    ahora = contexto.agenda.ahora.astimezone(ZONA)
    dias = [ahora.date() + timedelta(days=n) for n in range(1, DIAS_CALENDARIO + 1)]
    visita = contexto.visita_confirmada
    return "\n".join((
        _bloque("datos", _datos(contexto)),
        _bloque("ahora", f"{_dia(ahora.date())} {ahora:%Y-%m-%d %H:%M}"),
        _bloque("calendario", "\n".join(f"{_dia(d)} {d.isoformat()}" for d in dias)),
        _bloque("visita_confirmada", fecha_texto(visita.astimezone(ZONA)) if visita else "ninguna"),
        _bloque("aprobacion", "La administración aprueba las fechas: confirmar_visita las deja propuestas." if contexto.aprobar_fechas
                else "confirmar_visita confirma la fecha."),
        *([_bloque("canal", CANAL_TELEFONO)] if contexto.canal == "telefono" else []),
        _bloque("horarios_libres", _horarios_libres(contexto)),
    ))


def _fecha(contexto: ContextoCoordinador, inicio: datetime) -> str:
    """Por teléfono, como se dice ("el jueves 10 de diciembre a las 10 de la mañana"); en el chat, "jueves 10/12 a las 10:00"."""
    return fecha_hablada(inicio) if contexto.canal == "telefono" else fecha_texto(inicio)


def _mensajes(mensaje: str, contexto: ContextoCoordinador) -> list:
    """El skill como sistema; los datos, como primer mensaje del usuario (la API pide empezar por uno); después la
    conversación con sus roles, y el mensaje nuevo al final."""
    mensajes: list = [SystemMessage(cargar_skill("agente", "mantenimiento")), HumanMessage(_situacion(contexto))]
    for quien, texto in contexto.historial:
        if quien == "proveedor":
            mensajes.append(HumanMessage(texto[:MAX_MENSAJE]))
        else:
            mensajes.append(AIMessage(f"Administración: {texto}" if quien == "administracion" else texto))
    mensajes.append(HumanMessage(mensaje[:MAX_MENSAJE]))
    return mensajes


# ------------------------------------------------------------------ grafo


def _horarios_libres(contexto: ContextoCoordinador) -> str:
    """Todos hasta la fecha límite, agrupados por día en franjas, como se dicen (`franjas`): así casi nunca hace falta
    `ver_horarios_libres`, y habla de días y franjas en vez de leer listas de horarios. Las herramientas validan igual."""
    horarios = libres_filtrados(contexto.agenda)
    return franjas(horarios) if horarios else "ninguno hasta la fecha límite"


def construir_grafo(h: Herramientas, contador: Contador):
    modelo = config.modelo_mantenimiento
    por_telefono = h.c.canal == "telefono" and config.proveedor_mantenimiento == "anthropic"
    llm = obtener_llm(modelo, MAX_TOKENS_RESPUESTA, config.proveedor_mantenimiento).bind_tools(
        h.como_tools(), **(PENSAMIENTO_POR_TELEFONO if por_telefono else {}))

    def nodo_modelo(estado: EstadoAgente) -> dict:
        try:
            _exigir_tope()
            contador.verificar_presupuesto()
            t0 = time.perf_counter()
            respuesta = llm.invoke(estado["mensajes"])
            contador.registrar("mantenimiento_agente", modelo, getattr(respuesta, "usage_metadata", None), time.perf_counter() - t0)
        except Exception as e:
            log.warning("el agente de mantenimiento no pudo responder: %s", type(e).__name__)
            return {"fallo": True}
        return {"mensajes": [respuesta]}

    def nodo_herramientas(estado: EstadoAgente) -> dict:
        pedidas = estado["mensajes"][-1].tool_calls
        salidas = [ToolMessage(h.ejecutar(c["name"], c["args"]), tool_call_id=c["id"]) for c in pedidas]
        return {"mensajes": salidas, "llamadas": estado["llamadas"] + len(pedidas)}

    def sigue(estado: EstadoAgente) -> Literal["herramientas", "__end__"]:
        """Si pide más herramientas de las que quedan, no se ejecuta ninguna y termina: queda para la administración."""
        if estado["fallo"]:
            return END
        pedidas = estado["mensajes"][-1].tool_calls
        return "herramientas" if pedidas and estado["llamadas"] + len(pedidas) <= MAX_HERRAMIENTAS else END

    g = StateGraph(EstadoAgente)
    g.add_node("modelo", nodo_modelo)
    g.add_node("herramientas", nodo_herramientas)
    g.add_edge(START, "modelo")
    g.add_conditional_edges("modelo", sigue, ["herramientas", END])
    g.add_edge("herramientas", "modelo")
    return g.compile()


def _demo(mensaje: str, contexto: ContextoCoordinador, h: Herramientas) -> str:
    """Solo con el modelo simulado (la demo sin clave), que no conversa: el baseline interpreta y se llama a las mismas
    herramientas que usaría el agente. Con un modelo real no pasa nunca."""
    i = baseline.interpretar_proveedor(mensaje, contexto.mensaje_previo, contexto.agenda.ahora)
    if i.intencion in ("acepta", "propone") and i.inicio:
        h.ejecutar("confirmar_visita", {"inicio": f"{i.inicio:%Y-%m-%d %H:%M}"})
        if h.guardado:
            return "¡Gracias!"
    elif i.intencion == "cancela":
        h.ejecutar("registrar_cancelacion", {})
        if h.cancelada:
            return f"Gracias por avisar. {_pedir_dia_y_hora(contexto)}"
    elif i.intencion == "rechaza":
        h.ejecutar("escalar", {"motivo": "proveedor_rechaza"})
    elif i.intencion == "pregunta":
        h.ejecutar("pasar_a_administracion", {"resumen": mensaje[:300]})
        return "Le pasamos tu consulta a la administración, que te responde por acá."
    return _escalada(contexto) if h.motivo else _pedir_dia_y_hora(contexto)


def _afirma_confirmado(texto: str) -> bool:
    return _afirma(AFIRMA_CONFIRMADO, texto)


def _afirma(patron: re.Pattern, texto: str) -> bool:
    """Alguna frase que no es una pregunta dice lo que busca `patron`."""
    return any(patron.search(normalizar(frase)) for frase in re.findall(r"[^.!?\n]+[.!?\n]?", texto)
               if "?" not in frase and "¿" not in frase)


def _cortada(respuesta) -> bool:
    """El modelo llegó al tope de tokens: el texto quedó a medio escribir. LangChain lo normaliza igual en todos los
    proveedores."""
    return (getattr(respuesta, "response_metadata", None) or {}).get("normalized_finish_reason") == "length"


def _escalada(contexto: ContextoCoordinador) -> str:
    """La respuesta fija cuando queda para la administración. Por teléfono no hay un "acá": le responde por el link."""
    return ESCALADA_POR_TELEFONO if contexto.canal == "telefono" else ESCALADA


def _pedir_dia_y_hora(contexto: ContextoCoordinador) -> str:
    """En el chat, hasta `OPCIONES_EN_EL_CHAT` horarios libres. Por teléfono, sin listas: los dos primeros días con
    horarios libres."""
    if contexto.canal == "telefono":
        dias = list(dict.fromkeys(h.date() for h in libres_filtrados(contexto.agenda)))[:DIAS_POR_TELEFONO]
        tengo = TENGO.format(dias=" o ".join(f"el {_dia(d)} {d.day}" for d in dias)) if dias else ""
        return f"{PEDIR_DIA} {tengo}".strip()
    horarios = ofrecer(contexto.agenda, OPCIONES_EN_EL_CHAT)
    lista = HORARIOS.format(horarios=", ".join(_fecha(contexto, h) for h in horarios)) if horarios else ""
    return f"{PEDIR_DIA_Y_HORA} {lista}".strip()


def atender(mensaje: str, contexto: ContextoCoordinador, almacen: Almacen) -> Resultado:
    """Un mensaje del proveedor. Las herramientas guardan en `almacen`; acá se arma la respuesta final."""
    contador = Contador(consorcio_id=contexto.consorcio_id)
    h = Herramientas(contexto, almacen)
    error = False
    etiquetas = {"mantenimiento_proveedor": config.proveedor_mantenimiento, "mantenimiento_modelo": config.modelo_mantenimiento}
    sesion = f"tarea-{contexto.tarea_id}" if contexto.tarea_id is not None else None
    with trazar_paso("respuesta-proveedor", contexto.consorcio_id, contexto.tarea_id, contador=contador, sesion=sesion,
                     etiquetas=etiquetas) as (traza, _):
        if config.proveedor_mantenimiento == "fake":
            respuesta = _demo(mensaje, contexto, h)
        else:
            final = construir_grafo(h, contador).invoke({"mensajes": _mensajes(mensaje, contexto), "llamadas": 0, "fallo": False})
            ultimo = final["mensajes"][-1]
            # Falló, se pasó del límite de herramientas o la respuesta se cortó por `MAX_TOKENS_RESPUESTA`
            error = final["fallo"] or bool(getattr(ultimo, "tool_calls", None)) or _cortada(ultimo)
            respuesta = "" if error else _texto_de(ultimo.content).strip()
        vigente = contexto.visita_confirmada is not None and not h.cancelada  # "sigue confirmada" es verdad
        if error:  # queda para la administración, sin escalar: puede que no haya nada que escalar
            h.resumen = h.resumen or "El asistente no pudo procesar el mensaje"
            respuesta = _escalada(contexto)
        elif not h.guardado and not h.motivo and not vigente and _afirma_confirmado(respuesta):
            respuesta = _pedir_dia_y_hora(contexto)  # habló de confirmar sin haber guardado nada ni tener visita
        if not error and not h.motivo and not h.resumen and _afirma(PROMETE_ADMINISTRACION, respuesta):
            # Le dijo que la administración le responde sin pasárselo: si no, la administración no se entera
            h.pasar_a_administracion(mensaje)
            h.usadas.append({"herramienta": "pasar_a_administracion", "argumentos": {"resumen": h.resumen},
                             "resultado": RESULTADO_POR_EL_CODIGO})
        if not respuesta:
            respuesta = _escalada(contexto) if h.motivo or h.resumen else _pedir_dia_y_hora(contexto)
        if h.guardado:
            inicio, propuesta = h.guardado
            respuesta += "\n\n" + (LINEA_PROPUESTA if propuesta else LINEA_CONFIRMADA).format(fecha=_fecha(contexto, inicio))
        # Lo del contador (llamadas, tokens, costo, segundos) lo registra `trazar_paso` al salir
        traza.registrar_metricas({"herramientas": ",".join(u["herramienta"] for u in h.usadas)},
                                 {"herramientas": len(h.usadas), "guardo": int(bool(h.guardado)), "cancelo": int(h.cancelada),
                                  "escalo": int(bool(h.motivo)), "error": int(error)})
    return Resultado(respuesta=respuesta, guardado=h.guardado, cancelada=h.cancelada, motivo=h.motivo, resumen=h.resumen,
                     fuera_de_tema=h.fuera_de_tema, usadas=h.usadas, error=error, costo=contador.resumen(),
                     cortar=h.cortar)
