"""Carga un encoder ONNX int8 con onnxruntime y tokenizers, sin torch."""
import os
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

MODELOS = Path(__file__).resolve().parent / "modelos"
MAX_TOKENS = 512  # model_max_length de los dos tokenizers, igual que en sentence-transformers


def cargar(nombre: str) -> tuple[ort.InferenceSession, Tokenizer]:
    opciones = ort.SessionOptions()
    opciones.intra_op_num_threads = int(os.environ.get("OMP_NUM_THREADS", "4"))
    # onnxruntime acepta la ruta como bytes del modelo: así no depende de que la ruta sea ASCII ("Maestría")
    archivo = os.environ.get("ONNX_ARCHIVO", "model_int8.onnx")  # model.onnx = fp32, para separar export de cuantización
    sesion = ort.InferenceSession((MODELOS / nombre / archivo).read_bytes(), opciones,
                                  providers=["CPUExecutionProvider"])
    tok = Tokenizer.from_file(str(MODELOS / nombre / "tokenizer.json"))
    tok.enable_truncation(MAX_TOKENS)
    tok.enable_padding()
    return sesion, tok


def correr(sesion: ort.InferenceSession, codificados) -> tuple[np.ndarray, np.ndarray]:
    """Devuelve la primera salida del modelo y la máscara de atención."""
    mascara = np.array([c.attention_mask for c in codificados], dtype=np.int64)
    entradas = {"input_ids": np.array([c.ids for c in codificados], dtype=np.int64), "attention_mask": mascara}
    nombres = {i.name for i in sesion.get_inputs()}
    if "token_type_ids" in nombres:
        entradas["token_type_ids"] = np.array([c.type_ids for c in codificados], dtype=np.int64)
    return sesion.run(None, entradas)[0], mascara
