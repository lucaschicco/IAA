"""Paso 2a (DDAIR): datos v3 del router, posteriores a la v2. Con embeddings e5 del mensaje y los centroides por
intención calculados **solo con el entrenamiento** (v2 filtrado), saca los ejemplos más cerca del centroide de otra
intención que del propio. No mira dev ni test. Dentro de consorcio-papers:
    python experimentos/lora-router/papers/ddair.py            # deja entrenamiento-produccion-v3.jsonl
    python experimentos/lora-router/papers/ddair.py prueba
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ / "experimentos" / "benchmark" / "sin_chat" / "onnx"))
DATOS = RAIZ / "datos" / "procesados" / "lora-router"
SALIDA = RAIZ / "docs" / "evaluaciones" / "lora-router" / "papers"


def margenes(emb: np.ndarray, etiquetas: list[str]) -> tuple[np.ndarray, list[str], list[str]]:
    """(coseno al centroide propio − el mayor a otro centroide, intención del centroide más cercano, clases)."""
    clases = sorted(set(etiquetas))
    y = np.array([clases.index(e) for e in etiquetas])
    cent = np.stack([emb[y == i].mean(axis=0) for i in range(len(clases))])
    cent /= np.linalg.norm(cent, axis=1, keepdims=True)
    cos = emb @ cent.T
    propio = cos[np.arange(len(y)), y]
    otros = cos.copy()
    otros[np.arange(len(y)), y] = -np.inf
    return propio - otros.max(axis=1), [clases[i] for i in otros.argmax(axis=1)], clases


def main() -> None:
    from router_onnx import embeber

    filas = [json.loads(x) for x in (DATOS / "entrenamiento-produccion.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    emb = embeber([f["mensaje"] for f in filas])
    margen, vecina, _ = margenes(emb, [f["intencion"] for f in filas])
    fuera = [i for i, m in enumerate(margen) if m < 0]
    pares = Counter(f"{filas[i]['intencion']} → {vecina[i]}" for i in fuera)
    quedan = [f for i, f in enumerate(filas) if margen[i] >= 0]
    (DATOS / "entrenamiento-produccion-v3.jsonl").write_text(
        "".join(json.dumps(f, ensure_ascii=False) + "\n" for f in quedan), encoding="utf-8")
    resumen = {
        "version": "v3 (posterior a v2): v2 filtrado sin los ejemplos más cerca del centroide de otra intención",
        "entrada": len(filas), "salen": len(fuera), "quedan": len(quedan),
        "por_intencion_antes": dict(Counter(f["intencion"] for f in filas)),
        "por_intencion_despues": dict(Counter(f["intencion"] for f in quedan)),
        "pares_salen": dict(pares.most_common()),
        "margen_percentiles": {p: round(float(np.percentile(margen, p)), 4) for p in (1, 5, 10, 50)},
        "ids_salen": [filas[i]["id"] for i in fuera],
    }
    SALIDA.mkdir(parents=True, exist_ok=True)
    (SALIDA / "ddair-v3.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in resumen.items() if k != "ids_salen"}, ensure_ascii=False, indent=1))


def prueba() -> None:
    e = np.array([[1, 0], [0.9, 0.1], [0, 1], [0.95, 0.05]], dtype=float)
    e /= np.linalg.norm(e, axis=1, keepdims=True)
    m, vecina, _ = margenes(e, ["a", "a", "b", "b"])
    assert m[0] > 0 and m[2] > 0 and m[3] < 0 and vecina[3] == "a", (m, vecina)
    print("ok")


if __name__ == "__main__":
    prueba() if sys.argv[1:] == ["prueba"] else main()
