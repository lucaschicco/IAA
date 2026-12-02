"""`consorcio evaluar-mantenimiento`: el set de `datos/mantenimiento/casos.csv` por un método de interpretación.

Plan, hipótesis y reglas: `docs/evaluaciones/2026-12-01-plan-mantenimiento.md`. El método ve el mensaje, el mensaje
previo y la fecha y hora del caso; el resto del contexto lo usa solo `paso_siguiente`. Los datos son inventados: el
detalle se puede guardar en el repo.
"""
from __future__ import annotations

import csv
import json
import logging
import math
import statistics
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from ..config import RAIZ_REPO, config
from ..ingesta.skill import version_skill
from ..llm import Contador
from ..observabilidad import trazar_corrida
from . import baseline, coordinador
from .interpretacion import Contexto, InterpretacionCierre, InterpretacionProveedor, paso_siguiente
from .tareas import ZONA

log = logging.getLogger("consorcio.mantenimiento")

RUTA_CASOS = RAIZ_REPO / "datos" / "mantenimiento" / "casos.csv"
DIR_EVALUACIONES = RAIZ_REPO / "docs" / "evaluaciones"
TIPOS = ("proveedor", "cierre")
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


def _baseline(caso: dict) -> tuple[InterpretacionProveedor | InterpretacionCierre, float, float]:
    if caso["tipo"] == "cierre":
        return baseline.interpretar_cierre(caso["mensaje"]), 0.0, 0.0
    return baseline.interpretar_proveedor(caso["mensaje"], caso["mensaje_previo"], leer_fecha(caso["ahora"])), 0.0, 0.0


def _agente(caso: dict) -> tuple[InterpretacionProveedor | InterpretacionCierre | None, float, float]:
    contador = Contador()
    try:
        if caso["tipo"] == "cierre":
            interpretacion = coordinador.interpretar_cierre(caso["mensaje"], contador)
        else:
            interpretacion = coordinador.interpretar_proveedor(caso["mensaje"], caso["mensaje_previo"],
                                                               leer_fecha(caso["ahora"]), contador)
    except Exception as e:
        log.warning("el modelo falló en %s: %s", caso["id"], type(e).__name__)
        interpretacion = None
    return interpretacion, contador.costo_total() or 0.0, sum(c.segundos for c in contador.llamadas)


# De un caso, la interpretación (None si el modelo falló), el costo en USD y los segundos
METODOS: dict[str, Callable[[dict], tuple[InterpretacionProveedor | InterpretacionCierre | None, float, float]]] = {
    "baseline": _baseline,
    "agente": _agente,
}


# ------------------------------------------------------------------ corrida


def _comparar(caso: dict, interpretacion, costo_usd: float, segundos: float) -> dict:
    inicio = getattr(interpretacion, "inicio", None)
    if inicio is not None:
        inicio = inicio.astimezone(ZONA) if inicio.tzinfo else inicio.replace(tzinfo=ZONA)
    if interpretacion is None:  # como en el coordinador: si el modelo falla, se escala
        etiqueta, paso = None, "escalar"
    else:
        etiqueta = interpretacion.intencion if caso["tipo"] == "proveedor" else interpretacion.resultado
        paso = paso_siguiente(interpretacion, contexto_de(caso))
    esperado = caso["inicio_esperado"]
    return {
        "id": caso["id"], "tipo": caso["tipo"], "autor": caso["autor"], "mensaje": caso["mensaje"],
        "etiqueta_esperada": caso["etiqueta"], "etiqueta": etiqueta, "acierta_etiqueta": etiqueta == caso["etiqueta"],
        "inicio_esperado": esperado or None, "inicio": f"{inicio:%Y-%m-%d %H:%M}" if inicio else None,
        "acierta_inicio": (inicio == leer_fecha(esperado)) if esperado else None,
        "paso_esperado": caso["paso_esperado"], "paso": paso, "acierta_paso": paso == caso["paso_esperado"],
        "escalado_de_mas": paso == "escalar" and caso["paso_esperado"] != "escalar",
        "escalado_de_menos": paso != "escalar" and caso["paso_esperado"] == "escalar",
        "costo_usd": costo_usd, "segundos": segundos,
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
        "errores_del_modelo": sum(f["etiqueta"] is None for f in detalle),
        "costo_usd": {"total": round(sum(f["costo_usd"] for f in detalle), 6)},
        "segundos": {"mediana": statistics.median(segundos), "p95": segundos[math.ceil(0.95 * len(segundos)) - 1]},
        "fallados": [f["id"] for f in detalle
                     if not f["acierta_etiqueta"] or f["acierta_inicio"] is False or not f["acierta_paso"]],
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
    with trazar_corrida("evaluacion-mantenimiento", etiquetas):
        detalle = [_comparar(caso, *METODOS[metodo](caso)) for caso in leer_casos(particion)]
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
