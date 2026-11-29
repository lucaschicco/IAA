# LoRA del router

Ajuste de `Qwen/Qwen3-1.7B` con QLoRA en la GPU local (RTX 4060 Ti, 8 GB), exportado a GGUF Q4_K_M y servido
por Ollama como `qwen3-1.7b-lora-router`.

- Plan: `docs/evaluaciones/2026-11-29-plan-lora-router.md`, sección "El LoRA". Los hiperparámetros salen de ahí y
  no se ajustan mirando dev.
- Nada de esta carpeta cambia `src/`, el `Dockerfile` ni el `docker-compose.yml` de la raíz.

| Archivo | Qué hace |
|---|---|
| `docker-compose.lora.yml` | Servicio `lora` (perfil `lora`) con la GPU, el repo montado en `/repo` y el volumen `iaa_hf` para el modelo base |
| `entrenar/Dockerfile`, `entrenar/requirements.txt` | Imagen `iaa-lora:0.1`: PyTorch 2.14.1 con CUDA 13.0, las bibliotecas de entrenamiento y llama.cpp `b12849` (`convert_hf_to_gguf.py` y `llama-quantize`, en CPU) |
| `entrenar/entrenar.py` | QLoRA con los hiperparámetros del plan. Deja el adaptador, `metricas.json` y `plantilla.json` |
| `entrenar/fusionar.py` | Fusiona el adaptador con el modelo base en bf16 |
| `entrenar/exportar.sh` | Fusión → GGUF f16 → Q4_K_M → `ollama create` en `consorcio-ollama` |
| `entrenar/lora-router.Modelfile` | `FROM` y los parámetros del GGUF de unsloth del benchmark, sin TEMPLATE (ver "Plantilla") |
| `entrenar/probar.py` | Compara la plantilla de entrenamiento con la de Ollama y hace una llamada con `format` |
| `entrenar/humo.py` | Arma 50 ejemplos inventados para la prueba de humo |

Todo lo que se genera va a `datos/procesados/lora-router/<nombre>/`, que está ignorada por git: el adaptador, los
checkpoints, el modelo fusionado (3,3 GB), el GGUF y las métricas.

## Datos de entrenamiento

Es un JSONL con una fila por ejemplo: `{"system": str, "user": str, "assistant": str}`.

- **`system`:** el texto exacto que recibe Ollama en producción. Es el skill `router` de `skills/agente/SKILL.md`
  más el bloque `FORMATO DE SALIDA` que agrega `llm._estructurado_por_prompt`. `humo.py` lo captura de ese código
  sin llamar al modelo (`sistema_de_produccion()`).
- **`user`:** lo que devuelve `_entrada_router` de `src/consorcio/agente/grafo.py`.
- **`assistant`:** `SalidaRouter(...).model_dump_json()`. `entrenar.py` falla si no es JSON.

`entrenar.py` también falla si algún ejemplo pasa de 4096 tokens: TRL lo truncaría sin avisar y se perdería la
respuesta. Los de humo tienen unos 1450.

## Cómo correrlo

En Git Bash, desde la raíz del repo:

```bash
export MSYS_NO_PATHCONV=1
LORA="docker compose -p iaa -f experimentos/lora-router/docker-compose.lora.yml --profile lora"

$LORA build                                           # una vez, unos 3 minutos (la imagen pesa 10,8 GB)
# Ollama con la GPU, como en el benchmark; si ya está levantado así, no hace falta
docker compose -f docker-compose.yml -f experimentos/benchmark/docker-compose.gpu.yml --profile benchmark up -d ollama

# Entrenamiento completo: 2 épocas, en datos/procesados/lora-router/completo/
$LORA run --rm lora python experimentos/lora-router/entrenar/entrenar.py datos/procesados/lora-router/<datos>.jsonl
bash experimentos/lora-router/entrenar/exportar.sh                      # crea qwen3-1.7b-lora-router
docker compose -p iaa exec -T app python experimentos/lora-router/entrenar/probar.py
```

- Sale con código 1 si la plantilla no coincide, y con una excepción si el JSON no valida.
- `MODELO_OLLAMA=<otro>` cambia el nombre en `exportar.sh` y `probar.py`.
- La primera corrida baja `Qwen/Qwen3-1.7B` (4 GB) al volumen `iaa_hf`. Tardó 7 minutos sin `HF_TOKEN`.
- Prueba de humo:
  - `docker compose -p iaa exec -T app python experimentos/lora-router/entrenar/humo.py`;
  - después, los mismos tres comandos con `--nombre humo --epocas 1`, `exportar.sh humo` y `probar.py humo`.
- **Volver a exportar reemplaza el modelo `qwen3-1.7b-lora-router` en Ollama.** Hoy está el del humo: lo
  pisa la primera exportación del completo. Los demás modelos no se tocan.

## Hiperparámetros (fijos)

- **Cuantización:** QLoRA con el modelo base en 4 bits (nf4 con doble cuantización) y cómputo en bf16.
- **LoRA:**
  - rango 16, alfa 32, dropout 0,05;
  - sobre `q,k,v,o,gate,up,down_proj`.
- **Optimización:**
  - tasa de aprendizaje 2e-4, lineal, con un 3 % de calentamiento;
  - 2 épocas;
  - lote efectivo de 16 (4 × 4 de acumulación);
  - `paged_adamw_8bit` y gradient checkpointing.
- **Pérdida:** solo sobre la respuesta. Es un dataset prompt-completion de TRL con `completion_only_loss`. Antes
  de entrenar, un `assert` comprueba que los tokens con pérdida terminan en `<|im_end|>`.
- **Validación:**
  - 10 % interna (`train_test_split`, semilla 0);
  - se evalúa unas 10 veces en todo el entrenamiento;
  - con `EarlyStoppingCallback(patience=1)`, corta la primera vez que la pérdida de validación sube;
  - se queda con el mejor checkpoint (`load_best_model_at_end`).
- **Semilla:** 0 para todo (`seed`, `data_seed` y el split).

## Exportación: por qué este camino

`convert_hf_to_gguf.py` (f16) + `llama-quantize` Q4_K_M, los dos de llama.cpp `b12849`, y `ollama create` desde
el GGUF ya cuantizado.

- **Primero se probó la cuantización de Ollama** (convertir a f16 y hacer `ollama create --quantize q4_K_M`), para
  no compilar nada. Ollama 0.40.18 la rechaza: `create-time quantization is only supported for safetensors
  imports`.
- **Importar los safetensors directo en Ollama**, sin llama.cpp, también habría andado. Se descartó porque el plan
  pide llama.cpp y porque así el GGUF lleva el `tokenizer.chat_template` de HF tal cual (ver "Plantilla").
- **`llama-quantize` se compila solo para CPU** dentro de la imagen, unos 2 minutos.
- **El Q4_K_M no es idéntico al de unsloth:** unsloth calibra sus cuantizaciones con una matriz de importancia, y
  esta no. Si la comparación con el base tiene que aislar el efecto del LoRA, hay que exportar también el base por
  este mismo camino. Es `fusionar.py` sin el adaptador, y no está hecho.

## Plantilla

Es la causa más común de que un LoRA no rinda: que el texto que ve al entrenar no sea el de inferencia.

- **Al entrenar:**
  - `apply_chat_template([system, user], add_generation_prompt=True, enable_thinking=False)`;
  - termina en `<|im_start|>assistant\n<think>\n\n</think>\n\n`;
  - la respuesta es el JSON más `<|im_end|>`.
- **En Ollama:**
  - 0.40.18 no usa un TEMPLATE de Go para este modelo: arma el prompt con el Jinja que trae el GGUF
    (`ollama show` dice `template source: gguf_chat_template`);
  - con `think: false` le pasa `enable_thinking=false`;
  - un TEMPLATE en el Modelfile se ignora. Se probó con uno que siempre agregaba el bloque vacío, y sin `think`
    Ollama seguía sin ponerlo, así que se sacó.
- **Cómo se comprobó (`probar.py`):** con temperatura 0 se compara `/api/generate` con `raw: true` y el prompt de
  HF contra `/api/chat` con los mismos mensajes y `think: false`.
  - **Resultado:** HF 1371 tokens de entrada, raw 1371 y chat 1371, y la misma salida. Coincide.
  - **Control:** sin `think`, el chat cuenta 1367 tokens (4 menos, sin el bloque vacío), tanto en este modelo como
    en el base de unsloth. El chequeo detecta la diferencia. **El pedido tiene que llevar siempre `think: false`**,
    como hace `correr.py` con `qwen3-1.7b`.
  - El base de unsloth también da 1371 con `think: false`: en el benchmark recibió el mismo prompt.

## Prueba de humo (29/11/2026)

50 ejemplos inventados (consorcio y vecinos ficticios, meses de 2031, nada de `datos/`): 45 de entrenamiento y 5
de validación, 1 época. Prueba la tubería, no la calidad.

| Medida | Valor |
|---|---|
| Pasos | 3 (lote efectivo 16) |
| Pérdida de entrenamiento por paso | 0,70 → 1,01 → 0,58 |
| Pérdida de validación por paso | 0,60 → 0,14 → 0,093 |
| Tiempo de entrenamiento | 55,1 s (sin contar la carga del modelo) |
| VRAM pico | 2,96 GB asignada, 3,40 GB reservada (de 8 GB) |
| Exportación completa (`exportar.sh`) | 459 s. La mayor parte es escribir el f16 de 3,4 GB en el bind mount de Windows |
| GGUF Q4_K_M | 1.107.408.736 B (1050 MiB, 5,12 bits por peso). El de unsloth pesa 1,1 GB |
| `/api/chat` con `format` y `think: false` | 3,4 s con la carga del modelo. Salida `{"intencion": "fuera_de_alcance", "pregunta_reescrita": "Hola", "titulo": null, "unidad": null}`, válida para `SalidaRouter`. Razonamiento: 0 caracteres |

Versiones: torch 2.14.1+cu130, transformers 5.22.2, peft 0.21.3, trl 1.18.2, bitsandbytes 0.50.2,
accelerate 1.16.0, datasets 5.2.0, Python 3.12.3. Las de cada corrida quedan en `metricas.json`.

## Detalles que costaron una corrida

- **La imagen base de PyTorch marca su Python como del sistema** (PEP 668). Se instala con
  `--break-system-packages`, porque el contenedor es descartable.
- **transformers 5 sacó `warmup_ratio`.** Ahora `warmup_steps` acepta una fracción menor que 1.
- **TRL 1.18 pliega `completion_mask` en `labels`** y saca la columna. El `assert` de la máscara mira
  `labels != -100`.
