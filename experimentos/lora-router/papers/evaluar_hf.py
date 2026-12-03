"""Paso 2b: predice dev (v2 y real) con un adaptador de Hugging Face, en el formato con que se entrenó.
- gen: genera el JSON de SalidaRouter con la plantilla del entrenamiento (greedy, hasta 512 tokens); la validación
  contra SalidaRouter la hace analizar.py hf, que tiene `consorcio`.
- cls: argmax de la capa de clasificación, con confianza, margen y entropía.
En el contenedor `lora`:
    python experimentos/lora-router/papers/evaluar_hf.py gen Qwen/Qwen3-1.7B datos/procesados/lora-router/completo/adaptador gen-1.7b-v2
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch

D = Path("datos/procesados/lora-router/papers")
tipo, base, adaptador, nombre = sys.argv[1:5]
filas = [json.loads(x) for x in (D / "eval-dev.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
salida = []
t0 = time.perf_counter()
if tipo == "cls":
    sys.path.insert(0, str(Path(__file__).parent))
    from entrenar_cls import INTENCIONES, cargar

    tok, modelo = cargar(base, adaptador)
    modelo.eval()
    for f in filas:
        with torch.no_grad():
            p = torch.softmax(modelo(**tok(f["user"], return_tensors="pt").to(0)).logits[0].float(), -1).cpu().numpy()
        orden = p.argsort()[::-1]
        salida.append({"set": f["set"], "id": f["id"], "esperada": f["esperada"], "predicha": INTENCIONES[orden[0]],
                       "confianza": round(float(p[orden[0]]), 4), "margen": round(float(p[orden[0]] - p[orden[1]]), 4),
                       "entropia": round(float(-(p * np.log(p + 1e-12)).sum()), 4)})
else:
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    sys.path.insert(0, "experimentos/lora-router/entrenar")
    from entrenar import prompt

    tok = AutoTokenizer.from_pretrained(base)
    modelo = AutoModelForCausalLM.from_pretrained(base, dtype=torch.bfloat16, device_map={"": 0}, quantization_config=BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16))
    modelo = PeftModel.from_pretrained(modelo, adaptador).eval()
    for f in filas:
        ids = tok(prompt(tok, f), return_tensors="pt").to(0)
        with torch.no_grad():
            out = modelo.generate(**ids, max_new_tokens=512, do_sample=False)
        nuevos = out[0][ids.input_ids.shape[1]:]
        salida.append({"set": f["set"], "id": f["id"], "esperada": f["esperada"], "tokens": len(nuevos),
                       "texto": tok.decode(nuevos, skip_special_tokens=True)})
(D / f"pred-{nombre}.json").write_text(json.dumps({"tipo": tipo, "base": base, "adaptador": adaptador,
                                                    "segundos": round(time.perf_counter() - t0, 1), "filas": salida},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
print(nombre, "listo")
