#!/usr/bin/env bash
# Corridas de calidad con Ollama en GPU (docker-compose.gpu.yml): dev otra vez para los locales y test una vez por
# configuración. Los locales quedan en benchmark/gpu/; Haiku en benchmark/, porque no depende del hardware.
# Desde la raíz del repo, en el host: bash experimentos/benchmark/cola_gpu.sh
set -u
set -a; . <(grep -E '^ANTHROPIC_API_KEY=' .env | tr -d '\r'); set +a
B=docs/evaluaciones/benchmark
correr() {  # config variante tarea extraer particion
  local sufijo=$2 dir=$B/gpu; [ "$4" = reranker ] && sufijo="$2-reranker"; [ "$1" = haiku ] && dir=$B
  [ -f "$dir/$1-$sufijo-$3-$5.json" ] && { echo "ya está: $1 $sufijo $3 $5"; return; }
  local final=""; [ "$5" = test ] && final=--test-final
  echo "$(date +%H:%M) $1 $sufijo $3 $5"
  MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T -e ANTHROPIC_API_KEY -e BENCH_RERANKER_ONNX=1 -e BENCH_UMBRAL=-2.2 app \
    python experimentos/benchmark/correr.py --config "$1" --variante "$2" --tarea "$3" --extraer "$4" \
    --particion "$5" $final 2>&1 | grep -v MLflow | tail -2
}
docker exec consorcio-ollama ollama ps >/dev/null || exit 1
LOCALES="lfm2-350m gemma3-270m lfm2-700m qwen3-0.6b qwen3-1.7b"
for p in dev test; do
  if [ "$p" = test ]; then
    correr haiku prompt consulta llm test; correr haiku prompt consulta reranker test; correr haiku prompt router llm test
  fi
  for m in $LOCALES; do for v in forzada prompt; do
    correr "$m" "$v" consulta reranker "$p"; correr "$m" "$v" router llm "$p"; correr "$m" "$v" consulta llm "$p"
  done; done
done
echo "$(date +%H:%M) listo"
