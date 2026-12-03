"""Suma el adaptador al modelo base en bf16 y lo guarda en safetensors, para convert_hf_to_gguf.py."""
import sys
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

nombre = sys.argv[1] if len(sys.argv) > 1 else "completo"
d = Path("datos/procesados/lora-router") / nombre
base = AutoModelForCausalLM.from_pretrained("Qwen/Qwen3-1.7B", dtype=torch.bfloat16)
fusionado = PeftModel.from_pretrained(base, str(d / "adaptador")).merge_and_unload()
fusionado.save_pretrained(str(d / "fusionado"))
AutoTokenizer.from_pretrained(str(d / "adaptador")).save_pretrained(str(d / "fusionado"))
print("fusionado en", d / "fusionado")
