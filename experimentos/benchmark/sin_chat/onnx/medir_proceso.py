"""Un proceso por (tarea, backend): carga un solo encoder, mide y devuelve JSON por stdout. Lo llama medir.py.

Uso: python medir_proceso.py router|reranker onnx|torch   (reranker lee los pares por stdin)
Con backend onnx no se importa torch: el proceso termina con un assert que lo comprueba.
"""
import csv
import json
import sys
import time
from pathlib import Path

import numpy as np
import psutil

AQUI = Path(__file__).resolve().parent
SET_ROUTER = AQUI.parents[3] / "datos/evaluacion/mensajes_agente.csv"
REPETICIONES = {"router": 5, "reranker": 3}


def cargar(tarea: str, backend: str):
    if backend == "onnx":
        if tarea == "router":
            from router_onnx import embeber

            embeber(["calentamiento"])
            return embeber
        from reranker_onnx import puntuar

        puntuar([("a", "b")])
        return puntuar
    import torch

    torch.set_num_threads(4)
    if tarea == "router":
        from sentence_transformers import SentenceTransformer

        m = SentenceTransformer("intfloat/multilingual-e5-small", device="cpu")
        return lambda ms: m.encode(["query: " + x for x in ms], normalize_embeddings=True, batch_size=32)
    from sentence_transformers import CrossEncoder

    m = CrossEncoder("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", device="cpu")
    return lambda pares: m.predict(pares, batch_size=32).tolist()


def main() -> None:
    tarea, backend = sys.argv[1], sys.argv[2]
    proceso = psutil.Process()
    rss_inicial = proceso.memory_info().rss
    t = time.perf_counter()
    fn = cargar(tarea, backend)
    segundos_carga = time.perf_counter() - t

    if tarea == "router":
        with open(SET_ROUTER, encoding="utf-8") as fh:
            unidades = [[f["mensaje"]] for f in csv.DictReader(fh) if f["particion"] == "dev"]
    else:
        unidades = [[(c["pregunta"], f) for f in c["frases"]] for c in json.load(sys.stdin)]
    salidas, latencias = [], []
    for u in unidades:
        for _ in range(REPETICIONES[tarea]):
            t = time.perf_counter()
            r = fn(u)
            latencias.append((time.perf_counter() - t) * 1000)
        salidas.append(np.asarray(r).tolist())
    memoria = proceso.memory_info()
    if backend == "onnx":
        assert "torch" not in sys.modules, "el proceso ONNX importó torch"
    json.dump({
        "salidas": salidas,
        "latencia_ms": {"p50": round(float(np.percentile(latencias, 50)), 1),
                        "p95": round(float(np.percentile(latencias, 95)), 1), "mediciones": len(latencias)},
        "segundos_carga": round(segundos_carga, 1),
        # peak_wset solo existe en Windows; en Linux queda el rss final
        "ram_mb": {"antes_de_cargar": round(rss_inicial / 2**20), "final": round(memoria.rss / 2**20),
                   "pico": round(getattr(memoria, "peak_wset", memoria.rss) / 2**20)},
        "torch_importado": "torch" in sys.modules,
    }, sys.stdout)


if __name__ == "__main__":
    main()
