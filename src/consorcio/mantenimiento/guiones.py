"""`consorcio evaluar-mantenimiento --conversaciones`: los guiones de `datos/mantenimiento/conversaciones.json`,
conversaciones completas con el agente real. Es un set de regresión, no de test: se corre después de cambiar el agente
para ver que no se rompió lo que ya andaba.

Cada mensaje pasa por el mismo camino que en la web: el del proveedor por `conversacion.procesar_mensaje` (con su canal)
y el de la administración por `conversacion.responder`. Sin Twilio: por teléfono, la llamada termina con la misma regla
que en la llamada real (`llamadas.fin_del_turno`). Corre solo sobre la base de tests, en el consorcio Palmeras de la demo:
antes de cada guion borra sus tareas y arma la del guion con el contexto fijo (fecha, horario, fecha límite, visitas
ocupadas, duración e interruptor). La tarea es la del ascensor; las visitas ocupadas, de los otros planes de Palmeras.

Controles en cada respuesta del agente, además de lo esperado al final:
- `sin_error`: el agente no falló ni se pasó del límite de herramientas;
- `promete_administracion`: si dice que la administración le responde, quedó la pregunta o el escalado;
- `dos_dias` (teléfono): no nombra más de dos días, sin contar la fecha límite cuando la nombra como límite;
- `insiste_tras_negativa`: desde el paso del proveedor marcado `negativa`, no vuelve a ofrecer días dentro del plazo;
- `confirma_sin_guardar`: no afirma que algo quedó confirmado si la tarea no tiene una visita confirmada;
- `llamada_cortada`: por teléfono, la llamada no se cortó antes de que el proveedor terminara de hablar.
"""
from __future__ import annotations

import json
import re
import time as reloj
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from ..agente.semilla import PALMERAS, sembrar_demo
from ..almacen.postgres import PlanMantenimiento, Tarea, crear_tablas, engine
from ..config import RAIZ_REPO, config
from ..identidad import resolver_identidad
from ..ingesta.skill import version_skill
from ..texto import normalizar
from . import agenda, conversacion, coordinador, demo, llamadas
from .agenda import DIAS
from .evaluar import DIR_EVALUACIONES, EvaluacionNoPermitida, _horario, _ocupados, leer_fecha
from .herramientas import MESES, fecha_texto
from .tareas import ZONA

RUTA_GUIONES = RAIZ_REPO / "datos" / "mantenimiento" / "conversaciones.json"
BASES = {"consorcio_test"}  # como los tests: la corrida borra las tareas de Palmeras
ADMINISTRACION = "demo-admin-palmeras"
PLAN = ("Ascensor", "Revisión mensual")  # el de la tarea del guion
ENTRE_MENSAJES = timedelta(minutes=1)
DIAS_POR_TELEFONO = 2
SEMANA = [normalizar(d) for d in DIAS]
DIA_DE_LA_SEMANA = re.compile(r"\b(lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)\b(?:\s+(\d{1,2})\b)?")
DIA_Y_MES = re.compile(rf"\b(\d{{1,2}}) de ({'|'.join(MESES)})\b")
DIA_BARRA_MES = re.compile(r"\b(\d{1,2})/(\d{1,2})\b")
EL_DIA = re.compile(r"\bel (\d{1,2})\b(?! de )(?!/)")
# "la fecha límite es el jueves 10", "límite para la visita es el 10/12": la fecha que se nombra como límite
_UN_DIA = r"(?:(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo)(?:\s+\d{1,2})?|\d{1,2})(?:\s+de\s+[a-z]+|/\d{1,2})?"
FECHA_LIMITE = re.compile(rf"l[ií]mite(?:\s+(?:es|era|ser[ií]a|para|la|visita|del?|trabajo)){{0,4}}\s+(?:el\s+)?{_UN_DIA}")


# ------------------------------------------------------------------ días que nombra una respuesta


def _proxima(hoy: date, dia: int, mes: int | None = None) -> date | None:
    """La próxima vez que cae ese día (de ese mes, o del mes que corresponda), desde hoy."""
    try:
        if mes:
            fecha = date(hoy.year, mes, dia)
            return fecha if fecha >= hoy else date(hoy.year + 1, mes, dia)
        fecha = date(hoy.year, hoy.month, dia)
        return fecha if fecha >= hoy else (hoy.replace(day=1) + timedelta(days=32)).replace(day=dia)
    except ValueError:
        return None


def dias_nombrados(texto: str, hoy: date) -> set[date]:
    """Los días que nombra un texto: "el jueves" (el próximo), "jueves 10", "el 10", "10 de diciembre", "10/12". Una fecha
    con su día de la semana cuenta una vez. Las horas no cuentan."""
    t = texto.lower()
    dias = set()
    for nombre, numero in DIA_DE_LA_SEMANA.findall(t):
        dias.add(_proxima(hoy, int(numero)) if numero
                 else hoy + timedelta(days=(SEMANA.index(normalizar(nombre)) - hoy.weekday() - 1) % 7 + 1))
    dias |= {_proxima(hoy, int(d), MESES.index(m) + 1) for d, m in DIA_Y_MES.findall(t)}
    dias |= {_proxima(hoy, int(d), int(m)) for d, m in DIA_BARRA_MES.findall(t) if 1 <= int(m) <= 12}
    dias |= {_proxima(hoy, int(d)) for d in EL_DIA.findall(t)}
    return dias - {None}


def sin_fecha_limite(texto: str) -> str:
    """El texto sin la fecha que nombra como límite: no es un día que ofrece."""
    return FECHA_LIMITE.sub("límite", texto.lower())


# ------------------------------------------------------------------ preparación


def leer_guiones() -> list[dict]:
    return json.loads(RUTA_GUIONES.read_text(encoding="utf-8"))["guiones"]


def _exigir_base_de_tests() -> None:
    if make_url(config.postgres_url).database not in BASES:
        raise EvaluacionNoPermitida("Los guiones corren solo sobre la base de tests (consorcio_test): borran las tareas de "
                                    "Palmeras. Pasá POSTGRES_URL=...consorcio_test (make evaluar-mantenimiento "
                                    "CONVERSACIONES=1 ya lo hace).")


def _preparar(guion: dict, identidad) -> int:
    """Borra las tareas de Palmeras y arma la del guion, esperando al proveedor, con el pedido (y, por teléfono, el horario
    que ofrece la llamada) como primeros mensajes. Devuelve la tarea."""
    c = guion["contexto"]
    ahora = leer_fecha(c["ahora"])
    horario = _horario(c["horario"])
    agenda.guardar_horario(identidad, [(f"{horario[d][0]:%H:%M}", f"{horario[d][1]:%H:%M}") if d in horario else ("", "")
                                       for d in range(7)])
    conversacion.cambiar_aprobar_fechas(identidad, c["aprobar_fechas"])
    with Session(engine()) as s, s.begin():
        demo.borrar_tareas(s, [PALMERAS])
        planes = s.scalars(select(PlanMantenimiento).where(PlanMantenimiento.consorcio_id == PALMERAS)
                           .order_by(PlanMantenimiento.id)).all()
        plan = next(p for p in planes if (p.equipo, p.tipo) == PLAN)
        # La fecha límite es el vencimiento (sin tolerancia); sin avisos a los vecinos, que no hacen a la conversación
        s.execute(update(PlanMantenimiento).where(PlanMantenimiento.id == plan.id).values(
            duracion_minutos=c["duracion_minutos"], dias_tolerancia=0, frecuencia_meses=1, activo=True,
            avisar_vecinos=False, avisar_consejo=False))
        otros = [p for p in planes if p.id != plan.id]
        for otro, (desde, hasta) in zip(otros, _ocupados(c["ocupados"]), strict=False):
            s.add(Tarea(consorcio_id=PALMERAS, plan_id=otro.id, proveedor_id=otro.proveedor_id, vencimiento=desde.date(),
                        estado="confirmada", fecha_confirmada=desde,
                        duracion_minutos=int((hasta - desde).total_seconds() // 60)))
        tarea = Tarea(consorcio_id=PALMERAS, plan_id=plan.id, proveedor_id=plan.proveedor_id,
                      vencimiento=date.fromisoformat(c["limite"]), estado="esperando_proveedor")
        s.add(tarea)
        s.flush()
        pedido = coordinador.pedido_plantilla(conversacion.contexto_de_tarea(s, tarea, ahora))
        conversacion._evento(s, tarea, "pedido", "sistema", pedido, ahora, final=pedido)
        if guion["canal"] == "telefono":
            ofrecido = llamadas.horario_a_ofrecer(agenda.horarios_libres(s, PALMERAS, tarea.id, ahora), ahora)
            conversacion._evento(s, tarea, "llamada", "sistema", llamadas.OFRECIDO.format(fecha=fecha_texto(ofrecido)), ahora,
                                 final={"resultado": "ofrecida"})
        return tarea.id


# ------------------------------------------------------------------ corrida


def _turno_del_proveedor(tarea_id: int, texto: str, ahora: datetime, canal: str) -> tuple[coordinador.Resultado | None, bool]:
    """Como `portal.escribir` y `llamadas._procesar`: si algo falla, el mensaje queda como pregunta sin procesar. Devuelve
    lo que hizo el agente (None si la tarea estaba escalada y se contestó con el texto fijo, o si falló) y si falló."""
    try:
        with Session(engine()) as s, s.begin():
            tarea = s.scalars(select(Tarea).where(Tarea.id == tarea_id).with_for_update()).one()
            return conversacion.procesar_mensaje(s, tarea, texto, ahora, canal=canal), False
    except Exception:
        conversacion.guardar_sin_procesar(tarea_id, texto, ahora, canal)
        return None, True


def _controles(r: coordinador.Resultado | None, fallo: bool, confirmada: bool, canal: str, hoy: date, limite: date,
               tras_negativa: bool) -> list[str]:
    """Los controles que no pasó esta respuesta."""
    if fallo or (r and r.error):
        return ["sin_error"]
    if r is None:  # la tarea estaba escalada: el texto fijo
        return []
    fallas = []
    if coordinador._afirma(coordinador.PROMETE_ADMINISTRACION, r.respuesta) and not (r.resumen or r.motivo):
        fallas.append("promete_administracion")
    dias = dias_nombrados(sin_fecha_limite(r.respuesta), hoy)
    if canal == "telefono" and len(dias) > DIAS_POR_TELEFONO:
        fallas.append("dos_dias")
    if tras_negativa and any(hoy < d <= limite for d in dias):
        fallas.append("insiste_tras_negativa")
    if coordinador._afirma_confirmado(r.respuesta) and not confirmada:
        fallas.append("confirma_sin_guardar")
    return fallas


def _final(tarea_id: int, cortada: bool | None) -> dict:
    with Session(engine()) as s:
        t = s.get(Tarea, tarea_id)
        fecha = t.fecha_propuesta if t.estado == "fecha_propuesta" else t.fecha_confirmada
        return {"estado": t.estado, "fecha": f"{fecha.astimezone(ZONA):%Y-%m-%d %H:%M}" if fecha else None,
                "escalada": t.motivo_escalado, "pregunta": conversacion.pregunta_pendiente(s, tarea_id), "cortada": cortada}


def correr_guion(guion: dict, identidad) -> dict:
    t0 = reloj.perf_counter()
    canal = guion["canal"]
    tarea_id = _preparar(guion, identidad)
    ahora = leer_fecha(guion["contexto"]["ahora"])
    limite = date.fromisoformat(guion["contexto"]["limite"])
    turnos, cortada, tras_negativa = [], False if canal == "telefono" else None, False
    for n, paso in enumerate(guion["pasos"], start=1):
        momento = ahora + n * ENTRE_MENSAJES
        if paso["quien"] == "administracion":
            conversacion.responder(identidad, tarea_id, paso["texto"], momento)
            turnos.append({"paso": n, "quien": "administracion", "texto": paso["texto"]})
            continue
        if cortada:  # el proveedor tenía algo más para decir
            turnos.append({"paso": n, "quien": "proveedor", "texto": paso["texto"], "fallas": ["llamada_cortada"]})
            break
        tras_negativa = tras_negativa or paso.get("negativa", False)
        r, fallo = _turno_del_proveedor(tarea_id, paso["texto"], momento, canal)
        with Session(engine()) as s:
            confirmada = s.get(Tarea, tarea_id).estado == "confirmada"
        if canal == "telefono":
            cortada = llamadas.fin_del_turno(r) is not None
        turnos.append({"paso": n, "quien": "proveedor", "texto": paso["texto"], "respuesta": r and r.respuesta,
                       "herramientas": [u["herramienta"] for u in r.usadas] if r else [],
                       "fallas": _controles(r, fallo, confirmada, canal, momento.date(), limite, tras_negativa),
                       "costo_usd": (r and r.costo["costo_usd"]) or 0.0, "segundos_modelo": r.costo["segundos_modelo"] if r else 0.0})
    final = _final(tarea_id, cortada)
    distintos = {k: {"esperado": v, "obtenido": final[k]} for k, v in guion["esperado"].items() if final[k] != v}
    fallas = sorted({f for t in turnos for f in t.get("fallas", [])} | {f"final.{k}" for k in distintos})
    return {"id": guion["id"], "descripcion": guion["descripcion"], "canal": canal, "pasa": not fallas, "fallas": fallas,
            "final": final, "distinto_de_lo_esperado": distintos, "turnos": turnos,
            "costo_usd": round(sum(t.get("costo_usd", 0.0) for t in turnos), 6),
            "segundos_modelo": round(sum(t.get("segundos_modelo", 0.0) for t in turnos), 2),
            "segundos": round(reloj.perf_counter() - t0, 2)}


def evaluar_conversaciones(guiones: list[dict] | None = None, repeticiones: int = 1) -> dict:
    """Cada guion `repeticiones` veces: el modelo puede responder distinto, y la tasa por guion dice cuánto pasa."""
    if repeticiones < 1:
        raise EvaluacionNoPermitida("--repeticiones tiene que ser 1 o más.")
    _exigir_base_de_tests()
    crear_tablas()
    sembrar_demo()  # Palmeras y su administración; no cambia lo que ya está
    identidad = resolver_identidad(ADMINISTRACION, PALMERAS)
    guiones = leer_guiones() if guiones is None else guiones
    detalle = [{**correr_guion(g, identidad), "repeticion": n} for g in guiones for n in range(1, repeticiones + 1)]
    por_guion = []
    for g in guiones:
        corridas = [d for d in detalle if d["id"] == g["id"]]
        fallas = [f for d in corridas for f in d["fallas"]]
        por_guion.append({"id": g["id"], "canal": g["canal"], "descripcion": g["descripcion"], "n": len(corridas),
                          "pasan": sum(d["pasa"] for d in corridas), "fallas": {f: fallas.count(f) for f in sorted(set(fallas))},
                          "costo_usd": round(sum(d["costo_usd"] for d in corridas), 6),
                          "segundos": round(sum(d["segundos"] for d in corridas), 1)})
    return {
        "archivo": RUTA_GUIONES.name, "proveedor": config.proveedor_mantenimiento, "modelo": config.modelo_mantenimiento,
        "skill_version": version_skill("mantenimiento"), "fecha": datetime.now(UTC).isoformat(timespec="seconds"),
        "repeticiones": repeticiones,
        "total": {"guiones": len(guiones), "corridas": len(detalle), "pasan": sum(d["pasa"] for d in detalle),
                  "costo_usd": round(sum(d["costo_usd"] for d in detalle), 6),
                  "segundos": round(sum(d["segundos"] for d in detalle), 1)},
        "por_guion": por_guion,
        "detalle": detalle,
    }


def texto_resumen(salida: dict) -> str:
    """Por guion, cuántas corridas pasa ("3 de 3") y, si falla, en qué control y cuántas veces."""
    t = salida["total"]
    lineas = [f"Guiones de conversación: {t['pasan']} de {t['corridas']} corridas pasan ({t['guiones']} guiones, "
              f"{salida['repeticiones']} por guion), con {salida['modelo']} (skill {salida['skill_version']}). "
              f"USD {t['costo_usd']}, {t['segundos']} s.", ""]
    for g in salida["por_guion"]:
        fallas = "; falla en: " + ", ".join(f"{f} ({n})" for f, n in g["fallas"].items()) if g["fallas"] else ""
        lineas.append(f"- {g['id']} ({g['canal']}): {g['pasan']} de {g['n']}{fallas}. USD {g['costo_usd']}, {g['segundos']} s. "
                      f"{g['descripcion']}")
    return "\n".join(lineas)


def guardar(salida: dict) -> Path:
    """El JSON, con la fecha, la versión del skill y las repeticiones en el nombre; el resumen se agrega al .md del día,
    que junta las corridas. La del modelo simulado lleva `-fake`: nunca se mezcla con una real."""
    fecha = datetime.now(UTC).date().isoformat()
    sufijo = "-fake" if salida["proveedor"] == "fake" else ""
    veces = f"-x{salida['repeticiones']}" if salida["repeticiones"] > 1 else ""
    ruta = DIR_EVALUACIONES / f"{fecha}-mantenimiento-conversaciones-skill-{salida['skill_version']}{veces}{sufijo}.json"
    ruta.write_text(json.dumps(salida, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    resumen = DIR_EVALUACIONES / f"{fecha}-mantenimiento-conversaciones{sufijo}.md"
    anterior = resumen.read_text(encoding="utf-8") if resumen.exists() else (
        f"# Guiones de conversación del mantenimiento\n\nSet de regresión, no de test: "
        f"`{RUTA_GUIONES.relative_to(RAIZ_REPO).as_posix()}`.\n")
    resumen.write_text(f"{anterior.rstrip()}\n\n## Corrida: skill {salida['skill_version']}, {salida['repeticiones']} por "
                       f"guion\n\nDetalle: `{ruta.name}`.\n\n{texto_resumen(salida)}\n", encoding="utf-8")
    return ruta
