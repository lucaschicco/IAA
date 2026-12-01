"""Juez a ciegas de las respuestas de la consulta (plan, métrica "coherencia con lo consultado").

    MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T -e LLM_PROVIDER=anthropic -e LLM_MODEL=claude-sonnet-5-5 \
        app python experimentos/benchmark/juez.py --particion dev [--configs a b] [--muestra-manual 25]

Lee los `*-consulta-<particion>.json` sin tapar de `datos/procesados/benchmark/originales/` (los de
`docs/evaluaciones/benchmark/` tienen los nombres tapados y el juez no podría comparar con la cita), y deja
ahí los juicios, que llevan texto de los documentos. `--configs` limita a esos archivos (sin el sufijo
`-consulta-<particion>.json`). Junta junta las respuestas no derivadas de todas las
configuraciones, las mezcla y las puntúa una por una sin decir de qué modelo son. Lo ya juzgado (misma
config, variante, pregunta y respuesta) no se vuelve a pedir. `--muestra-manual` deja una planilla con N
respuestas al azar, sin modelo y sin puntaje, para puntuarlas a mano y medir la concordancia con el juez.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

RAIZ = Path(__file__).resolve().parents[2]
DIR = RAIZ / "datos" / "procesados" / "benchmark" / "originales"
PROMPT = Path(__file__).with_name("juez.md")
TOPE_USD = 8.0


# Literal y no ge/le: la salida estructurada por json_schema de Anthropic rechaza minimum/maximum y Ollama no
# los aplica; un enum lo respetan todos.
Puntaje = Literal[1, 2, 3, 4, 5]


class Juicio(BaseModel):
    pertinencia: Puntaje
    fidelidad: Puntaje
    claridad: Puntaje
    coincide_referencia: Puntaje
    justificacion: str


def _clave(r: dict) -> str:
    return hashlib.sha256(f"{r['config']}|{r['variante']}|{r['id']}|{r['respuesta']}".encode()).hexdigest()[:16]


def respuestas(particion: str, configs: list[str] | None = None) -> list[dict]:
    with open(RAIZ / "datos/evaluacion/preguntas_benchmark.csv", encoding="utf-8") as f:
        esperadas = {q["id"]: q["respuesta_esperada"] for q in csv.DictReader(f)}
    filas = []
    for ruta in sorted(DIR.glob(f"*-consulta-{particion}.json")):
        if configs and ruta.name.removesuffix(f"-consulta-{particion}.json") not in configs:
            continue
        corrida = json.loads(ruta.read_text(encoding="utf-8"))
        for d in corrida["resultado"]["detalle"]:
            if d["derivada"] or not d["respuesta"]:
                continue  # las derivaciones se miden en código
            filas.append({"config": corrida["config"], "variante": corrida["variante"], "id": d["id"],
                          "pregunta": d["pregunta"], "referencia": esperadas[d["id"]],
                          "cita": d["cita"], "respuesta": d["respuesta"]})
    return filas


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", choices=["dev", "test"], default="dev")
    ap.add_argument("--muestra-manual", type=int, default=0)
    ap.add_argument("--configs", nargs="*")
    ap.add_argument("--tope", type=float, default=TOPE_USD)
    args = ap.parse_args()

    from consorcio.llm import Contador, invocar_estructurado

    sistema = PROMPT.read_text(encoding="utf-8").split("---", 2)[-1].strip()
    salida = DIR / f"juez-{args.particion}.json"
    hechos = json.loads(salida.read_text(encoding="utf-8")) if salida.exists() else {}
    pendientes = [r for r in respuestas(args.particion, args.configs) if _clave(r) not in hechos]
    random.Random(0).shuffle(pendientes)
    contador = Contador()
    for i, r in enumerate(pendientes, 1):
        if (contador.costo_total() or 0) > args.tope:
            print(f"Tope del juez: US$ {args.tope}. Quedan {len(pendientes) - i + 1}.", file=sys.stderr)
            break
        usuario = (f"PREGUNTA:\n{r['pregunta']}\n\nRESPUESTA DE REFERENCIA:\n{r['referencia']}\n\n"
                   f"CITAS QUE USÓ EL ASISTENTE:\n{r['cita'] or '(ninguna)'}\n\nRESPUESTA DEL ASISTENTE:\n{r['respuesta']}")
        try:
            j = invocar_estructurado(contador, "juez", sistema, usuario, Juicio)
        except Exception as e:
            print(f"{r['config']} {r['id']}: {e}", file=sys.stderr)
            continue
        hechos[_clave(r)] = {k: r[k] for k in ("config", "variante", "id")} | j.model_dump()
        if i % 20 == 0:
            salida.write_text(json.dumps(hechos, ensure_ascii=False, indent=1), encoding="utf-8")
    salida.write_text(json.dumps(hechos, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{salida}: {len(hechos)} juicios, US$ {contador.costo_total() or 0:.3f} en esta corrida")

    if args.muestra_manual:
        todas = respuestas(args.particion, args.configs)
        muestra = random.Random(1).sample(todas, min(args.muestra_manual, len(todas)))
        planilla = DIR / f"juez-manual-{args.particion}.csv"
        with open(planilla, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["clave", "pregunta", "referencia", "cita", "respuesta",
                        "pertinencia", "fidelidad", "claridad", "coincide_referencia"])
            for r in muestra:
                w.writerow([_clave(r), r["pregunta"], r["referencia"], r["cita"], r["respuesta"], "", "", "", ""])
        print(f"planilla para puntuar a mano: {planilla}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
