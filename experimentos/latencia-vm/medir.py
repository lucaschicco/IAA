"""Latencia de la POC por la app completa (`atender`), en un contenedor con límites de VM. Ver LEEME.md.

Corre las preguntas de dev de la consulta (preguntas_benchmark.csv) (como un propietario de mercedes-274) y los mensajes de dev v2 del router
(con sus usuarios demo y conversaciones encadenadas). Por turno guarda el total y el tiempo de cada nodo con modelo
(router, redactar) y del reranker ONNX. El primer turno de cada set es el arranque en frío y va aparte.

    python experimentos/latencia-vm/medir.py <perfil> <salida.json>
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
import time
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from consorcio import llm
from consorcio.agente import grafo
from consorcio.almacen.postgres import Usuario, engine
from consorcio.consulta import reranker
from consorcio.identidad import Identidad, resolver_identidad
from consorcio.llm import Contador

_nodos: dict[str, float] = defaultdict(float)
_llamadas: list[dict] = []
_ollama: dict = {}

_registrar = Contador.registrar


def _registrar_medido(self, nodo, modelo, uso, segundos):
    _nodos[nodo] += segundos
    uso = uso or {}
    _llamadas.append({"nodo": nodo, "entrada": int(uso.get("input_tokens") or 0),
                      "salida": int(uso.get("output_tokens") or 0), **_ollama})
    _ollama.clear()
    return _registrar(self, nodo, modelo, uso, segundos)


class _JsonMedido:
    """`llm._ollama_forzado` lee la respuesta con json.load: así se guardan las duraciones que no pasa al Contador."""

    def __getattr__(self, nombre):
        return getattr(json, nombre)

    def load(self, f, **kw):
        d = json.load(f, **kw)
        if "eval_count" in d:
            _ollama.update({k: d.get(k, 0) for k in ("prompt_eval_duration", "eval_duration", "load_duration")})
        return d


llm.json = _JsonMedido()


_extraer = reranker.extraer


def _extraer_medido(usuario):
    t0 = time.perf_counter()
    try:
        return _extraer(usuario)
    finally:
        _nodos["reranker"] += time.perf_counter() - t0


Contador.registrar = _registrar_medido
reranker.extraer = _extraer_medido  # nodo_extraer lo importa al llamarlo: toma este


def turno(mensaje: str, identidad: Identidad, conversacion: str | None) -> dict:
    _nodos.clear()
    _llamadas.clear()
    t0 = time.perf_counter()
    r = grafo.atender(mensaje, identidad, conversacion, "cli", origen="evaluacion")
    return {"total": round(time.perf_counter() - t0, 3), **{k: round(v, 3) for k, v in _nodos.items()},
            "intencion": r["intencion"], "resultado": r["resultado"], "conversacion_id": r["conversacion_id"],
            "llamadas": list(_llamadas)}


def resumen(valores: list[float]) -> dict | None:
    if not valores:
        return None
    v = sorted(valores)
    p95 = v[max(0, -(-95 * len(v) // 100) - 1)]  # rango más cercano, como agente/evaluar._p95
    return {"n": len(v), "p50": round(statistics.median(v), 2), "p95": round(p95, 2), "max": round(v[-1], 2)}


def tokens(filas: list[dict]) -> dict:
    """Por nodo: tokens de entrada y salida por llamada (media, p95, máx) y, para Ollama, tokens/s de prefill y
    generación (eval_count / eval_duration)."""
    por_nodo = defaultdict(list)
    for f in filas:
        for ll in f["llamadas"]:
            por_nodo[ll["nodo"]].append(ll)
    salida = {}
    for nodo, lls in por_nodo.items():
        d = {}
        for k in ("entrada", "salida"):
            v = [ll[k] for ll in lls]
            d[k] = {**resumen(v), "media": round(statistics.mean(v), 1)}
        if lls[0].get("eval_duration"):
            d["prefill_tok_s"] = resumen([ll["entrada"] / (ll["prompt_eval_duration"] / 1e9)
                                          for ll in lls if ll.get("prompt_eval_duration")])
            d["generacion_tok_s"] = resumen([ll["salida"] / (ll["eval_duration"] / 1e9)
                                             for ll in lls if ll.get("eval_duration")])
        salida[nodo] = d
    return salida


def main(perfil: str, salida: str) -> None:
    with open("datos/evaluacion/preguntas_benchmark.csv", encoding="utf-8") as f:
        preguntas = [r for r in csv.DictReader(f) if r["particion"] == "dev"]
    with open("datos/evaluacion/mensajes_router_v2.csv", encoding="utf-8") as f:
        mensajes = [r for r in csv.DictReader(f) if r["particion"] == "dev"]
    # El set de la consulta es de mercedes-274, que no tiene usuarios: la identidad se arma con un usuario demo
    with Session(engine()) as s:
        uid = s.scalar(select(Usuario.id).where(Usuario.sujeto_externo == "demo-prop-palmeras"))
    vecino = Identidad(uid, "mercedes-274", "propietario", ())

    frio = {"consulta": turno(preguntas[0]["pregunta"], vecino, None)}
    ident0 = resolver_identidad(mensajes[0]["usuario"], mensajes[0]["consorcio"])
    frio["router"] = turno("hola, ¿a qué hora abre la administración?", ident0, None)

    consulta = [{"id": p["id"], **turno(p["pregunta"], vecino, None)} for p in preguntas]
    router, convs = [], {}
    for m in mensajes:
        clave = m["conversacion"].strip()
        r = turno(m["mensaje"], resolver_identidad(m["usuario"], m["consorcio"]), convs.get(clave))
        if clave and r["conversacion_id"]:
            convs[clave] = r["conversacion_id"]
        router.append({"id": m["id"], "esperada": m["intencion_esperada"], **r})

    def partes(filas):
        return {k: resumen([f[k] for f in filas if k in f]) for k in ("total", "router", "reranker", "redactar")}

    datos = {"perfil": perfil, "frio": frio, "consulta": partes(consulta), "router": partes(router),
             "tokens": {"consulta": tokens(consulta), "router": tokens(router)},
             "detalle": {"consulta": consulta, "router": router}}
    with open(salida, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: datos[k] for k in ("perfil", "frio", "consulta", "router", "tokens")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
