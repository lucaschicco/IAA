# Tres pasos del router basados en papers (dev solamente)

Resultados y conclusiones: `docs/evaluaciones/2026-11-29-papers-router.md`. Nada de esto corre test: el set v2
espera la revisión del grupo. Nada cambia `src/`.

| Archivo | Paso | Qué hace | Dónde corre |
|---|---|---|---|
| `analizar.py formato` | 1a, 1c | JSON válido contra `SalidaRouter` y contenido correcto por separado, por set (real = `mensajes_agente.csv`, v2 = `mensajes_router_v2.csv`) | `consorcio-papers` |
| `cuantizar.sh`, `calibracion.py` | 1b | El mismo adaptador en Q4_K_M con imatrix del dominio y en Q8_0, y el Qwen base en Q4_K_M por el mismo camino | host (Docker) |
| `gramatica.py` | 1b | ¿La gramática de Ollama aplica `pattern`, `maxLength` y `enum` en `unidad`? | `consorcio-papers` |
| `analizar.py cp` | 1d | Clopper-Pearson del error de e5 entre los que decide (τ 0,55) y tamaño de dev necesario | `consorcio-papers` |
| `ddair.py` | 2a | Datos v3: saca los ejemplos más cerca del centroide e5 de otra intención (centroides solo de entrenamiento) | `consorcio-papers` |
| `prompts_eval.py` | 2b | Entradas de dev con el system y la entrada de producción, para evaluar fuera de `atender` | `consorcio-papers` |
| `entrenar_cls.py` | 2b | Qwen3 + capa de clasificación (6 intenciones) con QLoRA, mismos hiperparámetros que el generativo | `lora` |
| `evaluar_hf.py` | 2b | Predice dev con un adaptador, generativo o clasificador | `lora` |
| `cola_gpu.sh` | 2b | Los entrenamientos nuevos sobre v2 y sus evaluaciones; con `v3 <tipo> <base>`, el mejor de dev v2 sobre v3 | host (Docker) |
| `analizar.py hf` | 2b | Resume las predicciones de `evaluar_hf.py` | `consorcio-papers` |
| `analizar.py rescate` | 3 | Rescates y daños LoRA → Haiku y una regla ilustrativa | `consorcio-papers` |

`analizar.py prueba` y `ddair.py prueba` son las pruebas con assert.

## Contenedor `consorcio-papers`

`consorcio-app` monta el checkout principal en `/app`; para correr el código de otra rama sin tocarlo se usa un
contenedor aparte con la misma imagen (más onnxruntime y scikit-learn) y la rama montada:

```bash
docker commit consorcio-app iaa-app-papers:0.1
MSYS_NO_PATHCONV=1 docker run -d --name consorcio-papers --network iaa_default --env-file <ruta al .env> \
  -v "<ruta de la rama>:/app" -w /app iaa-app-papers:0.1 sleep infinity
```

Necesita, copiados del checkout principal (están ignorados por git): `experimentos/benchmark/sin_chat/onnx/modelos/e5-small`
y, en `datos/procesados/lora-router/`, los `.jsonl`, `clasificador-v2.joblib` y `completo/adaptador`.

## Cambios en archivos compartidos

- `experimentos/benchmark/correr.py`:
  - configuraciones `qwen3-1.7b-lora-imat`, `qwen3-1.7b-lora-q8` y `qwen3-1.7b-propio`;
  - `BENCH_UNIDAD_MAX=<n>` acota `unidad` en la gramática (variante `forzada-unidad<n>`);
  - `BENCH_LOGPROBS=1` guarda confianza, margen y entropía del token de intención y deja la corrida en `senales/`.
- `experimentos/lora-router/entrenar/entrenar.py`: `--base` para entrenar sobre `Qwen/Qwen3-0.6B`.
- `experimentos/lora-router/entrenar/Dockerfile`: compila también `llama-imatrix`.
