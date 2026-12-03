"""Laya multilingüe (mmBERT, 322M) ajustada con los 1.263 sintéticos filtrados del LoRA, como reemplazo de e5 v2 en el
router híbrido. Informe: docs/evaluaciones/2026-11-29-papers-router.md.

En el contenedor del LoRA, con laya instalado al vuelo (shortcut: pip en cada corrida; pasarlo al Dockerfile si queda):
    LORA="docker compose -p iaa -f experimentos/lora-router/docker-compose.lora.yml --profile lora run --rm --entrypoint sh lora -c"
    $LORA "pip install -q --break-system-packages laya==0.5.7 && python experimentos/lora-router/papers/laya_router.py entrenar"
    $LORA "... python experimentos/lora-router/papers/laya_router.py predecir dev"     # en CPU; test pide --test-final

`predecir` escribe docs/evaluaciones/lora-router/laya-v2-<p>.json con el formato de e5-v2-<p>.json (para
`clasificador.py hibrido <p> <respaldo> laya-v2`) y las predicciones por mensaje para `correr.py` (BENCH_CLASIFICADOR).
"""
from __future__ import annotations

import csv
import json
import resource
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
DATOS = RAIZ / "datos" / "procesados" / "lora-router"
SALIDA = DATOS / "papers" / "laya-v2"
EVALUACION = RAIZ / "datos" / "evaluacion" / "mensajes_router_v2.csv"
RESULTADOS = RAIZ / "docs" / "evaluaciones" / "lora-router"
BASE = "convaiinnovations/laya-multilingual"

# Las definiciones del skill del router (skills/agente/SKILL.md), y fuera de alcance en lenguaje llano
PREGUNTAS = {"intencion": {
    "type": "choice",
    "instructions": "¿Qué quiere el vecino con este mensaje al asistente de la administración de su consorcio?",
    "criteria": {
        "reglamento": "Pregunta qué dicen el reglamento, las actas u otros documentos del consorcio, o qué está permitido.",
        "expensas": "Pregunta por la liquidación de un mes: importes, rubros, gastos, vencimientos o lo que paga una unidad.",
        "documentos": "Pide la lista de documentos cargados en el sistema.",
        "reclamo": "Informa un problema del edificio (una rotura, una pérdida, una molestia) para que quede registrado.",
        "derivar": "Pide hablar con una persona, o un trámite que solo puede resolver la administración.",
        "fuera_de_alcance": "No tiene nada que ver con el consorcio: un saludo, un agradecimiento sin pedido, otro tema.",
    },
}}


def _jsonl(ruta: Path) -> list[dict]:
    return [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines() if x.strip()]


def entrenar() -> None:
    import laya.train as t

    filas = _jsonl(DATOS / "entrenamiento-filtrado.jsonl")
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    datos = SALIDA.parent / "laya-entrenamiento.jsonl"
    datos.write_text("".join(json.dumps({"state": f["mensaje"], "questions": PREGUNTAS,
                                         "expected": {"intencion": f["intencion"]}}, ensure_ascii=False) + "\n"
                             for f in filas), encoding="utf-8")
    t0 = time.perf_counter()
    resumen = t.finetune(str(datos), t.resolve_checkpoint_dir(BASE), str(SALIDA), t.TrainConfig())
    resumen["segundos"] = round(time.perf_counter() - t0, 1)
    (SALIDA / "resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps(resumen, ensure_ascii=False, indent=1, default=str)[:3000])


def predecir(particion: str) -> None:
    import laya
    import torch

    torch.set_num_threads(4)  # como la VM: 4 CPU
    agente = laya.load(str(SALIDA), device="cpu")
    with open(EVALUACION, encoding="utf-8") as fh:
        filas = [f for f in csv.DictReader(fh) if f["particion"] == particion]
    agente.predict(filas[0]["mensaje"], PREGUNTAS)  # calentar
    salida, segundos = [], []
    for f in filas:
        t0 = time.perf_counter()
        r = agente.predict(f["mensaje"], PREGUNTAS)["answers"]["intencion"]
        segundos.append(time.perf_counter() - t0)
        salida.append({"id": f["id"], "mensaje": f["mensaje"], "esperada": f["intencion_esperada"],
                       "con_historial": bool(f["conversacion"]), "predicha": r["choice"],
                       "prob": round(float(max(r["probabilities"].values())), 4)})
    segundos.sort()
    medidas = {"p50_s": round(segundos[len(segundos) // 2], 3), "p95_s": round(segundos[int(len(segundos) * 0.95)], 3),
               "ram_max_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024), "hilos": 4}
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    (RESULTADOS / f"laya-v2-{particion}.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
    (RESULTADOS / f"laya-v2-{particion}-medidas.json").write_text(json.dumps(medidas, indent=1), encoding="utf-8")
    print(f"laya v2 en {particion}: {sum(s['predicha'] == s['esperada'] for s in salida)}/{len(salida)}", medidas)


if __name__ == "__main__":
    accion = sys.argv[1]
    if accion == "predecir" and sys.argv[2] == "test" and "--test-final" not in sys.argv:
        sys.exit("test se corre una sola vez, al final: agregá --test-final")
    entrenar() if accion == "entrenar" else predecir(sys.argv[2])
