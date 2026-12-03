"""mmarco-mMiniLMv2 en ONNX int8: reemplazo sin torch de `CrossEncoder.predict` en experimentos/benchmark/reranker.py.

Devuelve el logit crudo, como `CrossEncoder.predict` (sentence-transformers 6.2 usa activación Identity para este
modelo), así que el `BENCH_UMBRAL` del reranker mantiene su escala.
"""
from sesion import cargar, correr

_modelo = None


def puntuar(pares: list[tuple[str, str]], batch_size: int = 32) -> list[float]:
    global _modelo
    if _modelo is None:
        _modelo = cargar("mmarco-minilm")
    sesion, tok = _modelo
    puntajes: list[float] = []
    for i in range(0, len(pares), batch_size):
        logits, _ = correr(sesion, tok.encode_batch([(p, f) for p, f in pares[i:i + batch_size]]))
        puntajes += logits[:, 0].astype(float).tolist()
    return puntajes
