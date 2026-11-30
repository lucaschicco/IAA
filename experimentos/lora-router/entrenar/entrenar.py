"""QLoRA del router sobre Qwen/Qwen3-1.7B, con los hiperparámetros fijados en el plan
(docs/evaluaciones/2026-11-29-plan-lora-router.md, "El LoRA"). Corre en el contenedor `lora`.

Entrada: JSONL con {"system", "user", "assistant"} por fila. `assistant` es el JSON de SalidaRouter.
Salida en datos/procesados/lora-router/<nombre>/: el adaptador, metricas.json y plantilla.json (el texto exacto
que ve el modelo, para que probar.py lo compare con lo que arma Ollama).
"""
from __future__ import annotations

import argparse
import json
import platform
import time
from importlib.metadata import version
from pathlib import Path

import torch
from datasets import Dataset
from peft import LoraConfig
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    EarlyStoppingCallback,
)
from trl import SFTConfig, SFTTrainer

BASE = "Qwen/Qwen3-1.7B"
FIN = "<|im_end|>"  # fin de turno de Qwen3: Ollama corta ahí (PARAMETER stop)
MAX_TOKENS = 4096
SEMILLA = 0


def prompt(tok, fila: dict) -> str:
    """System + user + inicio del asistente con el bloque de pensamiento vacío, como Ollama con think: false."""
    return tok.apply_chat_template(
        [{"role": "system", "content": fila["system"]}, {"role": "user", "content": fila["user"]}],
        tokenize=False, add_generation_prompt=True, enable_thinking=False,
    )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("datos", type=Path)
    p.add_argument("--nombre", default="completo", help="subcarpeta de datos/procesados/lora-router/")
    p.add_argument("--epocas", type=float, default=2, help="2 del plan; la prueba de humo usa 1")
    p.add_argument("--base", default=BASE, help="modelo de Hugging Face; el paso 2b de papers usa también Qwen/Qwen3-0.6B")
    a = p.parse_args()
    salida = Path("datos/procesados/lora-router") / a.nombre
    salida.mkdir(parents=True, exist_ok=True)

    tok = AutoTokenizer.from_pretrained(a.base)
    filas = [json.loads(linea) for linea in a.datos.read_text(encoding="utf-8").splitlines() if linea.strip()]
    for i, f in enumerate(filas):
        if not all(isinstance(f.get(k), str) and f[k] for k in ("system", "user", "assistant")):
            raise ValueError(f"fila {i + 1}: faltan system, user o assistant")
        json.loads(f["assistant"])  # el asistente tiene que ser JSON
    ejemplos = [{"prompt": prompt(tok, f), "completion": f["assistant"] + FIN} for f in filas]
    largos = [len(tok(e["prompt"] + e["completion"]).input_ids) for e in ejemplos]
    if max(largos) > MAX_TOKENS:  # TRL truncaría sin aviso y se perdería justo la respuesta
        raise ValueError(f"un ejemplo tiene {max(largos)} tokens (máximo {MAX_TOKENS})")

    partes = Dataset.from_list(ejemplos).train_test_split(test_size=0.1, seed=SEMILLA)
    pasos_epoca = max(1, len(partes["train"]) // 16)  # lote efectivo 16
    cada = max(1, int(pasos_epoca * a.epocas) // 10)  # unas 10 evaluaciones en todo el entrenamiento

    modelo = AutoModelForCausalLM.from_pretrained(
        a.base, dtype=torch.bfloat16, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16,
        ),
    )
    lora = LoraConfig(
        r=16, lora_alpha=32, lora_dropout=0.05, bias="none", task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    cfg = SFTConfig(
        output_dir=str(salida / "checkpoints"), seed=SEMILLA, data_seed=SEMILLA,
        num_train_epochs=a.epocas, learning_rate=2e-4, lr_scheduler_type="linear", warmup_steps=0.03,
        per_device_train_batch_size=4, gradient_accumulation_steps=4, per_device_eval_batch_size=4,
        gradient_checkpointing=True, bf16=True, optim="paged_adamw_8bit",
        max_length=MAX_TOKENS, completion_only_loss=True,  # pérdida solo sobre la respuesta
        eval_strategy="steps", eval_steps=cada, save_strategy="steps", save_steps=cada, save_total_limit=2,
        load_best_model_at_end=True, metric_for_best_model="eval_loss", greater_is_better=False,
        logging_steps=1, report_to=[],
    )
    trainer = SFTTrainer(
        model=modelo, args=cfg, train_dataset=partes["train"], eval_dataset=partes["test"],
        processing_class=tok, peft_config=lora,
        callbacks=[EarlyStoppingCallback(early_stopping_patience=1)],  # corta si la validación sube una vez
    )
    # La máscara tiene que cubrir solo la respuesta y terminar en <|im_end|>
    fila0 = trainer.train_dataset[0]
    respuesta = [t for t in fila0["labels"] if t != -100]  # TRL ya pliega la máscara en labels
    assert tok.decode(respuesta).endswith(FIN), tok.decode(respuesta)[-80:]

    torch.cuda.reset_peak_memory_stats()
    t0 = time.perf_counter()
    trainer.train()
    segundos = time.perf_counter() - t0
    trainer.save_model(str(salida / "adaptador"))
    tok.save_pretrained(str(salida / "adaptador"))

    historia = trainer.state.log_history
    metricas = {
        "base": a.base, "datos": str(a.datos), "ejemplos": len(filas),
        "entrenamiento": len(partes["train"]), "validacion": len(partes["test"]),
        "tokens_max": max(largos), "tokens_medio": round(sum(largos) / len(largos)),
        "hiperparametros": {"r": 16, "alfa": 32, "dropout": 0.05, "lr": 2e-4, "epocas": a.epocas,
                            "lote_efectivo": 16, "cuantizacion": "nf4 doble", "semilla": SEMILLA,
                            "eval_cada_pasos": cada, "paciencia": 1},
        "pasos": trainer.state.global_step, "epocas_hechas": round(trainer.state.epoch or 0, 3),
        "corte_temprano": trainer.state.global_step < trainer.state.max_steps,
        "mejor_checkpoint": trainer.state.best_model_checkpoint, "mejor_eval_loss": trainer.state.best_metric,
        "perdida_entrenamiento": [(h["step"], h["loss"]) for h in historia if "loss" in h],
        "perdida_validacion": [(h["step"], h["eval_loss"]) for h in historia if "eval_loss" in h],
        "segundos_entrenamiento": round(segundos, 1),
        "vram_pico_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2),
        "vram_reservada_pico_gb": round(torch.cuda.max_memory_reserved() / 2**30, 2),
        "gpu": torch.cuda.get_device_name(0), "python": platform.python_version(),
        "versiones": {m: version(m) for m in ("torch", "transformers", "peft", "trl", "bitsandbytes",
                                               "accelerate", "datasets")},
    }
    (salida / "metricas.json").write_text(json.dumps(metricas, indent=2, ensure_ascii=False), encoding="utf-8")
    # Un ejemplo de validación: probar.py le pasa el mismo system/user a Ollama y compara
    ej = partes["test"][0]
    fila = next(x for x, e in zip(filas, ejemplos, strict=True) if e["prompt"] == ej["prompt"])
    (salida / "plantilla.json").write_text(json.dumps({
        "system": fila["system"], "user": fila["user"], "prompt_hf": ej["prompt"],
        "tokens_prompt_hf": len(tok(ej["prompt"]).input_ids),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in metricas.items() if not k.startswith("perdida")}, indent=2))


if __name__ == "__main__":
    main()
