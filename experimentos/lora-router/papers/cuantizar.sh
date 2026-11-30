#!/usr/bin/env bash
# Paso 1b: el mismo adaptador en Q4_K_M con imatrix del dominio y en Q8_0, y el Qwen base en Q4_K_M por el mismo
# camino que el LoRA (llama.cpp b12849, sin imatrix). El Q4_K_M sin imatrix del LoRA ya existe (qwen3-1.7b-lora-router).
#   FUSIONADO=<carpeta del modelo fusionado> bash experimentos/lora-router/papers/cuantizar.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
export MSYS_NO_PATHCONV=1
D=datos/procesados/lora-router/papers
mkdir -p "$D"
RUN="docker run --rm -v $(pwd -W 2>/dev/null || pwd):/repo -v iaa_hf:/hf -v ${FUSIONADO}:/fusionado:ro -w /repo iaa-lora:0.1"
BASE=$($RUN sh -c 'ls -d /hf/hub/models--Qwen--Qwen3-1.7B/snapshots/*')

$RUN python /opt/llama.cpp/convert_hf_to_gguf.py /fusionado --outtype f16 --outfile $D/lora-f16.gguf
$RUN python /opt/llama.cpp/convert_hf_to_gguf.py "$BASE" --outtype f16 --outfile $D/base-f16.gguf
$RUN python experimentos/lora-router/papers/calibracion.py $D/calibracion.txt
$RUN llama-imatrix -m $D/lora-f16.gguf -f $D/calibracion.txt -o $D/lora.imatrix -c 512 -t 14
$RUN llama-quantize --imatrix $D/lora.imatrix $D/lora-f16.gguf $D/lora-imat-q4_k_m.gguf Q4_K_M
$RUN llama-quantize $D/lora-f16.gguf $D/lora-q8_0.gguf Q8_0
$RUN llama-quantize $D/base-f16.gguf $D/base-q4_k_m.gguf Q4_K_M
rm $D/lora-f16.gguf $D/base-f16.gguf

trap 'docker exec consorcio-ollama rm -f /tmp/lora-router.gguf /tmp/lora-router.Modelfile' EXIT
docker cp experimentos/lora-router/entrenar/lora-router.Modelfile consorcio-ollama:/tmp/lora-router.Modelfile
for par in lora-imat-q4_k_m:qwen3-1.7b-lora-router-imat lora-q8_0:qwen3-1.7b-lora-router-q8 base-q4_k_m:qwen3-1.7b-base-propio; do
  docker cp "$D/${par%%:*}.gguf" consorcio-ollama:/tmp/lora-router.gguf
  docker exec consorcio-ollama ollama create "${par##*:}" -f /tmp/lora-router.Modelfile
done
ls -l $D/*.gguf
