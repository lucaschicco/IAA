# Latencia de la POC en una VM simulada

Mide la POC (router Claude Haiku 5.5, `extraer` con el cross-encoder ONNX y `redactar` con Qwen3 1.7B Q4_K_M en
Ollama) por la app completa (`atender`), en contenedores propios con límites de CPU y memoria. No toca
`consorcio-app` ni `consorcio-ollama`. Resultados e interpretación: `docs/evaluaciones/2026-11-30-latencia-vm.md`.

Por perfil (A = 4 CPU, `--cpuset-cpus 8-11`; B = 2 CPU, `8-9`; 6 GB para Ollama y 2 GB para la app):

```bash
# Ollama propio, sobre el volumen de modelos de siempre
docker run -d --name latencia-ollama-A --network iaa_default --cpuset-cpus 8-11 --memory 6g \
  -v iaa_ollama:/root/.ollama -e OLLAMA_NUM_PARALLEL=1 -e OLLAMA_CONTEXT_LENGTH=8192 -e OLLAMA_KEEP_ALIVE=-1 \
  ollama/ollama:0.40.18
# El mismo GGUF con tantos hilos como CPUs del perfil (sin esto Ollama ve las 16 del host y usa 8)
docker exec latencia-ollama-A sh -c "printf 'FROM hf.co/unsloth/Qwen3-1.7B-GGUF:Q4_K_M\nPARAMETER num_thread 4\n' > /tmp/M \
  && ollama create qwen3-1.7b-q4km-t4 -f /tmp/M"
docker restart latencia-ollama-A   # arranque en frío
# Imagen de la app con onnxruntime y tokenizers (la de iaa-app es anterior al commit que los agrega)
printf 'FROM iaa-app\nRUN pip install "onnxruntime>=1.32" "tokenizers>=0.23"\n' | docker build -t iaa-latencia -
```

Después, la app con las variables de la POC de `.env.example` como entorno del contenedor (sin editar `.env`):
`LLM_PROVIDER_ROUTER=anthropic`, `CONSULTA_EXTRAER=reranker`, `LLM_PROVIDER_REDACTAR=ollama`,
`LLM_MODEL_REDACTAR=qwen3-1.7b-q4km-t4`, `OLLAMA_SALIDA_FORZADA=true`, `OLLAMA_BASE_URL=http://latencia-ollama-A:11434/v1`,
`OMP_NUM_THREADS=4`, `RERANKER_DIR` apuntando a los modelos de `sin_chat/onnx/exportar.py`, `MLFLOW_TRACKING_URI=` y
`TOPE_USD_MENSUAL=0`, con `--cpuset-cpus 8-11 --memory 2g --network iaa_default`:

```bash
python experimentos/latencia-vm/medir.py A experimentos/latencia-vm/resultados-A.json
cat /sys/fs/cgroup/memory.peak                       # RAM pico de la app
docker exec latencia-ollama-A cat /sys/fs/cgroup/memory.peak   # y la de Ollama
```

Escribe turnos y mensajes en la base `consorcio` (origen `evaluacion`), como `make evaluar-agente`.
