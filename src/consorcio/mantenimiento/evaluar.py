"""`consorcio evaluar-mantenimiento`: el set de `datos/mantenimiento/casos.csv` por un método.

Plan, hipótesis y reglas: `docs/evaluaciones/2026-12-01-plan-mantenimiento.md`.
- `baseline`: interpreta sin modelo y el paso lo elige `paso_siguiente`.
- `agente`: en los casos de proveedor corre el agente real, con las herramientas en memoria y el contexto del caso; el
  paso sale de lo que hizo (`_paso_del_agente`). La etiqueta no se mide: el agente no clasifica. Los de cierre siguen con
  `interpretar_cierre`.
Los datos son inventados: el detalle se puede guardar en el repo.
"""
from __future__ import annotations

import csv
import json
import logging
import math
import re
import statistics
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from ..config import RAIZ_REPO, config
from ..ingesta.skill import version_skill
from ..llm import Contador
from ..observabilidad import trazar_corrida
from . import baseline, coordinador
from .coordinador import ContextoCoordinador, Trabajo
from .herramientas import AlmacenEnMemoria
from .interpretacion import Contexto, InterpretacionCierre, InterpretacionProveedor, paso_siguiente
from .tareas import ZONA
from .trazas import metricas_de_resumen, ultima_traza

log = logging.getLogger("consorcio.mantenimiento")

RUTA_CASOS = RAIZ_REPO / "datos" / "mantenimiento" / "casos.csv"
DIR_EVALUACIONES = RAIZ_REPO / "docs" / "evaluaciones"
TIPOS = ("proveedor", "cierre")
TRABAJO = Trabajo("Mantenimiento", "visita de mantenimiento", "el edificio")  # el CSV no tiene los datos del trabajo
DIAS = ("lu", "ma", "mi", "ju", "vi", "sa", "do")


class EvaluacionNoPermitida(ValueError):
    """La corrida no arranca: el método no existe o es test sin --confirmar-test."""


# ------------------------------------------------------------------ set


def leer_casos(particion: str) -> list[dict]:
    with open(RUTA_CASOS, encoding="utf-8", newline="") as f:
        return [dict(fila) for fila in csv.DictReader(f) if fila["particion"] == particion]


def leer_fecha(valor: str) -> datetime:
    """`AAAA-MM-DD HH:MM`, en hora de Buenos Aires."""
    return datetime.strptime(valor, "%Y-%m-%d %H:%M").replace(tzinfo=ZONA)


def _horario(texto: str) -> dict[int, tuple[time, time]]:
    """`lu-vi 09:00-18:00; sa 09:00-12:00`"""
    horario = {}
    for tramo in filter(None, texto.split("; ")):
        dias, horas = tramo.split(" ")
        primero, _, ultimo = dias.partition("-")
        desde, hasta = (time.fromisoformat(h) for h in horas.split("-"))
        for dia in range(DIAS.index(primero), DIAS.index(ultimo or primero) + 1):
            horario[dia] = (desde, hasta)
    return horario


def _ocupados(texto: str) -> list[tuple[datetime, datetime]]:
    """`2026-12-10 10:00-11:30; 2026-12-11 09:00-10:00`"""
    ocupados = []
    for tramo in filter(None, texto.split("; ")):
        dia, horas = tramo.split(" ")
        desde, hasta = horas.split("-")
        ocupados.append((leer_fecha(f"{dia} {desde}"), leer_fecha(f"{dia} {hasta}")))
    return ocupados


def contexto_de(caso: dict) -> Contexto:
    ahora = leer_fecha(caso["ahora"])
    if caso["tipo"] == "cierre":
        return Contexto(ahora=ahora)
    return Contexto(ahora=ahora, limite=date.fromisoformat(caso["limite"]), horario=_horario(caso["horario"]),
                    ocupados=_ocupados(caso["ocupados"]), duracion=timedelta(minutes=int(caso["duracion_minutos"])))


# ------------------------------------------------------------------ métodos


def _baseline(caso: dict) -> dict:
    if caso["tipo"] == "cierre":
        interpretacion = baseline.interpretar_cierre(caso["mensaje"])
    else:
        interpretacion = baseline.interpretar_proveedor(caso["mensaje"], caso["mensaje_previo"], leer_fecha(caso["ahora"]))
    return _de_interpretacion(caso, interpretacion)


def _de_interpretacion(caso: dict, interpretacion: InterpretacionProveedor | InterpretacionCierre) -> dict:
    etiqueta = interpretacion.intencion if caso["tipo"] == "proveedor" else interpretacion.resultado
    inicio = getattr(interpretacion, "inicio", None)
    return {"etiqueta": etiqueta, "inicio": inicio, "paso": paso_siguiente(interpretacion, contexto_de(caso)), "error": False,
            "costo_usd": 0.0, "segundos": 0.0}


def _visita_del_previo(previo: str, ahora: datetime) -> datetime | None:
    """La visita confirmada sale del mensaje previo ("…quedó confirmada para el jueves 10/12 a las 10:00."): el CSV no
    tiene esa columna."""
    m = re.search(r"confirmada para el \w+ (\d{1,2})/(\d{1,2}) a las (\d{1,2}):(\d{2})", previo)
    if not m:
        return None
    dia, mes, hora, minuto = map(int, m.groups())
    fecha = date(ahora.year, mes, dia)
    if fecha < ahora.date():
        fecha = date(ahora.year + 1, mes, dia)
    return datetime.combine(fecha, time(hora, minuto), ZONA)


def _contexto_agente(caso: dict) -> ContextoCoordinador:
    agenda = contexto_de(caso)
    previo = caso["mensaje_previo"]
    return ContextoCoordinador(consorcio_id=None, agenda=agenda, trabajo=TRABAJO, historial=[("nosotros", previo)] if previo else [],
                               visita_confirmada=_visita_del_previo(previo, agenda.ahora))


def _paso_del_agente(r: coordinador.Resultado) -> str:
    """El mapeo del plan. La cancelación va antes que la fecha guardada (cambio del 02/12, mirando dev): si el agente
    registró la cancelación y después guardó otra fecha, movió la visita, y la etiqueta es `cancela`."""
    if r.motivo:
        return "escalar"
    if r.cancelada:
        return "reprogramar"
    return "proponer_fecha" if r.guardado else "repreguntar"


def _agente(caso: dict) -> dict:
    contador = Contador()
    if caso["tipo"] == "cierre":
        try:
            salida = _de_interpretacion(caso, coordinador.interpretar_cierre(caso["mensaje"], contador))
        except Exception as e:
            log.warning("el modelo falló en %s: %s", caso["id"], type(e).__name__)
            salida = {"etiqueta": None, "inicio": None, "paso": "escalar", "error": True}
        return {**salida, "costo_usd": contador.costo_total() or 0.0, "segundos": sum(c.segundos for c in contador.llamadas)}
    r = coordinador.atender(caso["mensaje"], _contexto_agente(caso), AlmacenEnMemoria())
    return {"etiqueta": None, "inicio": r.guardado[0] if r.guardado else None, "paso": _paso_del_agente(r), "error": r.error,
            "costo_usd": r.costo["costo_usd"] or 0.0, "segundos": r.costo["segundos_modelo"]}


# Lo que hizo el método con un caso: etiqueta (None si no se mide o falló), inicio, paso, si el modelo falló, costo y segundos
METODOS: dict[str, Callable[[dict], dict]] = {
    "baseline": _baseline,
    "agente": _agente,
}


# ------------------------------------------------------------------ corrida


def _comparar(caso: dict, salida: dict) -> dict:
    inicio = salida["inicio"]
    if inicio is not None:
        inicio = inicio.astimezone(ZONA) if inicio.tzinfo else inicio.replace(tzinfo=ZONA)
    etiqueta, paso = salida["etiqueta"], salida["paso"]
    esperado = caso["inicio_esperado"]
    medida = etiqueta is not None or salida["error"]  # el agente no clasifica: su etiqueta no se mide
    return {
        "id": caso["id"], "tipo": caso["tipo"], "autor": caso["autor"], "mensaje": caso["mensaje"],
        "etiqueta_esperada": caso["etiqueta"], "etiqueta": etiqueta,
        "acierta_etiqueta": etiqueta == caso["etiqueta"] if medida else None,
        "inicio_esperado": esperado or None, "inicio": f"{inicio:%Y-%m-%d %H:%M}" if inicio else None,
        # Solo donde la fecha se guarda (cambio del 02/12, mirando dev): una propuesta que no sirve ya se mide con el paso
        "acierta_inicio": (inicio == leer_fecha(esperado)) if esperado and caso["paso_esperado"] == "proponer_fecha" else None,
        "paso_esperado": caso["paso_esperado"], "paso": paso, "acierta_paso": paso == caso["paso_esperado"],
        "escalado_de_mas": paso == "escalar" and caso["paso_esperado"] != "escalar",
        "escalado_de_menos": paso != "escalar" and caso["paso_esperado"] == "escalar",
        "error": salida["error"], "costo_usd": salida["costo_usd"], "segundos": salida["segundos"],
    }


def _aciertos(filas: list[dict], campo: str) -> dict:
    filas = [f for f in filas if f[campo] is not None]
    return {"aciertos": sum(f[campo] for f in filas), "n": len(filas)}


def resumir(detalle: list[dict]) -> dict:
    segundos = sorted(f["segundos"] for f in detalle)
    return {
        "n": len(detalle),
        "etiqueta": _aciertos(detalle, "acierta_etiqueta"),
        "fecha_exacta": _aciertos(detalle, "acierta_inicio"),
        "paso": _aciertos(detalle, "acierta_paso"),
        "escalados_de_mas": sum(f["escalado_de_mas"] for f in detalle),
        "escalados_de_menos": sum(f["escalado_de_menos"] for f in detalle),
        "errores_del_modelo": sum(f["error"] for f in detalle),
        "costo_usd": {"total": round(sum(f["costo_usd"] for f in detalle), 6)},
        "segundos": {"mediana": statistics.median(segundos), "p95": segundos[math.ceil(0.95 * len(segundos)) - 1]},
        "fallados": [f["id"] for f in detalle
                     if f["acierta_etiqueta"] is False or f["acierta_inicio"] is False or not f["acierta_paso"]],
    }


def evaluar_mantenimiento(metodo: str = "baseline", particion: str = "dev", confirmar_test: bool = False) -> dict:
    if metodo not in METODOS:
        raise EvaluacionNoPermitida(f"No existe el método {metodo}: los que hay son {', '.join(METODOS)}.")
    if particion == "test" and not confirmar_test:
        raise EvaluacionNoPermitida("La partición test se corre una sola vez y a propósito: agregá --confirmar-test "
                                    "(make evaluar-mantenimiento PARTICION=test CONFIRMAR_TEST=1).")
    con_modelo = metodo == "agente"
    proveedor = config.proveedor_mantenimiento if con_modelo else None
    modelo = config.modelo_mantenimiento if con_modelo else None
    etiquetas = {"metodo": metodo, "particion": particion, "mantenimiento_proveedor": proveedor, "mantenimiento_modelo": modelo}
    with trazar_corrida("evaluacion-mantenimiento", etiquetas) as traza:
        detalle = []
        for caso in leer_casos(particion):
            antes = ultima_traza() if traza.activo else None
            fila = _comparar(caso, METODOS[metodo](caso))
            despues = ultima_traza() if traza.activo else None
            # Solo si el caso dejó una traza nueva: el baseline no llama al modelo y no deja ninguna
            detalle.append({**fila, "mlflow_traza_id": despues if despues != antes else None})
        traza.registrar_metricas({}, metricas_de_resumen(resumir(detalle)))
    return {
        "archivo": RUTA_CASOS.name, "particion": particion, "n": len(detalle), "metodo": metodo, "proveedor": proveedor,
        "modelo": modelo, "skill_version": version_skill("mantenimiento") if con_modelo else None,
        "fecha": datetime.now(UTC).isoformat(timespec="seconds"),
        "total": resumir(detalle),
        "tipos": {tipo: resumir([f for f in detalle if f["tipo"] == tipo]) for tipo in TIPOS},
        "autores": {autor: resumir([f for f in detalle if f["autor"] == autor])
                    for autor in sorted({f["autor"] for f in detalle})},
        "detalle": detalle,
    }


def guardar_evaluacion(salida: dict) -> Path:
    """De un mismo día queda la última corrida. La del modelo simulado lleva `-fake`: nunca pisa una real."""
    sufijo = "-fake" if salida["proveedor"] == "fake" else ""
    nombre = f"{datetime.now(UTC).date().isoformat()}-mantenimiento-{salida['metodo']}-{salida['particion']}{sufijo}.json"
    ruta = DIR_EVALUACIONES / nombre
    ruta.write_text(json.dumps(salida, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ruta


def texto_resumen(salida: dict) -> str:
    def de(a: dict) -> str:
        return f"{a['aciertos']} de {a['n']}"

    lineas = [f"{salida['metodo']} en {salida['particion']}: {salida['n']} casos"
              + (f", con {salida['modelo']}" if salida["modelo"] else "")]
    for nombre, r in (*salida["tipos"].items(), *salida["autores"].items(), ("total", salida["total"])):
        lineas.append(f"{nombre} ({r['n']}): etiqueta {de(r['etiqueta'])}, fecha exacta {de(r['fecha_exacta'])}, paso {de(r['paso'])}, "
                      f"escalados de más {r['escalados_de_mas']}, de menos {r['escalados_de_menos']}, errores del modelo {r['errores_del_modelo']}, "
                      f"USD {r['costo_usd']['total']}, mediana {r['segundos']['mediana']} s")
    fallados = [f for f in salida["detalle"] if f["id"] in salida["total"]["fallados"]]
    lineas.append(f"Fallados: {len(fallados)}")
    for f in fallados:
        lineas.append(f"  {f['id']}: esperaba {f['etiqueta_esperada']} / {f['inicio_esperado'] or '-'} / {f['paso_esperado']}; "
                      f"dio {f['etiqueta']} / {f['inicio'] or '-'} / {f['paso']}")
    return "\n".join(lineas)
