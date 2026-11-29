"""Piezas comunes de la optimización con DSPy: firmas, modelos, datos, métricas y cuenta de costos.

Una firma por nodo, `entrada: str -> salida: <esquema de producción>`, con las instrucciones del skill de
producción. `entrada` es exactamente el `usuario` que hoy recibe `invocar_estructurado` en ese nodo.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
from pathlib import Path

from pydantic import BaseModel

RAIZ = Path(__file__).resolve().parents[3]
AQUI = Path(__file__).resolve().parent
# Lo que lleva texto de documentos reales (entradas y demos de redactar) va a datos/procesados, que está
# ignorada por git. Los programas del router (datos sintéticos) van al repo.
PRIVADO = RAIZ / "datos" / "procesados" / "benchmark" / "dspy"
# El caché (SQLite) dentro del contenedor: en el bind mount de Windows perdía escrituras (52 de cientos, 28/11)
os.environ.setdefault("DSPY_CACHEDIR", "/tmp/dspy-cache")

import dspy  # noqa: E402  (después de fijar DSPY_CACHEDIR)

from consorcio.agente.esquemas import SalidaRouter  # noqa: E402
from consorcio.agente.grafo import _entrada_router  # noqa: E402
from consorcio.consulta.buscador import verificar_respuesta  # noqa: E402
from consorcio.consulta.esquemas import RespuestaRedactada  # noqa: E402
from consorcio.ingesta.skill import cargar_skill  # noqa: E402

TOPE_USD = 6.0
# USD por millón de tokens (entrada, salida). Los locales cuestan 0 marginal.
PRECIOS = {"anthropic/claude-haiku-5-5": (0.10, 0.50), "anthropic/claude-sonnet-5-5": (2.00, 10.00)}

# Mismos nombres que CONFIGS de correr.py
MODELOS = {
    "haiku": "anthropic/claude-haiku-5-5",
    "qwen3-1.7b": "ollama_chat/hf.co/unsloth/Qwen3-1.7B-GGUF:Q4_K_M",
    "qwen3-0.6b": "ollama_chat/hf.co/unsloth/Qwen3-0.6B-GGUF:Q4_K_M",
    "lfm2-700m": "ollama_chat/hf.co/LiquidAI/LFM2-700M-GGUF:Q4_K_M",
    "lfm2-350m": "ollama_chat/hf.co/LiquidAI/LFM2-350M-GGUF:Q4_K_M",
    "gemma3-270m": "ollama_chat/gemma3:270m",
}
MAX_TOKENS = 2048
# Una sola llamada por predicción y en JSON, como producción. El adaptador por defecto de dspy 3.5 prueba XML
# primero y, si no parsea (pasa con los booleanos vacíos de SalidaRouter), repite la llamada en JSON. Con
# Anthropic va como salida estructurada nativa; con Ollama (litellm no le reconoce schema) como `format: json`.
ADAPTADOR = dspy.JSONAdapter()


def crear_lm(nombre: str) -> dspy.LM:
    modelo = "anthropic/claude-sonnet-5-5" if nombre == "sonnet" else MODELOS[nombre]
    if modelo.startswith("anthropic/"):
        # Sin temperature: los modelos 5.5 la rechazan (HTTP 400, "deprecated"); producción tampoco la manda
        return dspy.LM(modelo, max_tokens=MAX_TOKENS)
    # litellm va por /api/chat de Ollama: num_ctx y num_thread entran en `options` y `think` arriba. La vía por
    # defecto de dspy 3.5 (lm15) usa /v1, que no acepta num_ctx.
    extra = {"think": False} if nombre.startswith("qwen3") else {}
    return dspy.LM(modelo, engine="litellm", api_base=os.environ.get("OLLAMA_BASE", "http://ollama:11434"),
                   temperature=0, max_tokens=MAX_TOKENS, num_ctx=16384, num_thread=4, **extra)


# ---------- firmas ----------

NODOS = {
    "router": (SalidaRouter, lambda: cargar_skill("router", "agente")),
    "redactar": (RespuestaRedactada, lambda: cargar_skill("redactar", "consulta")),
}


def firma(nodo: str) -> type[dspy.Signature]:
    esquema, instrucciones = NODOS[nodo]
    return dspy.Signature({"entrada": (str, dspy.InputField()), "salida": (esquema, dspy.OutputField())},
                          instrucciones())


def programa(nodo: str) -> dspy.Predict:
    return dspy.Predict(firma(nodo))


# ---------- datos ----------

def _csv(ruta: Path) -> list[dict]:
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def datos_router() -> tuple[list[dspy.Example], list[dspy.Example]]:
    """Entrenamiento: los mensajes sintéticos. Validación: dev de mensajes_agente.csv, sin historial
    (la columna `conversacion` se ignora). Test no se lee."""
    def ej(mensaje: str, intencion: str) -> dspy.Example:
        return dspy.Example(entrada=_entrada_router({"entrada": mensaje}), intencion=intencion).with_inputs("entrada")

    train = [ej(f["mensaje"], f["intencion"])
             for f in _csv(RAIZ / "experimentos/benchmark/sin_chat/router/datos_sinteticos.csv")]
    val = [ej(f["mensaje"], f["intencion_esperada"])
           for f in _csv(RAIZ / "datos/evaluacion/mensajes_agente.csv") if f["particion"] == "dev"]
    return train, val


_CITA = re.compile(r"«(.*?)»", re.S)


def datos_redactar() -> list[dspy.Example]:
    esperadas = {f["pregunta"]: f for f in _csv(RAIZ / "datos/evaluacion/preguntas_benchmark.csv")
                 if f["particion"] == "dev"}
    ejemplos = []
    with open(RAIZ / "datos/procesados/benchmark/haiku-reranker-consulta-dev.jsonl", encoding="utf-8") as f:
        for linea in f:
            d = json.loads(linea)
            if d["nodo"] != "redactar":
                continue
            q = esperadas[d["item"]]
            ejemplos.append(dspy.Example(entrada=d["usuario"], pregunta=d["item"], id=q["id"],
                                         referencia=q["respuesta_esperada"],
                                         citas=" ".join(_CITA.findall(d["usuario"])),
                                         # sin la pregunta: verificar_respuesta no acepta números desde ella
                                         fuentes=d["usuario"].split("Citas verificadas:", 1)[-1]).with_inputs("entrada"))
    return ejemplos


def folds(ejemplos: list, k: int = 3) -> list[tuple[list, list]]:
    """Por orden de id, intercalados: el fold i valida con los ejemplos i, i+k, i+2k..."""
    orden = sorted(ejemplos, key=lambda e: int(e.id))
    return [([e for j, e in enumerate(orden) if j % k != i], [e for j, e in enumerate(orden) if j % k == i])
            for i in range(k)]


# ---------- métricas ----------

def metrica_router(ej, pred, trace=None) -> float:
    try:
        salida = SalidaRouter.model_validate(pred.salida.model_dump())
    except Exception:
        return 0.0
    return float(salida.intencion == ej.intencion)


sys.path.insert(0, str(RAIZ / "experimentos" / "benchmark"))
from juez import PROMPT as JUEZ_MD  # noqa: E402
from juez import Juicio  # noqa: E402

_JUEZ_SISTEMA = JUEZ_MD.read_text(encoding="utf-8").split("---", 2)[-1].strip()
JUEZ_LM: dspy.LM | None = None  # lo fija optimizar.py


class _JuicioSinRangos(BaseModel):
    """Juicio sin ge/le: la salida estructurada de Anthropic rechaza minimum/maximum. El rango se valida después."""
    pertinencia: int
    fidelidad: int
    claridad: int
    coincide_referencia: int
    justificacion: str


_juez = dspy.Predict(dspy.Signature({"entrada": (str, dspy.InputField()),
                                     "juicio": (_JuicioSinRangos, dspy.OutputField())}, _JUEZ_SISTEMA))


def juzgar(ej, respuesta: str) -> Juicio:
    # el mismo `usuario` que arma juez.py
    usuario = (f"PREGUNTA:\n{ej.pregunta}\n\nRESPUESTA DE REFERENCIA:\n{ej.referencia}\n\n"
               f"CITAS QUE USÓ EL ASISTENTE:\n{ej.citas or '(ninguna)'}\n\nRESPUESTA DEL ASISTENTE:\n{respuesta}")
    with dspy.context(lm=JUEZ_LM):
        return Juicio.model_validate(_juez(entrada=usuario).juicio.model_dump())


def metrica_redactar(ej, pred, trace=None) -> float:
    try:
        respuesta = RespuestaRedactada.model_validate(pred.salida.model_dump()).respuesta
    except Exception:
        return 0.0
    # Las páginas completas no están en la entrada de redactar: las fuentes son el bloque de citas con sus
    # encabezados (documento, título, fecha, página). En producción son las secciones enteras: esto es más estricto.
    ok, _ = verificar_respuesta(respuesta, ej.citas, ej.fuentes, ej.pregunta)
    try:
        coincide = juzgar(ej, respuesta).coincide_referencia >= 4
    except Exception:
        coincide = False
    return 0.5 * ok + 0.5 * coincide


METRICAS = {"router": metrica_router, "redactar": metrica_redactar}


# ---------- costos ----------

def uso(lms: list[dspy.LM], desde: dict[int, int] | None = None) -> dict:
    """Llamadas reales (sin las del caché), tokens y USD de los LMs desde la marca `desde` (id(lm) -> largo
    del historial). El costo sale de los precios por millón, igual para todos."""
    total = {"llamadas": 0, "tokens_entrada": 0, "tokens_salida": 0, "usd": 0.0}
    for lm in lms:
        for h in lm.history[(desde or {}).get(id(lm), 0):]:
            u = h.get("usage") or {}
            if not u:  # respuesta del caché: sin uso
                continue
            ent, sal = u.get("prompt_tokens") or 0, u.get("completion_tokens") or 0
            pe, ps = PRECIOS.get(lm.model, (0.0, 0.0))
            total["llamadas"] += 1
            total["tokens_entrada"] += ent
            total["tokens_salida"] += sal
            total["usd"] += (ent * pe + ps * sal) / 1e6
    total["usd"] = round(total["usd"], 4)
    return total


def marca(lms: list[dspy.LM]) -> dict[int, int]:
    return {id(lm): len(lm.history) for lm in lms}


# ---------- guardar y cargar ----------

def ruta_programa(nodo: str, modelo: str, etapa: str) -> Path:
    base = AQUI / "programas" if nodo == "router" else PRIVADO / "programas"
    return base / f"{nodo}-{modelo}-{etapa}.json"


def guardar(prog: dspy.Predict, nodo: str, modelo: str, etapa: str) -> Path:
    ruta = ruta_programa(nodo, modelo, etapa)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps({"nodo": nodo, "modelo": modelo, "etapa": etapa, "estado": prog.dump_state()},
                               ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return ruta
