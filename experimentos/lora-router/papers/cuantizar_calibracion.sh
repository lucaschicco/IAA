#!/usr/bin/env bash
# Control de la imatrix (paso 1b'): el mismo adaptador en Q4_K_M con imatrix de otras dos muestras de 64 sintéticos de
# entrenamiento (semillas 1 y 2) y con una de texto genérico en español (Wikipedia, del mismo largo).
# Necesita Ollama con la GPU levantado.
#   bash experimentos/lora-router/papers/cuantizar_calibracion.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
export MSYS_NO_PATHCONV=1
D=datos/procesados/lora-router/papers/calibracion
mkdir -p "$D"
RUN="docker run --rm -v $(pwd -W 2>/dev/null || pwd):/repo -w /repo iaa-lora:0.1"

$RUN python /opt/llama.cpp/convert_hf_to_gguf.py datos/procesados/lora-router/completo/fusionado --outtype f16 --outfile $D/lora-f16.gguf
for s in 0 1 2; do $RUN python experimentos/lora-router/papers/calibracion.py $D/dominio-$s.txt $s; done
# Control: el mismo largo en caracteres que la muestra de la semilla 0, de artículos de Wikipedia en español sin
# relación con consorcios (Gutenberg estaba caído el 30/11). Queda en datos/procesados, ignorada por git.
python experimentos/lora-router/papers/generico.py $D/dominio-0.txt $D/generico.txt
for v in dominio-1 dominio-2 generico; do
  $RUN llama-imatrix -m $D/lora-f16.gguf -f $D/$v.txt -o $D/$v.imatrix -c 512 -t 14
  $RUN llama-quantize --imatrix $D/$v.imatrix $D/lora-f16.gguf $D/lora-imat-$v.gguf Q4_K_M
done
rm $D/lora-f16.gguf

trap 'docker exec consorcio-ollama rm -f /tmp/lora-router.gguf /tmp/lora-router.Modelfile' EXIT
docker cp experimentos/lora-router/entrenar/lora-router.Modelfile consorcio-ollama:/tmp/lora-router.Modelfile
for v in dominio-1 dominio-2 generico; do
  docker cp "$D/lora-imat-$v.gguf" consorcio-ollama:/tmp/lora-router.gguf
  docker exec consorcio-ollama ollama create "qwen3-1.7b-lora-router-imat-$v" -f /tmp/lora-router.Modelfile
done
ls -l $D/*.gguf
