"""Compara los encoders ONNX int8 contra torch y deja resultados.json (solo números, sin texto de los documentos).

Uso (en el venv sin torch, ver LEEME.md):
  python medir.py --python-torch <python de un venv con sentence-transformers>
Los pares del reranker salen de pares.py dentro del contenedor `app` (solo lectura) y quedan en memoria.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import joblib
import numpy as np

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parents[3]
ROUTER_JOBLIB = AQUI.parent / "router" / "router.joblib"
HF = {"router": "intfloat/multilingual-e5-small", "reranker": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"}
CARPETA = {"router": "e5-small", "reranker": "mmarco-minilm"}


def pares_dev() -> str:
    r = subprocess.run(["docker", "exec", "-w", "/app", "consorcio-app", "python",
                        "experimentos/benchmark/sin_chat/onnx/pares.py"], capture_output=True, check=True)
    return r.stdout.decode("utf-8")


def correr(python: str, tarea: str, backend: str, entrada: str) -> dict:
    env = {**os.environ, "OMP_NUM_THREADS": "4", "HF_HUB_DISABLE_PROGRESS_BARS": "1", "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([python, str(AQUI / "medir_proceso.py"), tarea, backend], input=entrada.encode("utf-8"),
                       capture_output=True, check=True, env=env, cwd=AQUI)
    return json.loads(r.stdout)


def rangos(x: np.ndarray) -> np.ndarray:
    return np.argsort(np.argsort(x)).astype(float)


def spearman(a, b) -> float:
    return float(np.corrcoef(rangos(np.asarray(a)), rangos(np.asarray(b)))[0, 1])


def disco_mb(tarea: str) -> dict:
    from huggingface_hub import scan_cache_dir

    carpeta = AQUI / "modelos" / CARPETA[tarea]
    torch_mb = next(r.size_on_disk for r in scan_cache_dir().repos if r.repo_id == HF[tarea]) / 2**20
    onnx_mb = sum((carpeta / f).stat().st_size for f in ("model_int8.onnx", "tokenizer.json")) / 2**20
    return {"onnx_int8_con_tokenizer": round(onnx_mb, 1), "torch_cache_hf": round(torch_mb, 1)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python-torch", required=True)
    args = ap.parse_args()
    pares = pares_dev()
    med = {(t, b): correr(py, t, b, pares if t == "reranker" else "")
           for t in ("router", "reranker") for b, py in (("torch", args.python_torch), ("onnx", sys.executable))}

    # Router: mismo LogisticRegression sobre los dos embeddings
    import csv

    with open(REPO / "datos/evaluacion/mensajes_agente.csv", encoding="utf-8") as fh:
        esperadas = [f["intencion_esperada"] for f in csv.DictReader(fh) if f["particion"] == "dev"]
    clf = joblib.load(ROUTER_JOBLIB)["clf"]
    emb = {b: np.array([s[0] for s in med[("router", b)]["salidas"]]) for b in ("torch", "onnx")}
    acierto = {b: int((clf.predict(emb[b]) == np.array(esperadas)).sum()) for b in emb}
    cos = (emb["torch"] * emb["onnx"]).sum(axis=1)

    # Reranker: orden de las frases dentro de cada consulta
    pt, po = med[("reranker", "torch")]["salidas"], med[("reranker", "onnx")]["salidas"]
    rho = [spearman(a, b) for a, b in zip(pt, po, strict=True)]
    top3 = [len(set(np.argsort(a)[::-1][:3]) & set(np.argsort(b)[::-1][:3])) for a, b in zip(pt, po, strict=True)]
    frases = [len(s) for s in pt]

    def recursos(t: str, b: str) -> dict:
        return {k: med[(t, b)][k] for k in ("latencia_ms", "segundos_carga", "ram_mb", "torch_importado")}

    resultados = {
        "hilos": 4,
        "router": {
            "n_dev": len(esperadas),
            "acierto_intencion": {b: f"{acierto[b]}/{len(esperadas)}" for b in acierto},
            "coseno_torch_vs_onnx": {"min": round(float(cos.min()), 4), "medio": round(float(cos.mean()), 4),
                                     "diferencia_max": round(float(1 - cos.min()), 4)},
            "torch": recursos("router", "torch"), "onnx_int8": recursos("router", "onnx"), "disco_mb": disco_mb("router"),
        },
        "reranker": {
            "consultas": len(pt), "batch_size": 32,
            "frases_por_consulta": {"min": min(frases), "mediana": int(np.median(frases)), "max": max(frases)},
            "spearman": {"medio": round(float(np.mean(rho)), 4), "min": round(float(min(rho)), 4)},
            "top3": {"identico": f"{sum(t == 3 for t in top3)}/{len(top3)}",
                     "coincidencia_media": round(float(np.mean(top3)) / 3, 3)},
            "logit_diferencia_abs": {"media": round(float(np.mean([abs(x - y) for a, b in zip(pt, po, strict=True)
                                                                    for x, y in zip(a, b, strict=True)])), 3)},
            "torch": recursos("reranker", "torch"), "onnx_int8": recursos("reranker", "onnx"),
            "disco_mb": disco_mb("reranker"),
        },
    }
    (AQUI / "resultados.json").write_text(json.dumps(resultados, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(resultados, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
