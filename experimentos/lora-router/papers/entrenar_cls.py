"""Paso 2b: Qwen3 con capa de clasificación (AutoModelForSequenceClassification, 6 intenciones) y QLoRA, con los
mismos hiperparámetros que el LoRA generativo (r 16, alfa 32, lr 2e-4, 2 épocas, lote 16, nf4, validación 10 %,
mejor checkpoint por validación). Sin el corte temprano con paciencia 1 del generativo: con la cabeza nueva la
pérdida de validación arranca ruidosa y cortaba en el paso 22 de 118 con 26 % de exactitud interna (0,6B, v3), así que
corre las 2 épocas y se queda con el mejor checkpoint. Se decidió mirando la validación interna, no dev. La entrada es el `user` de producción (historial y mensaje): el system del router es constante y no
le da nada a un clasificador. Da solo la intención: compite con e5, no con el LoRA. En el contenedor `lora`:
    python experimentos/lora-router/papers/entrenar_cls.py <datos.jsonl> --base Qwen/Qwen3-0.6B --nombre cls-0.6b-v3
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import torch
from datasets import Dataset
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import (
    AutoModelForSequenceClassification,
    AutoTokenizer,
    BitsAndBytesConfig,
    DataCollatorWithPadding,
    Trainer,
    TrainingArguments,
)

INTENCIONES = ["reglamento", "expensas", "documentos", "reclamo", "derivar", "fuera_de_alcance"]
SEMILLA = 0


def cargar(base: str, adaptador: str | None = None):
    tok = AutoTokenizer.from_pretrained(base)
    modelo = AutoModelForSequenceClassification.from_pretrained(
        base, num_labels=len(INTENCIONES), dtype=torch.bfloat16, device_map={"": 0},
        id2label=dict(enumerate(INTENCIONES)), label2id={x: i for i, x in enumerate(INTENCIONES)},
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16))
    modelo.config.pad_token_id = tok.pad_token_id
    if adaptador:
        from peft import PeftModel

        modelo = PeftModel.from_pretrained(modelo, adaptador)
    return tok, modelo


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("datos", type=Path)
    p.add_argument("--base", required=True)
    p.add_argument("--nombre", required=True)
    a = p.parse_args()
    salida = Path("datos/procesados/lora-router/papers") / a.nombre
    filas = [json.loads(x) for x in a.datos.read_text(encoding="utf-8").splitlines() if x.strip()]
    tok, modelo = cargar(a.base)
    modelo = prepare_model_for_kbit_training(modelo, use_gradient_checkpointing=True)
    modelo = get_peft_model(modelo, LoraConfig(
        r=16, lora_alpha=32, lora_dropout=0.05, bias="none", task_type="SEQ_CLS",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    datos = Dataset.from_list([{"text": f["user"], "label": INTENCIONES.index(f["intencion"])} for f in filas])
    datos = datos.map(lambda b: tok(b["text"], truncation=True, max_length=2048), batched=True, remove_columns=["text"])
    partes = datos.train_test_split(test_size=0.1, seed=SEMILLA)
    cada = max(1, int(len(partes["train"]) // 16 * 2) // 10)
    args = TrainingArguments(
        output_dir=str(salida / "checkpoints"), seed=SEMILLA, data_seed=SEMILLA, num_train_epochs=2,
        learning_rate=2e-4, lr_scheduler_type="linear", warmup_steps=0.03, per_device_train_batch_size=4,
        gradient_accumulation_steps=4, per_device_eval_batch_size=8, bf16=True, optim="paged_adamw_8bit",
        eval_strategy="steps", eval_steps=cada, save_strategy="steps", save_steps=cada, save_total_limit=2,
        load_best_model_at_end=True, metric_for_best_model="eval_loss", greater_is_better=False,
        logging_steps=5, report_to=[])
    trainer = Trainer(model=modelo, args=args, train_dataset=partes["train"], eval_dataset=partes["test"],
                      data_collator=DataCollatorWithPadding(tok),
                      compute_metrics=lambda e: {"exactitud": float((np.argmax(e.predictions, -1) == e.label_ids).mean())})
    t0 = time.perf_counter()
    trainer.train()
    trainer.save_model(str(salida / "adaptador"))
    metricas = {"base": a.base, "datos": str(a.datos), "ejemplos": len(filas), "pasos": trainer.state.global_step,
                "mejor_eval_loss": trainer.state.best_metric, "segundos_entrenamiento": round(time.perf_counter() - t0, 1),
                "validacion": trainer.evaluate(), "vram_pico_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2)}
    (salida / "metricas.json").write_text(json.dumps(metricas, indent=1), encoding="utf-8")
    print(json.dumps(metricas, indent=1))


if __name__ == "__main__":
    main()
