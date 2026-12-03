"""Filtra los sintéticos casi duplicados del set de evaluación, valida con CV y entrena el clasificador.

Uso: python entrenar.py   (lee datos_sinteticos_crudos.csv de generar.py; deja datos_sinteticos.csv y router.joblib)
"""
import csv
import json

import joblib
import numpy as np
from comun import (
    AQUI,
    ARCHIVO_MODELO,
    INTENCIONES,
    MODELO_EMB,
    PREFIJO,
    cargar_encoder,
    embeber,
    leer_evaluacion,
)
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score

UMBRAL_DUPLICADO = 0.9  # coseno entre embeddings e5, contra dev y test de mensajes_agente.csv
VALORES_C = (0.3, 1, 3, 10, 30, 100)


def main() -> None:
    with open(AQUI / "datos_sinteticos_crudos.csv", encoding="utf-8") as fh:
        crudos = list(csv.DictReader(fh))
    encoder = cargar_encoder()
    x = embeber(encoder, [f["mensaje"] for f in crudos])
    evaluacion = leer_evaluacion()  # dev y test: ninguno de los dos puede filtrarse al entrenamiento
    sim = x @ embeber(encoder, [f["mensaje"] for f in evaluacion]).T
    maximo = sim.max(axis=1)
    quitados = [
        {"sintetico": crudos[i]["mensaje"], "id_evaluacion": evaluacion[int(sim[i].argmax())]["id"],
         "similitud": round(float(maximo[i]), 3)}
        for i in np.where(maximo > UMBRAL_DUPLICADO)[0]
    ]
    quedan = maximo <= UMBRAL_DUPLICADO
    filas = [f for f, q in zip(crudos, quedan, strict=True) if q]
    x, y = x[quedan], np.array([f["intencion"] for f in filas])
    assert set(y) == set(INTENCIONES), "falta alguna intención en los sintéticos"
    with open(AQUI / "datos_sinteticos.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["mensaje", "intencion", "estilo"])
        w.writeheader()
        w.writerows(filas)

    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=0)
    puntajes = {c: cross_val_score(LogisticRegression(C=c, max_iter=5000), x, y, cv=cv).tolist() for c in VALORES_C}
    mejor_c = max(puntajes, key=lambda c: np.mean(puntajes[c]))
    clf = LogisticRegression(C=mejor_c, max_iter=5000).fit(x, y)
    joblib.dump({"clf": clf, "modelo_emb": MODELO_EMB, "prefijo": PREFIJO}, ARCHIVO_MODELO)

    resumen = {
        "sinteticos_crudos": len(crudos),
        "quitados_por_similitud": len(quitados),
        "entrenamiento": len(filas),
        "por_intencion": {i: int((y == i).sum()) for i in INTENCIONES},
        "similitud_max_con_evaluacion": {
            "p50": round(float(np.median(maximo)), 3),
            "p95": round(float(np.percentile(maximo, 95)), 3),
            "max": round(float(maximo.max()), 3),
        },
        "cv_5_fold": {str(c): round(float(np.mean(p)), 3) for c, p in puntajes.items()},
        "C_elegido": mejor_c,
        "quitados": quitados,
    }
    (AQUI / "entrenamiento.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in resumen.items() if k != "quitados"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
