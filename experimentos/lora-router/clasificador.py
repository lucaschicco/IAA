"""Clasificador e5 reentrenado con los datos del LoRA, filtro contra la evaluación y simulación del router híbrido.

Dentro de `app` (onnxruntime, tokenizers y scikit-learn; el encoder ONNX de experimentos/benchmark/sin_chat/onnx/):
    python experimentos/lora-router/clasificador.py filtrar        # saca del entrenamiento los casi iguales a la evaluación
    python experimentos/lora-router/clasificador.py entrenar       # regresión logística sobre e5, C por validación cruzada
    python experimentos/lora-router/clasificador.py predecir dev   # test: predecir test --test-final
    python experimentos/lora-router/clasificador.py hibrido dev haiku-prompt   # barrido de τ contra la corrida del respaldo
    python experimentos/lora-router/clasificador.py prueba
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import joblib
import numpy as np

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "experimentos" / "benchmark" / "sin_chat" / "onnx"))
from router_onnx import embeber  # noqa: E402

DATOS = RAIZ / "datos" / "procesados" / "lora-router"
EVALUACION = RAIZ / "datos" / "evaluacion" / "mensajes_router_v2.csv"
VIEJO = RAIZ / "datos" / "evaluacion" / "mensajes_agente.csv"
RESULTADOS = RAIZ / "docs" / "evaluaciones" / "lora-router"
UMBRAL_DUPLICADO = 0.9  # coseno e5, igual que en el benchmark
VALORES_C = (0.3, 1, 3, 10, 30, 100)
# Las que funcionan sin los campos de SalidaRouter: expensas necesita unidad y período, y reclamo y derivar crean una
# solicitud con el título y el detalle que escribe el modelo (agente/nodos.py)
SOLAS = {"reglamento", "documentos", "fuera_de_alcance"}
TAUS = [round(x, 2) for x in np.arange(0.5, 0.96, 0.05)]


def _jsonl(nombre: str) -> list[dict]:
    return [json.loads(x) for x in (DATOS / nombre).read_text(encoding="utf-8").splitlines() if x.strip()]


def _csv(ruta: Path, particion: str | None = None) -> list[dict]:
    with open(ruta, encoding="utf-8") as fh:
        return [f for f in csv.DictReader(fh) if particion is None or f["particion"] == particion]


def filtrar() -> None:
    entren = _jsonl("entrenamiento.jsonl")
    mensaje = {m["id"]: m["mensaje"] for m in _jsonl("mensajes.jsonl")}
    evaluacion = [f["mensaje"] for f in _csv(EVALUACION) + _csv(VIEJO)]
    e_tr, e_ev = embeber([mensaje[f["id"]] for f in entren]), embeber(evaluacion)
    maximo = (e_tr @ e_ev.T).max(axis=1)
    quedan = [dict(f, mensaje=mensaje[f["id"]]) for f, m in zip(entren, maximo, strict=True) if m < UMBRAL_DUPLICADO]
    (DATOS / "entrenamiento-filtrado.jsonl").write_text(
        "".join(json.dumps(f, ensure_ascii=False) + "\n" for f in quedan), encoding="utf-8")
    print(f"{len(entren)} → {len(quedan)} (se fueron {len(entren) - len(quedan)} con coseno ≥ {UMBRAL_DUPLICADO})")


def entrenar() -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold, cross_val_score

    filas = _jsonl("entrenamiento-filtrado.jsonl")
    x, y = embeber([f["mensaje"] for f in filas]), [f["intencion"] for f in filas]
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=0)
    puntajes = {c: float(np.mean(cross_val_score(LogisticRegression(C=c, max_iter=5000), x, y, cv=cv))) for c in VALORES_C}
    mejor = max(puntajes, key=puntajes.get)
    joblib.dump({"clf": LogisticRegression(C=mejor, max_iter=5000).fit(x, y)}, DATOS / "clasificador-v2.joblib")
    print(json.dumps({"n": len(filas), "cv_por_C": puntajes, "C": mejor}, indent=1))


def predecir(particion: str) -> None:
    filas = _csv(EVALUACION, particion)
    clf = joblib.load(DATOS / "clasificador-v2.joblib")["clf"]
    prob = clf.predict_proba(embeber([f["mensaje"] for f in filas]))
    salida = [{"id": f["id"], "esperada": f["intencion_esperada"], "con_historial": bool(f["conversacion"]),
               "predicha": str(clf.classes_[p.argmax()]), "prob": round(float(p.max()), 4)} for f, p in zip(filas, prob, strict=True)]
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    (RESULTADOS / f"e5-v2-{particion}.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"e5 v2 en {particion}: {sum(s['predicha'] == s['esperada'] for s in salida)}/{len(salida)}")


def combinar(e5: list[dict], respaldo: dict[str, str], tau: float) -> list[tuple[str, bool]]:
    """(intención final, la decidió e5) por mensaje."""
    return [(x["predicha"], True) if x["prob"] >= tau and x["predicha"] in SOLAS and not x["con_historial"]
            else (respaldo[x["id"]], False) for x in e5]


def hibrido(particion: str, respaldo: str) -> None:
    e5 = json.loads((RESULTADOS / f"e5-v2-{particion}.json").read_text(encoding="utf-8"))
    # respaldo = configuración y variante, como en el nombre del archivo: "haiku-prompt", "qwen3-1.7b-lora-forzada"
    nombre = f"{respaldo}-router-{particion}.json"
    corrida = RESULTADOS / "gpu" / nombre if (RESULTADOS / "gpu" / nombre).exists() else RESULTADOS / nombre
    det = json.loads(corrida.read_text(encoding="utf-8"))["resultado"]["routers"]["modelo"]["detalle"]
    resp = {f["id"]: f.get("intencion") for f in det}
    base = sum(resp[x["id"]] == x["esperada"] for x in e5)
    filas = []
    for tau in TAUS:
        c = combinar(e5, resp, tau)
        filas.append({"tau": tau, "aciertos": sum(i == x["esperada"] for (i, _), x in zip(c, e5, strict=True)),
                      "decide_e5": sum(d for _, d in c), "n": len(e5)})
    print(f"respaldo {respaldo} solo: {base}/{len(e5)}")
    for f in filas:
        print(f"  τ={f['tau']:.2f}  {f['aciertos']}/{f['n']}  e5 decide {f['decide_e5']}")
    (RESULTADOS / f"hibrido-{respaldo}-{particion}.json").write_text(
        json.dumps({"respaldo": respaldo, "corrida": corrida.name, "respaldo_solo": base, "barrido": filas}, indent=1),
        encoding="utf-8")


def prueba() -> None:
    e5 = [{"id": "a", "predicha": "reglamento", "prob": 0.9, "con_historial": False},
          {"id": "b", "predicha": "expensas", "prob": 0.99, "con_historial": False},
          {"id": "c", "predicha": "reglamento", "prob": 0.99, "con_historial": True},
          {"id": "d", "predicha": "documentos", "prob": 0.6, "con_historial": False}]
    resp = {"a": "derivar", "b": "derivar", "c": "derivar", "d": "derivar"}
    assert combinar(e5, resp, 0.8) == [("reglamento", True), ("derivar", False), ("derivar", False), ("derivar", False)]
    print("ok")


if __name__ == "__main__":
    accion = sys.argv[1]
    if accion in ("predecir", "hibrido") and sys.argv[2] == "test" and "--test-final" not in sys.argv:
        sys.exit("test se corre una sola vez, al final: agregá --test-final")
    {"filtrar": filtrar, "entrenar": entrenar, "prueba": prueba}.get(accion, lambda: None)()
    if accion == "predecir":
        predecir(sys.argv[2])
    elif accion == "hibrido":
        hibrido(sys.argv[2], sys.argv[3])
