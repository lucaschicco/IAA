#!/usr/bin/env bash
# Corrida A del plan (base, dev): todas las configuraciones, de a una, salteando las que ya tienen JSON.
# Desde la raíz del repo, en el host: bash experimentos/benchmark/cola_base.sh
set -u
set -a; . <(grep -E '^ANTHROPIC_API_KEY=' .env | tr -d '\r'); set +a
correr() {  # config variante tarea extraer
  local sufijo=$2; [ "$4" = reranker ] && sufijo="$2-reranker"
  [ -f "docs/evaluaciones/benchmark/$1-$sufijo-$3-dev.json" ] && { echo "ya está: $1 $sufijo $3"; return; }
  echo "$(date +%H:%M) $1 $sufijo $3"
  MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T -e ANTHROPIC_API_KEY -e BENCH_RERANKER_ONNX=1 -e BENCH_UMBRAL=-2.2 app \
    python experimentos/benchmark/correr.py --config "$1" --variante "$2" --tarea "$3" --extraer "$4" 2>&1 | grep -v MLflow | tail -2
}
LOCALES="lfm2-350m gemma3-270m lfm2-700m qwen3-0.6b qwen3-1.7b"
# Primero lo rápido: Haiku, la vía con reranker y el router
correr haiku prompt consulta llm
correr haiku prompt router llm
for m in $LOCALES; do for v in forzada prompt; do correr "$m" "$v" consulta reranker; done; done
for m in $LOCALES; do for v in forzada prompt; do correr "$m" "$v" router llm; done; done
# Después lo lento: extraer con el modelo de chat (unos 3.400 tokens de entrada por pregunta)
for m in $LOCALES; do for v in forzada prompt; do correr "$m" "$v" consulta llm; done; done
echo "$(date +%H:%M) listo"
