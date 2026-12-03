#!/usr/bin/env bash
# Paso 2b con los datos v2 (los mismos del LoRA 1.7B generativo, que ya existe y no se reentrena) y la evaluación en
# dev. Después, `v3 <tipo> <base>` reentrena con los datos v3 de DDAIR solo la configuración que mejor salió en dev v2.
#   bash experimentos/lora-router/papers/cola_gpu.sh
#   bash experimentos/lora-router/papers/cola_gpu.sh v3 cls Qwen/Qwen3-1.7B
set -euo pipefail
cd "$(dirname "$0")/../../.."
export MSYS_NO_PATHCONV=1
LORA="docker compose -p iaa -f experimentos/lora-router/docker-compose.lora.yml --profile lora run --rm lora"
P=experimentos/lora-router/papers
A=datos/procesados/lora-router/papers
D=datos/procesados/lora-router

entrenar() {  # tipo base version
  local n="$1-$(basename "$2" | sed 's/Qwen3-//; s/B$/b/')-$3" datos=$D/entrenamiento-produccion.jsonl
  [ "$3" = v3 ] && datos=$D/entrenamiento-produccion-v3.jsonl
  if [ "$1" = cls ]; then $LORA python $P/entrenar_cls.py $datos --base "$2" --nombre "$n"
  else $LORA python experimentos/lora-router/entrenar/entrenar.py $datos --base "$2" --nombre "papers/$n"; fi
  $LORA python $P/evaluar_hf.py "$1" "$2" "$A/$n/adaptador" "$n"
}

if [ "${1:-}" = v3 ]; then entrenar "$2" "$3" v3; exit; fi
$LORA python $P/evaluar_hf.py gen Qwen/Qwen3-1.7B $D/completo/adaptador gen-1.7b-v2   # la línea base, ya entrenada
entrenar cls Qwen/Qwen3-1.7B v2
entrenar cls Qwen/Qwen3-0.6B v2
entrenar gen Qwen/Qwen3-0.6B v2
