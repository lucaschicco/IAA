"""Agente coordinador: un turno de la conversación con el proveedor.

    START → interpretar ─┬→ decidir ─→ responder → END
                         └───────────→ responder      (modelo caído o tope excedido)

- `interpretar` llama al modelo, que solo dice qué quiso decir el mensaje.
- `decidir` es código: valida la fecha con `agenda.py` y elige el paso. Si es una pregunta, el modelo la responde con los
  datos del trabajo y el código controla lo que escribió.
- `responder` arma el texto. Salvo la repregunta, todos son plantillas.

No toca la base: devuelve qué hacer y quien llama lo aplica. El contexto y el contador no van en el estado del grafo sino
por afuera: lo que está en el estado aparece en las trazas, y ahí los datos personales se tapan solo en los textos.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from ..config import config
from ..ingesta.skill import cargar_skill
from ..llm import Contador, invocar_estructurado, invocar_texto
from ..observabilidad import trazar_corrida
from ..texto import normalizar
from ..tope import tope_excedido
from . import baseline
from .agenda import DIAS, libres
from .interpretacion import (
    Contexto,
    InterpretacionCierre,
    InterpretacionProveedor,
    agenda_de,
    paso_siguiente,
)
from .tareas import ZONA

log = logging.getLogger("consorcio.mantenimiento")

PasoCoordinador = Literal["confirmar", "proponer_fecha", "repreguntar", "responder", "derivar_a_administracion", "reprogramar",
                          "escalar"]

MAX_MENSAJE = 1000  # caracteres de un mensaje que llegan al modelo
MAX_REDACTADO = 600  # caracteres de lo que redacta el modelo
MAX_TOKENS_REDACTADO = 400
MAX_OFRECIDOS = 5
DIAS_CALENDARIO = 28  # los que ve el modelo para ubicar un día de la semana

PEDIDO = ("Hola, te escribimos de {edificio} por {trabajo} ({equipo}). Se puede hacer hasta el {limite}. ¿Qué día y a qué hora "
          "podés venir?")
CONFIRMADA = "Tu visita quedó confirmada para el {fecha}. Si no es así, respondé por acá y lo corregimos."
PROPUESTA = "Gracias. Anotamos el {fecha}: la administración te lo confirma por acá."
RECORDATORIO = ("Tu visita quedó confirmada para el {fecha}. Si la querés cambiar, escribí el día y la hora; si no podés venir, "
                "avisanos por acá.")
CANCELADA = "Gracias por avisar. La visita del {fecha} quedó cancelada. ¿Qué otro día y a qué hora podés venir?"
RECHAZADA = "Gracias por avisar. Le informamos a la administración."
DERIVADA = "Le pasamos tu consulta a la administración, que te va a responder por acá."
ESCALADA = "Gracias, la administración te va a responder por acá."
REPREGUNTA = "Gracias por responder. ¿Qué día y a qué hora podés venir?"
VIGENTE = "Tu visita sigue confirmada para el {fecha}."
HORARIOS = "Horarios disponibles: {horarios}."

# Lo que no puede decir un texto del modelo: sonaría a una visita acordada
PROHIBIDAS_RESPUESTA = ("confirm",)
PROHIBIDAS_REPREGUNTA = ("confirm", "hoy", "mañana", "pasado", "semana", "te esperamos", "nos vemos")

ACCESO = {"encargado": "el encargado", "administracion": "la administración", "unidad": "una unidad del edificio",
          None: "no hace falta que nadie dé acceso"}


class ModeloNoDisponible(RuntimeError):
    """El tope de gasto está excedido: no se llama al modelo."""


class RespuestaPregunta(BaseModel):
    puede_responder: bool
    respuesta: str = ""


@dataclass(frozen=True)
class Trabajo:
    """Lo que el modelo puede contarle al proveedor."""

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
    historial: list[tuple[Literal["nosotros", "proveedor"], str]] = field(default_factory=list)
    visita_confirmada: datetime | None = None
    cancelaciones_previas: int = 0
    aprobar_fechas: bool = False  # el interruptor del consorcio

    @property
    def mensaje_previo(self) -> str:
        return next((texto for quien, texto in reversed(self.historial) if quien == "nosotros"), "")


@dataclass(frozen=True)
class Resultado:
    interpretacion: InterpretacionProveedor | None
    paso: PasoCoordinador
    inicio: datetime | None
    motivo: str | None  # si escala
    respuesta: str
    costo: dict


class EstadoCoordinador(TypedDict, total=False):
    mensaje: str
    interpretacion: InterpretacionProveedor
    paso: PasoCoordinador
    inicio: datetime
    motivo: str
    respuesta: str


# ------------------------------------------------------------------ modelo


def _exigir_tope() -> None:
    if tope_excedido():
        raise ModeloNoDisponible("tope de gasto excedido")


def _estructurado[T: BaseModel](contador: Contador, nodo: str, seccion: str, usuario: str, esquema: type[T]) -> T:
    _exigir_tope()
    return invocar_estructurado(contador, f"mantenimiento_{nodo}", cargar_skill(seccion, "mantenimiento"), usuario, esquema,
                                config.modelo_mantenimiento, config.proveedor_mantenimiento)


def _texto(contador: Contador, nodo: str, seccion: str, usuario: str) -> str:
    _exigir_tope()
    return invocar_texto(contador, f"mantenimiento_{nodo}", cargar_skill(seccion, "mantenimiento"), usuario,
                         config.modelo_mantenimiento, MAX_TOKENS_REDACTADO, config.proveedor_mantenimiento).strip()


def _bloque(nombre: str, texto: str) -> str:
    """Un texto delimitado como dato: no puede cerrar el bloque que lo marca."""
    return f"<{nombre}>\n{texto.replace('<', '‹')}\n</{nombre}>"


def interpretar_proveedor(mensaje: str, mensaje_previo: str, ahora: datetime, contador: Contador) -> InterpretacionProveedor:
    ahora = ahora.astimezone(ZONA)
    dias = [ahora.date() + timedelta(days=n) for n in range(1, DIAS_CALENDARIO + 1)]
    salida = _estructurado(contador, "interpretar", "interpretar_proveedor", "\n".join((
        _bloque("ahora", f"{_dia(ahora.date())} {ahora:%Y-%m-%d %H:%M}"),
        _bloque("calendario", "\n".join(f"{_dia(d)} {d.isoformat()}" for d in dias)),
        _bloque("mensaje_previo", mensaje_previo),
        _bloque("mensaje", mensaje[:MAX_MENSAJE]),
    )), InterpretacionProveedor)
    # Si el modelo le puso zona igual ("10:00Z"), la hora que escribió es la de Buenos Aires
    inicio = salida.inicio.replace(tzinfo=None) if salida.inicio else None
    return InterpretacionProveedor(intencion=salida.intencion, inicio=inicio)


def interpretar_cierre(texto: str, contador: Contador | None = None) -> InterpretacionCierre:
    """Lo que cuenta la administración después de la visita. Si el modelo falla, la excepción la maneja quien llama."""
    return _estructurado(contador or Contador(), "cierre", "interpretar_cierre", _bloque("reporte", texto[:MAX_MENSAJE]),
                         InterpretacionCierre)


def redactar_pedido(contexto: ContextoCoordinador, contador: Contador) -> str | None:
    """El primer mensaje al proveedor. None si el modelo falló o escribió un número que no está en los datos."""
    datos = _datos(contexto)
    try:
        texto = _texto(contador, "pedido", "redactar_pedido", _bloque("datos", datos))
    except Exception as e:
        log.warning("no se pudo redactar el pedido: %s", type(e).__name__)
        return None
    return texto if _controlado(texto, datos) else None


def pedido_plantilla(contexto: ContextoCoordinador) -> str:
    """El pedido si el modelo no está o no lo pudo redactar."""
    t = contexto.trabajo
    return PEDIDO.format(edificio=t.edificio, trabajo=t.tipo.lower(), equipo=t.equipo,
                         limite=contexto.agenda.limite.strftime("%d/%m/%Y"))


# ------------------------------------------------------------------ datos del trabajo y control de lo redactado


def _dia(fecha: date) -> str:
    return DIAS[fecha.weekday()].lower()


def _fecha(inicio: datetime) -> str:
    return f"{_dia(inicio.date())} {inicio:%d/%m} a las {inicio:%H:%M}"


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


def _numeros_y_dias(texto: str) -> set:
    plano = normalizar(texto)
    return {int(n) for n in re.findall(r"\d+", plano)} | {d for d in map(normalizar, DIAS) if re.search(rf"\b{d}s?\b", plano)}


def _controlado(texto: str, datos: str = "", prohibidas: tuple[str, ...] = ()) -> bool:
    """Nadie lee lo que redacta el modelo antes que el proveedor: los números y los días tienen que estar en los datos, y
    no puede tener palabras que empiecen con las prohibidas (sin distinguir mayúsculas ni tildes)."""
    plano = normalizar(texto)
    return (0 < len(texto) <= MAX_REDACTADO and _numeros_y_dias(texto) <= _numeros_y_dias(datos)
            and not any(re.search(rf"\b{normalizar(p)}", plano) for p in prohibidas))


# ------------------------------------------------------------------ nodos


def nodo_interpretar(estado: EstadoCoordinador, contexto: ContextoCoordinador, contador: Contador) -> dict:
    try:
        if config.proveedor_mantenimiento == "fake":
            # Solo la demo sin clave: el modelo simulado no interpreta, así que interpreta el baseline. Con Haiku no pasa
            # nunca, y la evaluación llama a `interpretar_proveedor`, que no tiene este atajo
            return {"interpretacion": baseline.interpretar_proveedor(estado["mensaje"], contexto.mensaje_previo,
                                                                      contexto.agenda.ahora)}
        return {"interpretacion": interpretar_proveedor(estado["mensaje"], contexto.mensaje_previo, contexto.agenda.ahora, contador)}
    except Exception as e:
        log.warning("no se pudo interpretar el mensaje del proveedor: %s", type(e).__name__)
        return {"paso": "escalar", "motivo": "modelo_no_disponible"}


def sigue_tras_interpretar(estado: EstadoCoordinador) -> Literal["decidir", "responder"]:
    return "responder" if estado.get("paso") else "decidir"


def _responder_pregunta(mensaje: str, contexto: ContextoCoordinador, contador: Contador) -> dict:
    datos = _datos(contexto)
    try:
        salida = _estructurado(contador, "responder", "responder_pregunta",
                               f"{_bloque('datos', datos)}\n{_bloque('mensaje', mensaje[:MAX_MENSAJE])}", RespuestaPregunta)
    except Exception as e:
        log.warning("no se pudo responder la pregunta del proveedor: %s", type(e).__name__)
        return {"paso": "escalar", "motivo": "modelo_no_disponible"}
    texto = salida.respuesta.strip()
    if salida.puede_responder and _controlado(texto, datos, PROHIBIDAS_RESPUESTA):
        return {"paso": "responder", "respuesta": texto}
    return {"paso": "derivar_a_administracion"}


def nodo_decidir(estado: EstadoCoordinador, contexto: ContextoCoordinador, contador: Contador) -> dict:
    i, visita = estado["interpretacion"], contexto.visita_confirmada
    inicio = i.inicio.replace(tzinfo=ZONA) if i.inicio else None
    if i.intencion == "pregunta":
        return _responder_pregunta(estado["mensaje"], contexto, contador)
    if i.intencion == "rechaza":
        return {"paso": "escalar", "motivo": "proveedor_rechaza"}
    if i.intencion == "cancela" and visita:
        if contexto.cancelaciones_previas:
            return {"paso": "escalar", "motivo": "segunda_cancelacion"}
        return _si_hay_horarios("reprogramar", contexto)
    if i.intencion in ("acepta", "ambigua") and visita and inicio in (None, visita.astimezone(ZONA)):
        return {"paso": "responder"}  # "gracias, nos vemos": se le recuerda la fecha
    if i.intencion != "cancela" and paso_siguiente(i, contexto.agenda) == "proponer_fecha":
        return {"paso": "proponer_fecha" if contexto.aprobar_fechas else "confirmar", "inicio": inicio}
    return _si_hay_horarios("repreguntar", contexto)


def _si_hay_horarios(paso: PasoCoordinador, contexto: ContextoCoordinador) -> dict:
    """Sin ningún horario para ofrecer no tiene sentido pedirle otra fecha: lo resuelve la administración."""
    if libres(agenda_de(contexto.agenda)):
        return {"paso": paso}
    if paso == "repreguntar" and contexto.visita_confirmada:
        return {"paso": "responder"}  # la visita que ya tiene sigue en pie
    return {"paso": "escalar", "motivo": "sin_fecha_confirmada"}


def _ofrecidos(contexto: ContextoCoordinador) -> list[datetime]:
    """El primero de cada día y, si los días no alcanzan, los que siguen."""
    todos = libres(agenda_de(contexto.agenda))
    por_dia = {h.date(): h for h in reversed(todos)}
    elegidos = sorted(por_dia.values())[:MAX_OFRECIDOS]
    resto = [h for h in todos if h not in elegidos]
    return sorted(elegidos + resto[:MAX_OFRECIDOS - len(elegidos)])


def _repregunta(mensaje: str, contador: Contador) -> str:
    """Si el modelo falla o no respeta el control, la plantilla: el mensaje ya se entendió."""
    try:
        texto = _texto(contador, "repreguntar", "redactar_repregunta", _bloque("mensaje", mensaje[:MAX_MENSAJE]))
    except Exception as e:
        log.warning("no se pudo redactar la repregunta: %s", type(e).__name__)
        return REPREGUNTA
    return texto if _controlado(texto, prohibidas=PROHIBIDAS_REPREGUNTA) else REPREGUNTA


def nodo_responder(estado: EstadoCoordinador, contexto: ContextoCoordinador, contador: Contador) -> dict:
    paso = estado["paso"]
    visita = contexto.visita_confirmada and _fecha(contexto.visita_confirmada.astimezone(ZONA))
    if paso == "confirmar":
        return {"respuesta": CONFIRMADA.format(fecha=_fecha(estado["inicio"]))}
    if paso == "proponer_fecha":
        return {"respuesta": PROPUESTA.format(fecha=_fecha(estado["inicio"]))}
    if paso == "escalar":
        return {"respuesta": RECHAZADA if estado["motivo"] == "proveedor_rechaza" else ESCALADA}
    if paso == "responder" and not estado.get("respuesta"):
        return {"respuesta": RECORDATORIO.format(fecha=visita)}
    if paso == "repreguntar":
        texto = _repregunta(estado["mensaje"], contador)
    elif paso == "reprogramar":
        texto = CANCELADA.format(fecha=visita)
    else:
        texto = estado.get("respuesta") or DERIVADA
    if visita and paso != "reprogramar":  # sigue en pie: además, así el próximo mensaje se entiende contra esa fecha
        texto += "\n\n" + VIGENTE.format(fecha=visita)
    ofrecidos = _ofrecidos(contexto)
    if ofrecidos and (not visita or paso in ("repreguntar", "reprogramar")):
        texto += "\n\n" + HORARIOS.format(horarios=", ".join(_fecha(h) for h in ofrecidos))
    return {"respuesta": texto}


def construir_grafo(contexto: ContextoCoordinador, contador: Contador):
    g = StateGraph(EstadoCoordinador)
    g.add_node("interpretar", lambda estado: nodo_interpretar(estado, contexto, contador))
    g.add_node("decidir", lambda estado: nodo_decidir(estado, contexto, contador))
    g.add_node("responder", lambda estado: nodo_responder(estado, contexto, contador))
    g.add_edge(START, "interpretar")
    g.add_conditional_edges("interpretar", sigue_tras_interpretar, ["decidir", "responder"])
    g.add_edge("decidir", "responder")
    g.add_edge("responder", END)
    return g.compile()


def coordinar(mensaje: str, contexto: ContextoCoordinador) -> Resultado:
    """Un mensaje del proveedor. No escribe en la base (salvo el gasto): quien llama aplica el paso."""
    contador = Contador(consorcio_id=contexto.consorcio_id)
    etiquetas = {"consorcio": contexto.consorcio_id, "mantenimiento_proveedor": config.proveedor_mantenimiento,
                 "mantenimiento_modelo": config.modelo_mantenimiento}
    with trazar_corrida("mantenimiento", etiquetas) as traza:
        final = construir_grafo(contexto, contador).invoke({"mensaje": mensaje})
        traza.registrar_metricas({"paso": final["paso"]}, {"costo_usd": contador.costo_total()})
    return Resultado(interpretacion=final.get("interpretacion"), paso=final["paso"], inicio=final.get("inicio"),
                     motivo=final.get("motivo"), respuesta=final["respuesta"], costo=contador.resumen())
