"""Texto de calibración del imatrix: 64 ejemplos de entrenamiento (nunca de evaluación) en ChatML, tal como los ve
el modelo en producción (system del router, entrada, bloque de razonamiento vacío y el JSON).
    python experimentos/lora-router/papers/calibracion.py <salida.txt> [semilla]"""
import json
import random
import sys
from pathlib import Path

filas = [json.loads(x) for x in Path("datos/procesados/lora-router/entrenamiento-produccion.jsonl").read_text(encoding="utf-8").splitlines()]
random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 0).shuffle(filas)
texto = "".join(f"<|im_start|>system\n{f['system']}<|im_end|>\n<|im_start|>user\n{f['user']}<|im_end|>\n"
                f"<|im_start|>assistant\n<think>\n\n</think>\n\n{f['assistant']}<|im_end|>\n" for f in filas[:64])
Path(sys.argv[1]).write_text(texto, encoding="utf-8")
print(f"{len(texto)} caracteres, 64 ejemplos")
