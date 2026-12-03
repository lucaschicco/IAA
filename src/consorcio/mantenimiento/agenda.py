"""Agenda de visitas: el horario en que el edificio las recibe y el calendario de la semana (con la `Identidad`, para
la web), y el cálculo de los horarios libres de una tarea (con la sesión y el consorcio).

Las fechas se guardan en UTC y se calculan en hora de Buenos Aires. Los feriados nacionales salen de `holidays`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import holidays
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    Consorcio,
    HorarioVisitas,
    PlanMantenimiento,
    Proveedor,
    Tarea,
    crear_tablas,
    engine,
    exigir_consorcio,
)
from ..identidad import Identidad
from .configuracion import DatosInvalidos
from .tareas import ZONA, sumar_meses

PASO = timedelta(minutes=30)  # cada cuánto se ofrece un inicio, desde el comienzo del horario del día
DIAS_TRAS_VENCER = 14  # hasta cuántos días después de hoy se busca si la fecha límite ya pasó
SEMANAS_CALENDARIO = 12  # cuántas semanas se puede ir para atrás y para adelante en el calendario
FERIADOS = holidays.country_holidays("AR")

DIAS = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
HORAS = [f"{hora:02d}:{minuto:02d}" for hora in range(24) for minuto in (0, 30)]  # las que se eligen en la pantalla
MOTIVOS_HORARIO = {
    "pasado": "Tiene que ser a partir de mañana.",
    "despues_del_vencimiento_siguiente": "Es posterior al vencimiento siguiente: corresponde al próximo mantenimiento.",
    "despues_del_vencimiento": "Es posterior a la fecha límite para la visita.",
    "feriado": "Ese día es feriado.",
    "fuera_de_horario": "El trabajo no entra en el horario de ese día.",
    "choca_con_visita": "Se pisa con otra visita confirmada.",
}
ROTULOS_CASILLA = {"disponible": "Disponible", "visita": "Visita confirmada", "feriado": "Feriado",
                   "fuera_de_horario": "Fuera de horario", "pasado": "Pasado (incluye hoy)"}


# ------------------------------------------------------------------ horario de visitas


def horario(identidad: Identidad) -> list[tuple[str, str]]:
    """Desde y hasta de cada día, de lunes a domingo, como los muestra el formulario: vacíos si ese día no hay."""
    crear_tablas()
    with Session(engine()) as s:
        semana = _semana(s, identidad.consorcio_id)
    return [(f"{semana[dia][0]:%H:%M}", f"{semana[dia][1]:%H:%M}") if dia in semana else ("", "") for dia in range(7)]


def guardar_horario(identidad: Identidad, dias: list[tuple[str, str]]) -> None:
    """Reemplaza el horario completo. `dias` trae el texto del formulario, de lunes a domingo."""
    for nombre, (desde, hasta) in zip(DIAS, dias, strict=True):
        if not desde and not hasta:
            continue
        if not desde or not hasta:
            raise DatosInvalidos(f"{nombre}: completá desde y hasta, o dejá los dos vacíos.")
        if desde not in HORAS or hasta not in HORAS:
            raise DatosInvalidos(f"{nombre}: elegí las horas de la lista.")
        if desde >= hasta:
            raise DatosInvalidos(f"{nombre}: la hora desde tiene que ser anterior a la hora hasta.")
    cid = identidad.consorcio_id
    crear_tablas()
    with Session(engine()) as s, s.begin():
        s.scalars(select(Consorcio.id).where(Consorcio.id == cid).with_for_update()).one()  # de a un guardado por vez
        s.execute(delete(HorarioVisitas).where(HorarioVisitas.consorcio_id == cid))
        s.add_all(HorarioVisitas(consorcio_id=cid, dia_semana=dia, desde=time.fromisoformat(desde),
                                 hasta=time.fromisoformat(hasta))
                  for dia, (desde, hasta) in enumerate(dias) if desde)


# ------------------------------------------------------------------ visitas


def _visitas(s: Session, consorcio_id: str) -> list[dict]:
    """Las confirmadas del consorcio, en hora de Buenos Aires. Cuenta también la de una tarea con otra fecha propuesta,
    que sigue en pie hasta que se apruebe la nueva. Una tarea en otro estado no cuenta."""
    filas = s.execute(
        select(Tarea.id, PlanMantenimiento.equipo, PlanMantenimiento.tipo, Proveedor.nombre, Tarea.fecha_confirmada,
               func.coalesce(Tarea.duracion_minutos, PlanMantenimiento.duracion_minutos))
        .join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
        .join(Proveedor, Proveedor.id == Tarea.proveedor_id)
        .where(Tarea.consorcio_id == consorcio_id, Tarea.estado.in_(("confirmada", "fecha_propuesta")),
               Tarea.fecha_confirmada.is_not(None))
        .order_by(Tarea.fecha_confirmada)
    ).all()
    return [{"tarea_id": tarea_id, "equipo": equipo, "tipo": tipo, "proveedor": proveedor,
             "inicio": inicio.astimezone(ZONA), "fin": inicio.astimezone(ZONA) + timedelta(minutes=minutos)}
            for tarea_id, equipo, tipo, proveedor, inicio, minutos in filas]


def proximas_visitas(identidad: Identidad, ahora: datetime) -> list[dict]:
    crear_tablas()
    with Session(engine()) as s:
        return [v for v in _visitas(s, identidad.consorcio_id) if v["inicio"] >= ahora]


# ------------------------------------------------------------------ horarios libres


@dataclass
class _Agenda:
    """Todo lo que hace falta para decidir si un horario sirve."""

    hoy: date
    hasta: date  # la fecha límite
    duracion: timedelta
    semana: dict[int, tuple[time, time]]  # día de la semana -> su horario de visitas
    visitas: list[dict]
    siguiente: date | None = None  # el vencimiento siguiente del plan: después, la visita es de la próxima tarea


def _semana(s: Session, consorcio_id: str) -> dict[int, tuple[time, time]]:
    filas = s.scalars(select(HorarioVisitas).where(HorarioVisitas.consorcio_id == consorcio_id))
    return {f.dia_semana: (f.desde, f.hasta) for f in filas}


def _agenda(s: Session, consorcio_id: str, tarea_id: int, ahora: datetime) -> _Agenda:
    exigir_consorcio(consorcio_id)
    vencimiento, minutos, tolerancia, frecuencia = s.execute(
        select(Tarea.vencimiento, func.coalesce(Tarea.duracion_minutos, PlanMantenimiento.duracion_minutos),
               PlanMantenimiento.dias_tolerancia, PlanMantenimiento.frecuencia_meses)
        .join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
        .where(Tarea.id == tarea_id, Tarea.consorcio_id == consorcio_id)).one()
    hoy = ahora.astimezone(ZONA).date()
    return _Agenda(hoy=hoy, hasta=fecha_limite(vencimiento, tolerancia, hoy), duracion=timedelta(minutes=minutos), semana=_semana(s, consorcio_id),
                   visitas=[v for v in _visitas(s, consorcio_id) if v["tarea_id"] != tarea_id],
                   siguiente=sumar_meses(vencimiento, frecuencia))


def fecha_limite(vencimiento: date, tolerancia: int, hoy: date) -> date:
    """El vencimiento más la tolerancia o, si esa fecha ya pasó, `DIAS_TRAS_VENCER` días después de hoy."""
    limite = vencimiento + timedelta(days=tolerancia)
    return limite if limite >= hoy else hoy + timedelta(days=DIAS_TRAS_VENCER)


def _visita_que_choca(agenda: _Agenda, inicio: datetime) -> dict | None:
    return next((v for v in agenda.visitas if inicio < v["fin"] and v["inicio"] < inicio + agenda.duracion), None)


def _motivo(agenda: _Agenda, inicio: datetime) -> str | None:
    """Por qué no sirve ese inicio (en hora de Buenos Aires), o None si sirve."""
    dia = inicio.date()
    if dia <= agenda.hoy:
        return "pasado"
    if agenda.siguiente and dia > agenda.siguiente:  # vale también para la administración
        return "despues_del_vencimiento_siguiente"
    if dia > agenda.hasta:
        return "despues_del_vencimiento"
    if dia in FERIADOS:
        return "feriado"
    if dia.weekday() not in agenda.semana:
        return "fuera_de_horario"
    desde, hasta = agenda.semana[dia.weekday()]
    if inicio.time() < desde or inicio + agenda.duracion > datetime.combine(dia, hasta, ZONA):
        return "fuera_de_horario"
    if _visita_que_choca(agenda, inicio):
        return "choca_con_visita"
    return None


def horarios_libres(s: Session, consorcio_id: str, tarea_id: int, ahora: datetime) -> list[datetime]:
    """Los inicios posibles para la tarea, en hora de Buenos Aires: desde mañana hasta el vencimiento más la tolerancia
    o, si esa fecha ya pasó, hasta `DIAS_TRAS_VENCER` días después de hoy."""
    return libres(_agenda(s, consorcio_id, tarea_id, ahora))


def libres(agenda: _Agenda) -> list[datetime]:
    """`horarios_libres` sin base: los inicios posibles contra una agenda dada."""
    inicios = []
    dia = agenda.hoy + timedelta(days=1)
    while dia <= agenda.hasta:
        if dia.weekday() in agenda.semana:
            desde, hasta = agenda.semana[dia.weekday()]
            inicio = datetime.combine(dia, desde, ZONA)
            while inicio + agenda.duracion <= datetime.combine(dia, hasta, ZONA):
                if _motivo(agenda, inicio) is None:
                    inicios.append(inicio)
                inicio += PASO
        dia += timedelta(days=1)
    return inicios


def validar_horario(s: Session, consorcio_id: str, tarea_id: int, inicio: datetime,
                    ahora: datetime, con_limite: bool = True) -> tuple[str, str] | None:
    """None si ese inicio sirve para la tarea; si no, el código y el texto del motivo. Las reglas son las de
    `horarios_libres`, salvo la grilla: un inicio fuera de los 30 minutos también vale. Sin `con_limite`, también
    vale después de la fecha límite: es lo que carga o aprueba la administración."""
    a = _agenda(s, consorcio_id, tarea_id, ahora)
    if not con_limite:
        a.hasta = date.max
    codigo = _motivo(a, inicio.astimezone(ZONA))
    return (codigo, MOTIVOS_HORARIO[codigo]) if codigo else None


# ------------------------------------------------------------------ calendario


def _casilla(agenda: _Agenda, inicio: datetime) -> dict:
    """Una visita confirmada se muestra siempre, también si es de hoy, ya pasó o cae en feriado."""
    visita = _visita_que_choca(agenda, inicio)
    if visita:
        return {"estado": "visita", "visita": visita}
    return {"estado": _motivo(agenda, inicio) or "disponible", "feriado": FERIADOS.get(inicio.date())}


def calendario(identidad: Identidad, lunes: date, ahora: datetime) -> dict:
    """La semana de ese lunes: `dias` y una fila cada 30 minutos con su `hora` y las siete `casillas`. Las filas van
    de la hora más temprana a la más tardía del horario de visitas y de las visitas confirmadas de esa semana."""
    dias = [lunes + timedelta(days=n) for n in range(7)]
    crear_tablas()
    with Session(engine()) as s:
        agenda = _Agenda(hoy=ahora.astimezone(ZONA).date(), hasta=dias[-1], duracion=PASO,
                         semana=_semana(s, identidad.consorcio_id), visitas=_visitas(s, identidad.consorcio_id))
    medianoches = [datetime.combine(dia, time(0), ZONA) for dia in dias]
    rangos = []  # (desde, hasta) medidos desde la medianoche de su día
    for medianoche in medianoches:
        if medianoche.weekday() in agenda.semana:
            desde, hasta = (datetime.combine(medianoche, hora, ZONA) for hora in agenda.semana[medianoche.weekday()])
            rangos.append((desde - medianoche, hasta - medianoche))
        for v in agenda.visitas:  # la parte que cae en este día
            desde, hasta = max(v["inicio"], medianoche), min(v["fin"], medianoche + timedelta(days=1))
            if desde < hasta:
                rangos.append((desde - medianoche, hasta - medianoche))
    filas = []
    if rangos:
        desde = min(desde for desde, _ in rangos) // PASO * PASO
        while desde < max(hasta for _, hasta in rangos):
            filas.append({"hora": (medianoches[0] + desde).time(),
                          "casillas": [_casilla(agenda, medianoche + desde) for medianoche in medianoches]})
            desde += PASO
    return {"dias": dias, "filas": filas}
