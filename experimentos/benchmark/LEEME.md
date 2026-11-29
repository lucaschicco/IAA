# Benchmark de modelos

Compara Claude Haiku 5.5 con modelos chicos locales en la consulta y el router.

- Plan: `docs/evaluaciones/2026-11-28-plan-benchmark-modelos.md`.
- Resultados: `docs/evaluaciones/2026-11-29-benchmark-modelos.md`.

Nada de esta carpeta cambia `src/`: las llamadas al modelo se interceptan solo dentro del proceso del
experimento.

| Archivo | Qué hace |
|---|---|
| `correr.py` | Corre una configuración: modelo × variante (`prompt` o `forzada`) × tarea (`consulta` o `router`) × partición, con `--extraer llm` o `--extraer reranker`. Deja un JSON en `docs/evaluaciones/benchmark/` |
| `cola_base.sh` | La corrida A: todas las configuraciones de a una, salteando las que ya tienen JSON |
| `cola_gpu.sh` y `docker-compose.gpu.yml` | Dev otra vez y test con Ollama en la GPU. Los locales quedan en `benchmark/gpu/`; Haiku, en `benchmark/` |
| `reranker.py` | `extraer` sin modelo de chat: un cross-encoder elige frases literales. Con `BENCH_RERANKER_ONNX=1` usa la versión ONNX int8 de `sin_chat/onnx/`, y el umbral sale de `BENCH_UMBRAL` (−2,2, ajustado en dev) |
| `juez.py` y `juez.md` | Juez Sonnet a ciegas, con rúbrica de 1 a 5. Con `--muestra-manual 25` deja además la planilla para puntuar a mano |
| `analizar.py` | KPIs, IC por bootstrap, McNemar contra Haiku, costo, punto de equilibrio y gráficos. Corre en el host con matplotlib. `--particion test --hardware gpu` lee los locales de `benchmark/gpu/` |
| `sin_chat/router/` | Clasificador del router (e5-small + LogisticRegression), con datos sintéticos. Ver su `LEEME.md` |
| `sin_chat/onnx/` | Exportación y medición en ONNX int8 de los dos encoders. Ver su `LEEME.md` |
| `dspy/` | La corrida B, optimización con DSPy. Ver su `LEEME.md` |
| `modelfiles/` | Modelfiles de lfm3-1.7b y mnn-pocket, que salieron de la lista. Quedan como referencia de cómo importar un GGUF |

## Cómo correrlo

```bash
docker compose --profile benchmark up -d ollama      # Ollama solo CPU: OLLAMA_CPUS=4, OLLAMA_MEMORIA=8g
docker exec consorcio-ollama ollama pull hf.co/unsloth/Qwen3-1.7B-GGUF:Q4_K_M   # y el resto de CONFIGS
docker compose -p iaa exec app pip install onnxruntime==1.32.0 tokenizers==0.23.3   # para el reranker ONNX
make sembrar-demo                                    # el router corre sobre los consorcios demo

# Una configuración (prueba de humo con --limite 2: va a benchmark/humo/)
MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T -e ANTHROPIC_API_KEY -e BENCH_RERANKER_ONNX=1 -e BENCH_UMBRAL=-2.2 \
  app python experimentos/benchmark/correr.py --config qwen3-1.7b --variante forzada --tarea consulta --extraer reranker

bash experimentos/benchmark/cola_base.sh             # toda la corrida A, en el host
python experimentos/benchmark/analizar.py --usd-hora 0.10

# Calidad en GPU (dev y test). La latencia se mide sin el archivo gpu, en CPU
docker compose -f docker-compose.yml -f experimentos/benchmark/docker-compose.gpu.yml --profile benchmark up -d ollama
bash experimentos/benchmark/cola_gpu.sh
docker compose -p iaa exec app pip install scikit-learn==1.9.1 joblib   # para el clasificador del router
MSYS_NO_PATHCONV=1 docker exec consorcio-app python experimentos/benchmark/sin_chat/router/evaluar_onnx.py test --test-final
python experimentos/benchmark/analizar.py --particion test --hardware gpu
```

- `ANTHROPIC_API_KEY` se pasa desde el `.env` con `-e`. Si el `.env` cambió después de levantar `app`, la
  variable del contenedor queda vieja.
- La partición test no corre sin `--test-final`: se corre una vez por configuración, al final.
- Los modelos de Ollama se fijan con `num_thread` igual a los núcleos del límite. Si no, llama.cpp lanza 8
  hilos que se pelean por 4 CPUs y todo es 4 a 5 veces más lento.
- **No editar `correr.py` con una cola corriendo:** cada corrida lo vuelve a leer.
- Con `BENCH_ENTRADAS=<archivo>.jsonl`, cada entrada y su salida se guardan en `datos/procesados/benchmark/`,
  que está ignorada por git. Son los ejemplos para DSPy y tienen texto de documentos reales.
- Los JSON de resultados citan actas. Antes de commitearlos se tapan los nombres de personas con `[nombre]`; los
  originales quedan en `datos/procesados/benchmark/originales/`. El juez tiene que leer los originales.
