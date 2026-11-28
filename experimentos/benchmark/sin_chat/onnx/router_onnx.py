"""Embeddings de multilingual-e5-small en ONNX int8: el reemplazo sin torch de `router/comun.py::embeber`."""
import numpy as np
from sesion import cargar, correr

PREFIJO = "query: "
_modelo = None


def embeber(mensajes: list[str], batch_size: int = 32) -> np.ndarray:
    """Mean pooling sobre la máscara y norma L2, como sentence-transformers con normalize_embeddings=True."""
    global _modelo
    if _modelo is None:
        _modelo = cargar("e5-small")
    sesion, tok = _modelo
    salida = []
    for i in range(0, len(mensajes), batch_size):
        ocultos, mascara = correr(sesion, tok.encode_batch([PREFIJO + m for m in mensajes[i:i + batch_size]]))
        suma = (ocultos * mascara[..., None]).sum(axis=1)
        medio = suma / np.clip(mascara.sum(axis=1, keepdims=True), 1, None)
        salida.append(medio / np.linalg.norm(medio, axis=1, keepdims=True))
    return np.vstack(salida)
