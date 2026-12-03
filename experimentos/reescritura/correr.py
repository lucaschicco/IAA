"""Reescritura condicional de la consulta: baseline y variantes sobre datos/evaluacion/preguntas_sinonimos.csv.

Corre cada pregunta por la app completa (`atender`: router, búsqueda, reranker, redactar y verificación) como el
propietario demo de Las Palmeras y guarda, por pregunta, el resultado, el puntaje top-1 del reranker, la consulta
reescrita y un juicio de un modelo contra la respuesta esperada. Ver docs/evaluaciones/2026-12-03-reescritura-condicional.md.

    python experimentos/reescritura/correr.py <salida.json> [--particion dev|test|todas]
        [--umbral U --modo sinonimos|pseudodoc --proveedor P --modelo M]   # sin --umbral: baseline
"""
from __future__ import annotations

import argparse
import csv
import json
import time

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from consorcio.agente import grafo, nodos
from consorcio.almacen.postgres import Usuario, engine
from consorcio.config import config
from consorcio.identidad import Identidad
from consorcio.llm import Contador, invocar_estructurado

JUEZ = """Sos juez de un asistente de un consorcio. Recibís una pregunta, la respuesta esperada (de los documentos)
y la respuesta que dio el asistente. `correcta` es true si la respuesta del asistente dice lo mismo que la esperada
en lo que se preguntó (puede dar más detalle o citar más); false si contradice, si contesta otra cosa o si le falta
el dato central."""


class Juicio(BaseModel):
    correcta: bool = Field(description="true si la respuesta coincide con la esperada en lo preguntado")
    motivo: str = Field(description="Una oración")


_capturado: dict = {}
_preguntar = nodos.preguntar


def _preguntar_capturado(*a, **kw):
    final = _preguntar(*a, **kw)
    _capturado.update(final)
    return final


nodos.preguntar = _preguntar_capturado


def juzgar(p: dict, respuesta: str) -> dict:
    j = invocar_estructurado(Contador(), "juez", JUEZ, f"Pregunta: {p['pregunta']}\nEsperada: {p['respuesta_esperada']}"
                             f"\nDel asistente: {respuesta}", Juicio, modelo="claude-haiku-5-5", proveedor="anthropic")
    return j.model_dump()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("salida")
    ap.add_argument("--particion", default="todas")
    ap.add_argument("--umbral", type=float)
    ap.add_argument("--modo", default="sinonimos")
    ap.add_argument("--proveedor", default="")
    ap.add_argument("--modelo", default="")
    a = ap.parse_args()
    if a.umbral is not None:
        config.consulta_reescribir, config.consulta_reescribir_umbral = True, a.umbral
        config.consulta_reescribir_modo = a.modo
        config.llm_provider_reescribir, config.llm_model_reescribir = a.proveedor, a.modelo
    with open("datos/evaluacion/preguntas_sinonimos.csv", encoding="utf-8") as f:
        preguntas = [r for r in csv.DictReader(f) if a.particion in ("todas", r["particion"])]
    with Session(engine()) as s:
        uid = s.scalar(select(Usuario.id).where(Usuario.sujeto_externo == "demo-prop-palmeras"))
    vecino = Identidad(uid, "demo-palmeras", "propietario", ())
    filas = []
    for p in preguntas:
        _capturado.clear()
        t0 = time.perf_counter()
        r = grafo.atender(p["pregunta"], vecino, None, "cli", origen="evaluacion")
        segundos = round(time.perf_counter() - t0, 2)
        c = _capturado
        respondida = r["resultado"] == "respondida"
        fila = {"id": p["id"], "particion": p["particion"], "debe": p["debe"], "intencion": r["intencion"],
                "resultado": r["resultado"], "respondida": respondida, "segundos": segundos,
                "top1": c.get("top1"), "reescrita": c.get("reescrita"), "motivo": c.get("motivo"),
                # sin consulta (el router lo mandó a expensas): el mensaje del agente
                "respuesta": ((c.get("respuesta") or {}).get("respuesta") or r["mensaje"]) if respondida else None,
                "reescribir_seg": sum(ll.segundos for ll in (c.get("_contador") or Contador()).llamadas
                                      if ll.nodo == "reescribir")}
        if respondida and p["debe"] == "responder":
            fila["juicio"] = juzgar(p, fila["respuesta"])
        fila["acierto"] = (fila.get("juicio", {}).get("correcta", False) if p["debe"] == "responder"
                           else not respondida)
        print(json.dumps({k: fila[k] for k in ("id", "resultado", "top1", "acierto", "segundos")}), flush=True)
        filas.append(fila)
    with open(a.salida, "w", encoding="utf-8") as f:
        json.dump({"args": vars(a), "filas": filas}, f, ensure_ascii=False, indent=1, default=str)


if __name__ == "__main__":
    main()
