"""Exporta los dos encoders a ONNX y los cuantiza a int8 dinámico.

Uso: python exportar.py   (en un venv con optimum-onnx, que trae su propio transformers; ver LEEME.md)
Deja en modelos/<nombre>/ el model.onnx (fp32), el model_int8.onnx y el tokenizer.json. modelos/ está ignorado en git.
"""
import shutil
import tempfile
from pathlib import Path

from onnxruntime.quantization import QuantType, quantize_dynamic
from optimum.onnxruntime import ORTModelForFeatureExtraction, ORTModelForSequenceClassification
from transformers import AutoTokenizer

AQUI = Path(__file__).resolve().parent
MODELOS = {
    "e5-small": ("intfloat/multilingual-e5-small", ORTModelForFeatureExtraction),
    "mmarco-minilm": ("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", ORTModelForSequenceClassification),
}


def main() -> None:
    for nombre, (repo, clase) in MODELOS.items():
        destino = AQUI / "modelos" / nombre
        clase.from_pretrained(repo, export=True).save_pretrained(destino)
        AutoTokenizer.from_pretrained(repo).save_pretrained(destino)
        # onnx no abre rutas con caracteres no ASCII en Windows ("Maestría"): se cuantiza en una carpeta temporal
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(destino / "model.onnx", Path(tmp) / "model.onnx")
            # per_channel: con la escala por tensor, el top 3 del reranker coincidía en 5/20; por canal, en 13/20 (LEEME)
            quantize_dynamic(Path(tmp) / "model.onnx", Path(tmp) / "model_int8.onnx", weight_type=QuantType.QInt8,
                             per_channel=True)
            shutil.copy(Path(tmp) / "model_int8.onnx", destino / "model_int8.onnx")
        print(nombre, {p.name: round(p.stat().st_size / 2**20, 1) for p in destino.glob("*.onnx")})


if __name__ == "__main__":
    main()
