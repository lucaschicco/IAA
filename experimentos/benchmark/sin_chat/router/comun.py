"""Lo que comparten entrenar.py y evaluar.py."""
import csv
from pathlib import Path

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parents[3]
SET_EVALUACION = REPO / "datos/evaluacion/mensajes_agente.csv"
MODELO_EMB = "intfloat/multilingual-e5-small"
PREFIJO = "query: "  # e5 pide "query: " también para clasificación
ARCHIVO_MODELO = AQUI / "router.joblib"
# Mismo orden que src/consorcio/agente/esquemas.py::Intencion
INTENCIONES = ("reglamento", "expensas", "documentos", "reclamo", "derivar", "fuera_de_alcance")


def cargar_encoder():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(MODELO_EMB, device="cpu")


def embeber(encoder, mensajes: list[str]):
    return encoder.encode([PREFIJO + m for m in mensajes], normalize_embeddings=True, batch_size=32)


def leer_evaluacion(particion: str | None = None) -> list[dict]:
    with open(SET_EVALUACION, encoding="utf-8") as fh:
        return [f for f in csv.DictReader(fh) if particion is None or f["particion"] == particion]
