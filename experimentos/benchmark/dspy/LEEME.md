# Optimización de prompts con DSPy (corrida B del plan)

Plan: `docs/evaluaciones/2026-11-28-plan-benchmark-modelos.md`, sección "Optimización con DSPy". Compara, por
nodo y modelo, la base (instrucciones del skill sin demos) contra `BootstrapFewShot(max_bootstrapped_demos=4)`
y contra `MIPROv2(auto="light")`. Sonnet 5.5 es el maestro, propone las instrucciones de MIPRO y juzga.

| Archivo | Qué hace |
|---|---|
| `comun.py` | Firmas (`entrada: str -> salida: SalidaRouter / RespuestaRedactada`, con el texto del skill), modelos, datos, métricas y cuenta de USD |
| `optimizar.py` | Corre las etapas y suma su bloque a `resultados.json` |
| `nodo.py` | `cargar(ruta) -> llamar(usuario) -> objeto pydantic`, con `usuario` igual al de `invocar_estructurado` |
| `test_humo.py` | Humo de `nodo.cargar` con el router |
| `programas/` | Programas del router (datos sintéticos) |

Los programas, las entradas y los logs de `redactar` llevan texto de documentos reales: van a
`datos/procesados/benchmark/dspy/` (ignorada por git). El caché de dspy queda en `/tmp/dspy-cache` del contenedor (en el bind mount de Windows SQLite perdía escrituras).

## Entorno

dspy en un venv del contenedor `app`, para no tocar la app (la imagen de producción no cambia):

```bash
MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T app sh -c \
  "python -m venv --system-site-packages /tmp/dspy && /tmp/dspy/bin/pip install 'dspy[litellm,optuna]==3.5.0' litellm==1.111.1"
```

`/tmp` se pierde si se recrea el contenedor. La clave va por `-e ANTHROPIC_API_KEY` tomada del `.env` del repo:
`export ANTHROPIC_API_KEY=$(grep '^ANTHROPIC_API_KEY=' .env | cut -d= -f2-)` antes del `exec`.

## Correr

```bash
MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T -e ANTHROPIC_API_KEY app \
  /tmp/dspy/bin/python experimentos/benchmark/dspy/optimizar.py --nodo router --modelo haiku
# --nodo redactar; --etapas base,bootstrap,mipro (por defecto las tres); --tope USD (6 por defecto); --hilos 4
MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T -e ANTHROPIC_API_KEY app \
  /tmp/dspy/bin/python experimentos/benchmark/dspy/test_humo.py
```

**Modelo local:** `--modelo qwen3-1.7b | qwen3-0.6b | lfm2-700m | lfm2-350m | gemma3-270m` (los nombres de
`correr.py`). Necesita el servicio `ollama` con el modelo bajado y la clave igual (Sonnet sigue de maestro y
juez). Va por litellm a `/api/chat` con `temperature 0`, `num_ctx 16384`, `num_thread 4` y, en Qwen3,
`think: false` (comprobado contra un servidor falso). `OLLAMA_BASE` cambia la URL. Con `--hilos 1` las
llamadas no se pelean por la CPU; para medir latencia, mejor `correr.py` con el programa cargado por `nodo.py`.

## Decisiones

- **Adaptador JSON** (`dspy.JSONAdapter`): una llamada por predicción, como producción. El de dspy 3.5 prueba XML,
  falla con los booleanos vacíos y repite en JSON (dos llamadas). Con Anthropic va como salida estructurada nativa;
  con Ollama como `format: "json"` (modo JSON, sin schema: el schema va en el prompt que arma dspy).
- **Sin `temperature`** en Anthropic: los modelos 5.5 la rechazan con HTTP 400. Producción tampoco la manda.
- **Sin demos etiquetadas** (`max_labeled_demos=0`): los sintéticos del router no traen la salida completa.
  Solo entran demos que generó Sonnet y pasaron la métrica.
- **Router:** entrena con `sin_chat/router/datos_sinteticos.csv` (260). Valida con las 18 de dev de
  `mensajes_agente.csv`, **sin historial**: la columna `conversacion` se ignora. Test no se lee.
  MIPRO separa su propio valset de los sintéticos (80 %).
- **Redactar:** 18 entradas reales, 3 folds intercalados por id (12 para entrenar y 6 para validar). MIPRO usa
  los 12 de entrenamiento también como valset. La métrica es 0,5 × `verificar_respuesta` + 0,5 × [juez
  `coincide_referencia` >= 4]. Las páginas completas no están en la entrada: las fuentes son el bloque de
  citas con sus encabezados (documento, título, fecha, página). Es más estricto que producción.
- **Juez:** `juez.md` con Sonnet 5.5, por dspy (queda en el caché). Sin `ge/le` en el schema, porque la salida
  estructurada de Anthropic no acepta `minimum/maximum`; el rango se valida después con `Juicio`.
- **Costos:** de los tokens del historial de cada LM con los precios por millón de `comun.PRECIOS`. Las
  llamadas que salen del caché no cuentan. El tope se revisa entre etapas y folds, no dentro de MIPRO.
- **Ruido:** sin `temperature`, ni Haiku ni el juez son deterministas. El mismo programa base dio 0,58 y 0,67 en el fold 0
  en dos corridas. Con 6 ejemplos por fold, una respuesta mueve la métrica 0,08 o 0,17. Las diferencias
  de redactar están dentro de ese ruido.
- **Gasto por corrida:** `datos/procesados/benchmark/dspy/gasto.jsonl` suma una línea por corrida, también
  por las que se caen.
