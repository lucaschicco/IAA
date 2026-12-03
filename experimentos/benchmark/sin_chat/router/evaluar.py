"""Evalúa el clasificador del router sobre una partición de mensajes_agente.csv.

Uso: python evaluar.py dev   (test se corre una sola vez, al final: python evaluar.py test --test-final)
Clasifica solo el mensaje: no ve el historial de la conversación.
"""
import json
import sys
import time
from collections import Counter

import joblib
import numpy as np
import psutil
import torch
from comun import (
    AQUI,
    ARCHIVO_MODELO,
    INTENCIONES,
    MODELO_EMB,
    cargar_encoder,
    embeber,
    leer_evaluacion,
)
from sklearn.metrics import confusion_matrix

REPETICIONES = 5  # pasadas de latencia por mensaje, con el modelo ya cargado


def tamano_en_disco_mb() -> dict:
    from huggingface_hub import scan_cache_dir

    repo = next(r for r in scan_cache_dir().repos if r.repo_id == MODELO_EMB)
    return {
        "encoder_cache_hf": round(repo.size_on_disk / 2**20, 1),
        "clasificador_joblib": round(ARCHIVO_MODELO.stat().st_size / 2**20, 3),
    }


def main() -> None:
    particion = sys.argv[1] if len(sys.argv) > 1 else "dev"
    if particion == "test" and "--test-final" not in sys.argv:
        sys.exit("test se corre una sola vez, al final: agregá --test-final")
    proceso = psutil.Process()
    rss_inicial = proceso.memory_info().rss
    t = time.perf_counter()
    encoder, clf = cargar_encoder(), joblib.load(ARCHIVO_MODELO)["clf"]
    segundos_carga = time.perf_counter() - t
    filas = leer_evaluacion(particion)
    mensajes = [f["mensaje"] for f in filas]
    embeber(encoder, mensajes[:2])  # calentamiento

    predichas, latencias = [], []
    for m in mensajes:
        for _ in range(REPETICIONES):
            t = time.perf_counter()
            pred = clf.predict(embeber(encoder, [m]))[0]
            latencias.append((time.perf_counter() - t) * 1000)
        predichas.append(str(pred))
    memoria = proceso.memory_info()

    esperadas = [f["intencion_esperada"] for f in filas]
    aciertos = [p == e for p, e in zip(predichas, esperadas, strict=True)]
    por_estilo = {}
    for estilo in sorted({f["estilo"] for f in filas}):
        idx = [i for i, f in enumerate(filas) if f["estilo"] == estilo]
        por_estilo[estilo] = f"{sum(aciertos[i] for i in idx)}/{len(idx)}"
    resultados = {
        "particion": particion,
        "n": len(filas),
        "acierto_intencion": f"{sum(aciertos)}/{len(filas)}",
        "acierto_por_estilo": por_estilo,
        "matriz_confusion": {
            "etiquetas": list(INTENCIONES),
            "nota": "filas = esperada, columnas = predicha",
            "valores": confusion_matrix(esperadas, predichas, labels=list(INTENCIONES)).tolist(),
        },
        "errores": [
            {"id": f["id"], "estilo": f["estilo"], "esperada": e, "predicha": p, "con_historial": bool(f["conversacion"])}
            for f, e, p, ok in zip(filas, esperadas, predichas, aciertos, strict=True) if not ok
        ],
        "latencia_ms_por_mensaje": {
            "p50": round(float(np.percentile(latencias, 50)), 1),
            "p95": round(float(np.percentile(latencias, 95)), 1),
            "mediciones": len(latencias),
        },
        "segundos_carga": round(segundos_carga, 1),
        "ram_mb": {
            "rss_antes_de_cargar": round(rss_inicial / 2**20),
            "rss_final": round(memoria.rss / 2**20),
            # peak_wset solo existe en Windows; en Linux queda el rss final
            "rss_pico": round(getattr(memoria, "peak_wset", memoria.rss) / 2**20),
        },
        "disco_mb": tamano_en_disco_mb(),
        "hilos_torch": torch.get_num_threads(),
        "distribucion_predicha": dict(Counter(predichas)),
    }
    salida = AQUI / f"resultados-{particion}.json"
    salida.write_text(json.dumps(resultados, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(resultados, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
