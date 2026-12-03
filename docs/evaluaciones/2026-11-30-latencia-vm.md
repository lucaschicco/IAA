# Latencia de la POC en una VM simulada (30/11/2026)

**Pregunta:** ¿la POC (commit `50f06f3`: router Claude Haiku 5.5, `extraer` con el cross-encoder ONNX int8 y
`redactar` con Qwen3 1.7B Q4_K_M en Ollama, salida forzada) cumple la regla de latencia en una VM chica sin GPU?
La regla: consulta p95 ≤ 20 s y router p95 ≤ 5 s.

**Respuesta:** sí, en los dos perfiles y con margen. El peor caso es la consulta en 2 CPU, con un p95 de 10,5 s.
Pesa casi todo `redactar` (Qwen en CPU): el router tarda ~0,8 s (red a Haiku) y el reranker, ~0,5 s.

## Método

- **App completa:** `atender` por canal `cli`, origen `evaluacion`, con `experimentos/latencia-vm/medir.py`. No es
  el harness del benchmark. Cómo reproducirlo: `experimentos/latencia-vm/LEEME.md`. El detalle por turno está en
  `experimentos/latencia-vm/resultados-{A,B}.json`.
- **Sets (solo dev, una corrida por perfil):**
  - consulta: las 39 de dev de `preguntas_benchmark.csv`, como un propietario de `mercedes-274`, cada una en una
    conversación nueva;
  - router: los 40 de dev de `mensajes_router_v2.csv`, con sus usuarios demo y las conversaciones encadenadas.
- **Perfiles:** cada uno con contenedores propios (`latencia-ollama-*`, `latencia-app-*`). `consorcio-app` y
  `consorcio-ollama` no se tocaron.

  | Perfil | CPU (Ollama y app comparten el cpuset) | Memoria | Hilos de Qwen y del ONNX |
  |---|---|---|---|
  | A | 4: `--cpuset-cpus 8-11` | 6 GB Ollama + 2 GB app = 8 GB | 4 |
  | B | 2: `--cpuset-cpus 8-9` | 6 GB + 2 GB = 8 GB | 2 |

- **E-cores, no se pudo:** en Windows, los E-cores del i5-14400F son los procesadores lógicos 12–15 (EfficiencyClass 0,
  leído con `GetLogicalProcessorInformationEx`). Pero la VM de WSL2 de Docker Desktop expone 16 vCPU iguales, sin
  `cpu_atom`/`cpu_core`, y Hyper-V las reparte en cualquier núcleo físico. El cpuset limita la cantidad de CPUs,
  pero no elige el tipo de núcleo: buena parte del tiempo corre en P-cores. Por eso los números son **optimistas**
  frente a una vCPU de nube.
- **Hilos de Ollama:** dentro del cpuset, Ollama ve igual las 16 CPUs y arranca con `n_threads = 8`. Para que se
  comporte como en una VM de 4 o 2 vCPU, se usó un alias del mismo GGUF con `PARAMETER num_thread` igual a las CPUs
  del perfil (`qwen3-1.7b-q4km-t4`/`-t2`). Plantilla y parámetros, idénticos.
- **Ollama:** `OLLAMA_KEEP_ALIVE=-1`, `NUM_PARALLEL=1` y contexto de 8192.
- **Arranque en frío:** el primer turno de cada set, con Ollama recién reiniciado (modelo sin cargar) y el ONNX sin
  cargar. Va aparte. Ese mismo turno sirve de calentamiento.
- **RAM pico:** `memory.peak` del cgroup de cada contenedor.
- **Desglose:** los segundos de cada nodo con modelo salen del `Contador`; el reranker se mide envolviendo
  `reranker.extraer`. `total` es el turno entero, con Postgres, verificación y registro.

## Resultados

Segundos por turno, después del calentamiento. El desglose cuenta solo los turnos que pasaron por ese nodo: de las
39 consultas, 16 (A) y 18 (B) llegaron a `redactar`. El resto derivó o fue a expensas (SQL).

| Perfil | Set | n | p50 | p95 | máx | Regla | Router (Haiku) p50 / p95 | Reranker p50 / p95 | Redactar (Qwen) p50 / p95 / máx |
|---|---|---|---|---|---|---|---|---|---|
| A (4 CPU) | consulta | 39 | 2,2 | **8,2** | 9,5 | ≤ 20 ✅ | 0,79 / 1,05 | 0,52 / 1,86 | 3,9 / 8,3 / 8,3 |
| A (4 CPU) | router | 40 | 1,0 | **1,5** | 4,8 | ≤ 5 ✅ | 0,87 / 1,13 | 0,02 / 0,05 | 3,3 / 4,0 (n = 2) |
| B (2 CPU) | consulta | 39 | 2,7 | **10,5** | 13,7 | ≤ 20 ✅ | 0,78 / 1,13 | 0,70 / 2,04 | 4,9 / 12,3 / 12,3 |
| B (2 CPU) | router | 40 | 1,0 | **1,4** | 5,9 | ≤ 5 ✅ | 0,80 / 1,24 | 0,03 / 0,10 | 4,1 / 5,1 (n = 2) |

- **Consultas que llegan a redactar:** son el peor caso. En A, p50 5,4 s y p95 9,5 s; en B, p50 6,8 s y p95 13,7 s.
- **Arranque en frío** (primer turno de consulta):
  - A: 14,0 s en total, de los cuales 3,8 s son la carga del ONNX y 7,7 s la de Qwen;
  - B: 17,2 s en total, con 4,1 s del ONNX y 10,7 s de Qwen;
  - el primer mensaje que solo pasa por el router tarda 0,8–0,9 s.
- **RAM pico:** Ollama 2,53 GB y app 0,92 GB en los dos perfiles; unos 3,5 GB de los 8 GB.
- **Errores:** ninguno, en los 79 turnos de cada perfil.

### Tokens por llamada

| Nodo | Entrada media / p95 / máx | Salida media / p95 / máx |
|---|---|---|
| router (Haiku), set de consulta | 2259 / 2273 / 2276 | 126 / 194–217 / 226 |
| router (Haiku), set del router | 2284 / 2419 / 2631 | 135 / 207–213 / 288 |
| redactar (Qwen), set de consulta | 636–649 / 941 / 941 | 51–53 / 95–96 / 96 |

Velocidad de Qwen 1.7B Q4_K_M en CPU, p50 sobre las llamadas a `redactar` del set de consulta:

| Perfil | Prefill (tok/s) | Generación (tok/s) |
|---|---|---|
| A (4 CPU) | ~307 | ~25,3 |
| B (2 CPU) | ~236 | ~20,4 |

- **Prefill:** es `prompt_eval_count / prompt_eval_duration`. Ollama reusa el prefijo cacheado entre turnos, el
  prompt de sistema de `redactar`, y entonces la duración cubre menos tokens que los que informa. Por eso el p95 da
  1200–1800 tok/s, que no es real. Para estimar capacidad, usar el p50.
- **Tokens de Haiku:** son los `usage` de la respuesta, en el `Contador`.

## Lectura

- **Redactar manda.** La salida es corta (~50 tokens, ~2 s de generación), pero hay que hacer el prefill de 600 a
  950 tokens de citas. Las consultas lentas son las de citas largas: la 15 y la 38, en los dos perfiles.
- **Pasar de 4 a 2 CPU** sube el p95 de la consulta un 28 % (8,2 → 10,5 s). Queda lejos de 20 s.
- **El router no depende de la CPU:** es red a Haiku. Su p95 de turno (~1,4 s) queda muy por debajo de 5 s. Los
  máximos de 4,8–5,9 s son los dos mensajes del set del router que el modelo mandó a consulta y pasaron por `redactar`
  (r24, r32).
- **Arranque en frío:** está bien por debajo de 20 s, pero conviene precargar Qwen al levantar el servicio (un pedido
  vacío con `keep_alive: -1`) y el ONNX al importar la app.

## Límites

- **No son E-cores garantizados** (ver Método): en una vCPU de nube, que suele ser medio núcleo con SMT y a menor
  frecuencia, esperar más tiempo de `redactar`. Una estimación a ojo: entre 1,5 y 2 veces, que en B dejaría el p95
  de la consulta en 16–21 s, justo en el borde de la regla. Para confirmarlo hay que medir en la VM real.
- **Una sola corrida por perfil**, sin concurrencia: `NUM_PARALLEL=1`, un vecino por vez.
- **Identidad de la consulta:** `mercedes-274` no tiene usuarios. Para medir, la identidad se arma con el `usuario_id`
  de `demo-prop-palmeras` y `consorcio_id=mercedes-274`.
- **Sin calidad:** se registraron intención y resultado, pero no se puntuó la calidad. Eso está en el informe técnico de
  modelos.
- **Quedan datos en `consorcio`:** los turnos y mensajes de la corrida (origen `evaluacion`), y 8 solicitudes
  `pendiente` por perfil en los consorcios demo.
