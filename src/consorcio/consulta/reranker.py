"""`extraer` sin modelo de chat: un cross-encoder elige frases literales de las páginas (CONSULTA_EXTRAER=reranker).

Viene de experimentos/benchmark/reranker.py y sin_chat/onnx/ (mmarco-mMiniLMv2-L12-H384-v1 en ONNX int8, umbral −2,2
ajustado en dev). Recibe el mismo texto que el `extraer` del modelo (pregunta + fuentes de `armar_contexto`), lo parte
en frases y devuelve un `CitasExtraidas` con las 3 mejores que pasen el umbral; si ninguna pasa, `verificar` deriva.
Los archivos del modelo los deja `sin_chat/onnx/exportar.py` en RERANKER_DIR.
"""
from __future__ import annotations

import os
import re

from ..config import config
from .esquemas import MAX_CITAS, CitasExtraidas, CitaTextual

MIN, MAX = 20, 300  # el verificador pide 15 caracteres normalizados; el schema, hasta 300
MAX_TOKENS = 512  # model_max_length del tokenizer, igual que en sentence-transformers

_FUENTE = re.compile(r"^\[Fuente (\d+)\]")
_PAGINA = re.compile(r"=== Página (\d+) ===\n")
_CORTE = re.compile(r"(?<=[.;:])\s+|\n\s*\n")
_modelo = None


def _cargar():
    global _modelo
    if _modelo is None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        carpeta = config._absoluta(config.reranker_dir)
        opciones = ort.SessionOptions()
        opciones.intra_op_num_threads = int(os.environ.get("OMP_NUM_THREADS", "4"))
        # onnxruntime acepta los bytes del modelo: así no depende de que la ruta sea ASCII ("Maestría")
        sesion = ort.InferenceSession((carpeta / "model_int8.onnx").read_bytes(), opciones,
                                      providers=["CPUExecutionProvider"])
        tok = Tokenizer.from_file(str(carpeta / "tokenizer.json"))
        tok.enable_truncation(MAX_TOKENS)
        tok.enable_padding()
        _modelo = sesion, tok
    return _modelo


def puntuar(pares: list[tuple[str, str]], batch_size: int = 32) -> list[float]:
    """Logit crudo, como `CrossEncoder.predict`: el umbral mantiene su escala."""
    import numpy as np

    sesion, tok = _cargar()
    nombres = {i.name for i in sesion.get_inputs()}
    puntajes: list[float] = []
    for i in range(0, len(pares), batch_size):
        cod = tok.encode_batch(pares[i:i + batch_size])
        entradas = {"input_ids": np.array([c.ids for c in cod], dtype=np.int64),
                    "attention_mask": np.array([c.attention_mask for c in cod], dtype=np.int64)}
        if "token_type_ids" in nombres:
            entradas["token_type_ids"] = np.array([c.type_ids for c in cod], dtype=np.int64)
        puntajes += sesion.run(None, entradas)[0][:, 0].astype(float).tolist()
    return puntajes


def _trozos(texto: str) -> list[str]:
    """Frases contiguas del texto; las largas se parten por palabras para no pasar de MAX."""
    salida = []
    for frase in _CORTE.split(texto):
        frase = " ".join(frase.split())  # `normalizar` colapsa los espacios: la cita sigue verificando
        while len(frase) > MAX:
            corte = frase.rfind(" ", 0, MAX)
            corte = corte if corte > MIN else MAX
            salida.append(frase[:corte])
            frase = frase[corte:].lstrip()
        if len(frase) >= MIN:
            salida.append(frase)
    return salida


def candidatos(usuario: str) -> tuple[str, list[dict]]:
    pregunta = usuario.split("\n\nFuentes:\n\n", 1)[0].removeprefix("Pregunta del vecino: ").strip()
    cuerpo = usuario.split("\n\nFuentes:\n\n", 1)[-1]
    filas = []
    for bloque in cuerpo.split("\n\n----------\n\n"):
        m = _FUENTE.match(bloque)
        if not m or "Texto de las páginas:\n" not in bloque:
            continue
        paginas = _PAGINA.split(bloque.split("Texto de las páginas:\n", 1)[1])
        # split con un grupo: ["", n1, texto1, n2, texto2, ...]
        for numero, texto in zip(paginas[1::2], paginas[2::2], strict=False):
            for t in _trozos(texto):
                filas.append({"fuente": int(m[1]), "pagina": int(numero), "cita": t})
    return pregunta, filas


def extraer(usuario: str) -> CitasExtraidas:
    return extraer_con_puntaje(usuario)[0]


def extraer_con_puntaje(usuario: str) -> tuple[CitasExtraidas, float]:
    """Además de las citas, el puntaje de la mejor frase (−inf sin frases): lo usa la reescritura condicional."""
    pregunta, filas = candidatos(usuario)
    if not filas:
        return CitasExtraidas(puede_responder=False, citas=[], falta="sin texto en las fuentes"), float("-inf")
    puntajes = puntuar([(pregunta, f["cita"]) for f in filas])
    orden = sorted(zip(puntajes, filas, strict=True), key=lambda x: -x[0])
    # Dos secciones de la misma página traen la misma frase: sin esto, la respuesta repite la cita
    vistas: set[str] = set()
    unicas = [(p, f) for p, f in orden if not (f["cita"] in vistas or vistas.add(f["cita"]))]
    elegidas = [f for p, f in unicas[:MAX_CITAS] if p >= config.reranker_umbral]
    return CitasExtraidas(puede_responder=bool(elegidas), citas=[CitaTextual(**f) for f in elegidas],
                          falta=None if elegidas else "ninguna frase supera el umbral del reranker"), orden[0][0]
