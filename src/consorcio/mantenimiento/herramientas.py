"""Las herramientas del agente coordinador. Reciben el contexto de la tarea y un almacén donde guardar: en producción,
la base (`conversacion.AlmacenBase`, en la transacción del mensaje); en la evaluación, `AlmacenEnMemoria`.

Las fechas las valida el código con las reglas de `agenda.py`: el modelo elige qué herramienta usar, pero no decide si
un horario sirve.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import Literal, Protocol

from langchain_core.tools import StructuredTool

from .agenda import DIAS, MOTIVOS_HORARIO, PASO, _motivo, libres
from .interpretacion import agenda_de
from .tareas import MOTIVO_SEGUNDA_CANCELACION, ZONA

MAX_OFRECIDOS = 8
DURACION_MINIMA, DURACION_MAXIMA = 30, 480  # minutos
FUERA_DE_TEMA_PARA_ESCALAR = 3  # mensajes seguidos
# Con una visita confirmada, estos motivos no escalan: la visita sigue en pie y queda una pregunta para la administración
NO_TOCAN_LA_VISITA = {"fuera_de_tema": "Tres mensajes seguidos fuera de tema", "agresivo": "El proveedor fue agresivo"}
FORMATO = "%Y-%m-%d %H:%M"
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre",
         "diciembre")
FRANJAS = "Las horas en que se puede empezar, cada media hora, por día:\n"  # `franjas`
MAX_DIAS_RANGO = 31  # de `ver_horarios_libres`, si se da `hasta`
# Los motivos que valen para todo el día, sin importar la hora
MOTIVOS_DEL_DIA = {MOTIVOS_HORARIO[c] for c in ("pasado", "despues_del_vencimiento_siguiente", "despues_del_vencimiento", "feriado")}
NOMBRES = ("ver_horarios_libres", "verificar_horario", "confirmar_visita", "registrar_cancelacion", "pasar_a_administracion",
           "escalar", "marcar_fuera_de_tema", "registrar_duracion", "cortar_llamada")
SOLO_POR_TELEFONO = ("cortar_llamada",)


class Almacen(Protocol):
    def guardar_fecha(self, inicio: datetime, propuesta: bool) -> None: ...
    def cancelar(self) -> None: ...
    def escalar(self, motivo: str) -> None: ...
    def registrar_duracion(self, minutos: int) -> None: ...


class AlmacenEnMemoria:
    """Para la evaluación y los tests: anota lo que se habría guardado."""

    def __init__(self):
        self.hechos: list[tuple] = []

    def guardar_fecha(self, inicio: datetime, propuesta: bool) -> None:
        self.hechos.append(("guardar_fecha", inicio, propuesta))

    def cancelar(self) -> None:
        self.hechos.append(("cancelar",))

    def escalar(self, motivo: str) -> None:
        self.hechos.append(("escalar", motivo))

    def registrar_duracion(self, minutos: int) -> None:
        self.hechos.append(("registrar_duracion", minutos))


def fecha_texto(inicio: datetime) -> str:
    return f"{DIAS[inicio.weekday()].lower()} {inicio:%d/%m} a las {inicio:%H:%M}"


def _hora(h: datetime) -> str:
    """"las 9", "la 1 y media": sin la parte del día."""
    hora = h.hour % 12 or 12
    minutos = {0: "", 15: " y cuarto", 30: " y media"}.get(h.minute, f" y {h.minute}")
    return f"{'la' if hora == 1 else 'las'} {hora}{minutos}"


def _parte_del_dia(h: datetime) -> str:
    return "de la mañana" if h.hour < 12 else "del mediodía" if h.hour == 12 else "de la tarde" if h.hour < 20 else "de la noche"


def _hora_hablada(h: datetime) -> str:
    return f"{_hora(h)} {_parte_del_dia(h)}"


def fecha_hablada(inicio: datetime) -> str:
    """"el viernes 4 de diciembre a las 2 de la tarde": por teléfono, la voz lee los números."""
    i = inicio.astimezone(ZONA)
    return f"el {DIAS[i.weekday()].lower()} {i.day} de {MESES[i.month - 1]} a {_hora_hablada(i)}"


def _franja(desde: datetime, hasta: datetime) -> str:
    """"de las 9 a las 10 y media de la mañana", "de las 11 de la mañana a las 2 de la tarde", "a las 5 de la tarde"."""
    if desde == hasta:
        return f"a {_hora_hablada(desde)}"
    inicio = _hora(desde) if _parte_del_dia(desde) == _parte_del_dia(hasta) else _hora_hablada(desde)
    return f"de {inicio} a {_hora_hablada(hasta)}"


def _dia_largo(d: date) -> str:
    """"viernes 4 de diciembre (2026-12-04)"."""
    return f"{DIAS[d.weekday()].lower()} {d.day} de {MESES[d.month - 1]} ({d.isoformat()})"


def franjas(horarios: list[datetime]) -> str:
    """Los inicios agrupados por día y, en cada día, en franjas seguidas, como se dicen. Una línea por día:
    "viernes 4 de diciembre (2026-12-04): de las 9 a las 10 y media de la mañana, y de la 1 a las 5 de la tarde"."""
    dias: dict[date, list[list[datetime]]] = {}
    for h in sorted(horarios):
        tramos = dias.setdefault(h.date(), [])
        if tramos and h - tramos[-1][-1] == PASO:
            tramos[-1].append(h)
        else:
            tramos.append([h])
    return FRANJAS + "\n".join(f"{_dia_largo(d)}: " + ", y ".join(_franja(t[0], t[-1]) for t in tramos)
                               for d, tramos in dias.items())


def libres_filtrados(contexto, desde: date | None = None, hasta: date | None = None, desde_hora: str | None = None,
                     hasta_hora: str | None = None) -> list[datetime]:
    """Todos los inicios libres, con los filtros de `ver_horarios_libres`."""
    return [h for h in libres(agenda_de(contexto))
            if not ((desde and h.date() < desde) or (hasta and h.date() > hasta)
                    or (desde_hora and f"{h:%H:%M}" < desde_hora) or (hasta_hora and f"{h:%H:%M}" > hasta_hora))]


def ofrecer(contexto, cuantos: int = MAX_OFRECIDOS) -> list[datetime]:
    """Hasta `cuantos` horarios libres, repartidos entre días y entre mañana y tarde: primero uno de cada día y
    turno, después el segundo de cada uno, y así."""
    grupos: dict[tuple, list[datetime]] = {}
    for h in libres_filtrados(contexto):
        grupos.setdefault((h.date(), h.hour >= 13), []).append(h)
    elegidos, vuelta = [], 0
    while len(elegidos) < cuantos and any(len(g) > vuelta for g in grupos.values()):
        elegidos += [g[vuelta] for g in grupos.values() if len(g) > vuelta]
        vuelta += 1
    return sorted(elegidos[:cuantos])


class Herramientas:
    """Una por mensaje del proveedor. Además de guardar, anota lo que pasó para la respuesta y para la evaluación."""

    def __init__(self, contexto, almacen: Almacen):
        self.c, self.almacen = contexto, almacen
        self.guardado: tuple[datetime, bool] | None = None  # inicio y si quedó propuesta
        self.cancelada = False
        self.motivo: str | None = None  # si escaló
        self.resumen: str | None = None  # si pasó a la administración
        self.fuera_de_tema = False
        self.duracion: int | None = None  # la que informó el proveedor en este mensaje
        self.cortar = False  # por teléfono: se dice la respuesta y la llamada termina
        self.usadas: list[dict] = []

    # ---------------------------------------------------------------- las que ve el modelo

    def ver_horarios_libres(self, desde: str | None = None, hasta: str | None = None, desde_hora: str | None = None,
                            hasta_hora: str | None = None) -> str:
        """Todos los horarios libres para la visita, agrupados por día en franjas de inicio. Filtros opcionales: un rango
        de fechas, `desde` y `hasta` incluidos (AAAA-MM-DD; un solo día: `desde` igual a `hasta`; sin `desde`, desde
        mañana; sin `hasta`, hasta la fecha límite), y un rango de horas, `desde_hora` y `hasta_hora` (HH:MM)."""
        agenda = self._agenda()
        try:
            primero = date.fromisoformat(desde.strip()) if desde else agenda.ahora.astimezone(ZONA).date() + timedelta(days=1)
            ultimo = date.fromisoformat(hasta.strip()) if hasta else max(primero, agenda.limite)
        except ValueError:
            return "Formato inválido: usá AAAA-MM-DD."
        if primero > ultimo:
            return "`desde` tiene que ser anterior o igual a `hasta`."
        if hasta and (ultimo - primero).days >= MAX_DIAS_RANGO:
            return f"Pedí como mucho {MAX_DIAS_RANGO} días por vez."
        dias = [primero + timedelta(days=n) for n in range((ultimo - primero).days + 1)]
        # Un día posterior a la fecha límite, solo si lo propuso la administración (como en `_problema`)
        habilitados = {d for d in dias if d > agenda.limite and self.c.lo_propuso_la_administracion(d)}
        horarios = [h for h in libres_filtrados(replace(agenda, limite=max([agenda.limite, *habilitados])), primero, ultimo,
                                                desde_hora, hasta_hora)
                    if h.date() <= agenda.limite or h.date() in habilitados]
        # Los días que no sirven enteros (por ejemplo, posteriores a la fecha límite), con el motivo
        sin_horarios: dict[str, list[date]] = {}
        for d in sorted(set(dias) - {h.date() for h in horarios}):
            problema = self._problema(datetime.combine(d, time(), ZONA))
            if problema in MOTIVOS_DEL_DIA:
                sin_horarios.setdefault(problema, []).append(d)
        partes = [franjas(horarios)] if horarios else []
        partes += [f"Sin horarios libres ({', '.join(map(_dia_largo, ds))}): {problema}" for problema, ds in sin_horarios.items()]
        return "\n".join(partes) or "No hay horarios libres con esos filtros."

    def verificar_horario(self, inicio: str) -> str:
        """Si un inicio (AAAA-MM-DD HH:MM) sirve para la visita y, si no, por qué. No guarda nada."""
        fecha, error = self._leer(inicio)
        return error or self._problema(fecha) or f"Sirve: {fecha_texto(fecha)}."

    def confirmar_visita(self, inicio: str) -> str:
        """Guarda la fecha y hora (AAAA-MM-DD HH:MM) que eligió o propuso el proveedor. Antes la valida: si no sirve, no
        guarda nada y dice por qué."""
        if self.motivo:
            return "La tarea ya pasó a la administración: no se puede guardar una fecha."
        fecha, error = self._leer(inicio)
        visita = None if self.cancelada else self.c.visita_confirmada
        if fecha and visita and fecha == visita.astimezone(ZONA) and not self.guardado:
            return f"Ya estaba confirmada para el {fecha_texto(fecha)}: no hace falta guardarla de nuevo."
        problema = error or self._problema(fecha)
        if problema:
            return f"No se guardó. {problema}"
        propuesta = self.c.aprobar_fechas
        self.almacen.guardar_fecha(fecha, propuesta)
        self.guardado = (fecha, propuesta)
        return (f"Guardada como propuesta: la administración la confirma ({fecha_texto(fecha)})." if propuesta
                else f"Visita confirmada para el {fecha_texto(fecha)}.")

    def registrar_cancelacion(self) -> str:
        """El proveedor no puede venir a la visita que ya estaba confirmada."""
        if self.c.visita_confirmada is None:
            return "No hay una visita confirmada para cancelar."
        if self.motivo:
            return "La tarea ya pasó a la administración."
        if self.c.cancelaciones_previas or self.cancelada:
            self._escalar(MOTIVO_SEGUNDA_CANCELACION)
            return "Es la segunda cancelación: pasa a la administración."
        self.almacen.cancelar()
        self.cancelada = True
        return "Cancelada. Hay que acordar otra fecha."

    def pasar_a_administracion(self, resumen: str) -> str:
        """Algo que no se puede resolver con los datos del trabajo (precio, facturación, un permiso…): la administración
        lo responde en esta misma conversación. `resumen`: qué necesita, en una frase."""
        self.resumen = resumen.strip()[:300] or "Consulta del proveedor"
        return "Queda para la administración, que responde por acá."

    def escalar(self, motivo: Literal["proveedor_rechaza", "agresivo"]) -> str:
        """El proveedor rechaza el trabajo o no quiere que lo contacten más (`proveedor_rechaza`), o es agresivo
        (`agresivo`)."""
        self._escalar(motivo)
        return "Pasa a la administración."

    def registrar_duracion(self, minutos: int) -> str:
        """El proveedor dice cuánto dura el trabajo, si es distinto de lo indicado. En minutos, entre 30 y 480."""
        if minutos > DURACION_MAXIMA:
            self.pasar_a_administracion(f"El proveedor dice que el trabajo dura {minutos} minutos, más de 8 horas")
            return "Son más de 8 horas: queda para la administración, que responde por acá."
        if minutos < DURACION_MINIMA:
            return f"La duración tiene que ser de al menos {DURACION_MINIMA} minutos."
        self.almacen.registrar_duracion(minutos)
        self.duracion = minutos
        registrada = f"Registrada: {minutos} minutos. Los horarios se calculan con esa duración."
        visita = self.guardado[0] if self.guardado else self._visita_confirmada()
        if visita is None:
            return registrada
        # La visita no se toca: si ya no entra, lo resuelve el agente con el proveedor
        problema = self._problema(visita.astimezone(ZONA))
        fecha = fecha_texto(visita.astimezone(ZONA))
        # Una visita de hoy, o una ya acordada después de la fecha límite, no se vuelve a juzgar por la fecha
        if problema and problema not in (MOTIVOS_HORARIO["pasado"], MOTIVOS_HORARIO["despues_del_vencimiento"]):
            return f"{registrada} Con esta duración, la visita del {fecha} ya no sirve: {problema} Hay que acordar otra."
        return f"{registrada} La visita del {fecha} sigue sirviendo."

    def marcar_fuera_de_tema(self) -> str:
        """El mensaje no tiene que ver con coordinar la visita."""
        self.fuera_de_tema = True
        if self.c.fuera_de_tema_seguidos + 1 >= FUERA_DE_TEMA_PARA_ESCALAR and not self.motivo:
            self._escalar("fuera_de_tema")
            return "Van tres mensajes seguidos fuera de tema: pasa a la administración."
        return "Anotado."

    def cortar_llamada(self) -> str:
        """Solo por teléfono: la conversación terminó (el proveedor se despide y no queda nada pendiente). Se dice tu
        respuesta y la llamada se corta."""
        self.cortar = True
        return "La llamada se corta después de tu respuesta."

    # ---------------------------------------------------------------- uso interno

    def _nombres(self) -> tuple[str, ...]:
        return NOMBRES if self.c.canal == "telefono" else tuple(n for n in NOMBRES if n not in SOLO_POR_TELEFONO)

    def como_tools(self) -> list[StructuredTool]:
        return [StructuredTool.from_function(getattr(self, nombre), name=nombre) for nombre in self._nombres()]

    def ejecutar(self, nombre: str, argumentos: dict) -> str:
        if nombre not in self._nombres():
            resultado = f"No existe la herramienta {nombre}."
        else:
            try:
                resultado = getattr(self, nombre)(**argumentos)
            except (TypeError, ValueError) as e:
                resultado = f"Argumentos inválidos: {e}"
        self.usadas.append({"herramienta": nombre, "argumentos": argumentos, "resultado": resultado})
        return resultado

    def _visita_confirmada(self) -> datetime | None:
        """La que sigue en pie: la guardada en este mensaje si quedó confirmada, o la de antes si no se canceló."""
        if self.guardado and not self.guardado[1]:
            return self.guardado[0]
        return None if self.cancelada else self.c.visita_confirmada

    def _escalar(self, motivo: str) -> None:
        if self.motivo:
            return
        if motivo in NO_TOCAN_LA_VISITA and self._visita_confirmada() is not None:
            self.resumen = self.resumen or NO_TOCAN_LA_VISITA[motivo]  # como pasar_a_administracion
            return
        self.almacen.escalar(motivo)
        self.motivo = motivo

    @staticmethod
    def _leer(inicio: str) -> tuple[datetime | None, str | None]:
        try:
            return datetime.strptime(inicio.strip(), FORMATO).replace(tzinfo=ZONA), None
        except (ValueError, AttributeError):
            return None, "Formato inválido: usá AAAA-MM-DD HH:MM."

    def _agenda(self):
        """El contexto de la agenda, con la duración que informó el proveedor en este mensaje si informó una."""
        return replace(self.c.agenda, duracion=timedelta(minutes=self.duracion)) if self.duracion else self.c.agenda

    def _problema(self, fecha: datetime) -> str | None:
        """Las reglas de `agenda.py`. Un día posterior a la fecha límite sirve solo si lo propuso la administración en
        el chat (`lo_propuso_la_administracion`); lo demás se valida igual."""
        agenda = agenda_de(self._agenda())
        if self.c.lo_propuso_la_administracion(fecha.date()):
            agenda.hasta = max(agenda.hasta, fecha.date())
        codigo = _motivo(agenda, fecha)
        return MOTIVOS_HORARIO[codigo] if codigo else None
