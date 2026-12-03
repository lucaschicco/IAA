"""Imprime por stdout los pares pregunta–frases del reranker para las preguntas de dev. Solo lee la base.

Corre dentro del contenedor `app`: docker compose -p iaa exec -T app python experimentos/benchmark/sin_chat/onnx/pares.py
Las frases son texto real del consorcio: medir.py las lee del stdout y no las escribe en ningún archivo.
"""
import csv
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "experimentos/benchmark"))

from reranker import candidatos  # noqa: E402

from consorcio.consulta.buscador import armar_contexto, buscar_secciones  # noqa: E402

CONSORCIO = "mercedes-274"  # el mismo de experimentos/benchmark/correr.py
N_PREGUNTAS = 20


def main() -> None:
    with open(REPO / "datos/evaluacion/preguntas_benchmark.csv", encoding="utf-8") as fh:
        preguntas = [f["pregunta"] for f in csv.DictReader(fh) if f["particion"] == "dev"]
    salida = []
    for p in preguntas:
        resultados = buscar_secciones(p, 3, "tsvector", CONSORCIO)
        if not resultados:
            continue
        contexto, _ = armar_contexto(resultados, CONSORCIO)
        pregunta, filas = candidatos(f"Pregunta del vecino: {p}\n\nFuentes:\n\n{contexto}")
        if filas:
            salida.append({"pregunta": pregunta, "frases": [f["cita"] for f in filas]})
        if len(salida) == N_PREGUNTAS:
            break
    json.dump(salida, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
