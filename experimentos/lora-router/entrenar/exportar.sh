#!/usr/bin/env bash
# Adaptador -> modelo fusionado -> GGUF f16 -> GGUF Q4_K_M (llama.cpp) -> modelo de Ollama.
#   bash experimentos/lora-router/entrenar/exportar.sh [nombre]     # nombre: subcarpeta, por defecto "completo"
set -euo pipefail
trap 'docker exec consorcio-ollama rm -f /tmp/lora-router.gguf /tmp/lora-router.Modelfile' EXIT  # no dejar 1 GB en el contenedor
cd "$(dirname "$0")/../../.."
export MSYS_NO_PATHCONV=1
NOMBRE=${1:-completo}
D=datos/procesados/lora-router/$NOMBRE
MODELO=${MODELO_OLLAMA:-qwen3-1.7b-lora-router}
LORA="docker compose -p iaa -f experimentos/lora-router/docker-compose.lora.yml --profile lora run --rm lora"

$LORA python experimentos/lora-router/entrenar/fusionar.py "$NOMBRE"
$LORA python /opt/llama.cpp/convert_hf_to_gguf.py "$D/fusionado" --outtype f16 --outfile "$D/$MODELO-f16.gguf"
$LORA llama-quantize "$D/$MODELO-f16.gguf" "$D/$MODELO-q4_k_m.gguf" Q4_K_M
rm "$D/$MODELO-f16.gguf"

docker cp "$D/$MODELO-q4_k_m.gguf" consorcio-ollama:/tmp/lora-router.gguf
docker cp experimentos/lora-router/entrenar/lora-router.Modelfile consorcio-ollama:/tmp/lora-router.Modelfile
docker exec consorcio-ollama ollama create "$MODELO" -f /tmp/lora-router.Modelfile
docker exec consorcio-ollama ollama list | grep -E "NAME|$MODELO"
