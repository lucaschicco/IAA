# Qwen3 1.7B con LoRA y router híbrido: dev (29/11/2026)

Plan fijado antes de generar datos y entrenar: `2026-11-29-plan-lora-router.md`. Acá están los resultados en dev
y los finalistas fijados **antes de abrir test**. Test espera la revisión del grupo del set v2
(`2026-11-29-revision-router-v2.md`).

## Qué se hizo

| Paso | Resultado | Costo |
|---|---|---|
| Mensajes sintéticos (Sonnet 5.5, API de lotes) | 1.999, y 1.895 sin duplicados exactos | US$ 1,30 |
| Etiquetas con el skill del router de producción (destilación) | 1.893 válidos; 51 discrepan de la intención buscada (19 derivar → reclamo) | US$ 1,68 |
| Filtro contra la evaluación (coseno e5 ≥ 0,9 con `mensajes_router_v2.csv` y `mensajes_agente.csv`) | quedan 1.263, entre 153 y 278 por intención | — |
| Clasificador e5 reentrenado (regresión logística, C por validación cruzada) | C = 30, CV 0,909 | — |
| QLoRA sobre `Qwen/Qwen3-1.7B` (RTX 4060 Ti) | 2 épocas, 43 min, 3,3 GB de VRAM; pérdida de validación 0,305 → 0,195 | — |
| Exportación: fusión → GGUF Q4_K_M (llama.cpp) → Ollama `qwen3-1.7b-lora-router` | — | — |
| Corridas en dev de Haiku y los dos híbridos | — | menos de US$ 0,05 |

El system del entrenamiento es el de producción con Ollama: el skill del router más el bloque "FORMATO DE SALIDA"
que agrega `llm._estructurado_por_prompt` (`entrenar/humo.py` lo captura y comprueba que la plantilla da los mismos
tokens en Hugging Face y en Ollama).

## Resultados en dev (40 mensajes del set v2)

Puntuados con las etiquetas que quedaron después de la revisión del grupo (29/11). La revisión pasó r36 (olor a gas)
de reclamo a derivar después de la corrida de dev: todos los routers lo mandaron a reclamo, como pide el skill, así
que todas las configuraciones perdieron 1 acierto de intención y de resultado, salvo el Qwen sin ajustar, que ya
fallaba. Las derivaciones no cambian (las dos etiquetas crean una solicitud). Los JSON por mensaje conservan la
puntuación original; la tabla la recalcula. Ni τ ni los finalistas cambian.

Todas las corridas pasan por `atender` entero (`correr.py --tarea router`, con `BENCH_MENSAJES=mensajes_router_v2.csv`).
Los locales corrieron en GPU; la latencia de la VM queda para la corrida D del benchmark.

| Configuración | Intención | Resultado | Deriva de más | Deriva de menos | Router inválido |
|---|---|---|---|---|---|
| Haiku 5.5 | **38** | **34** | 4 | 0 | 0 |
| Qwen3 1.7B forzado, sin ajustar | 29 | 25 | 7 | 5 | 0 |
| Qwen3 1.7B por prompt, sin ajustar | 26 | 18 | 9 | 6 | 3 |
| Qwen3 1.7B + LoRA, forzado | 34 | 28 | 10 | 0 | 3 |
| Qwen3 1.7B + LoRA, por prompt | 35 | 26 | 6 | 1 | 2 |
| e5 v2 solo (solo intención) | 37 | — | — | — | — |
| **Híbrido e5 → Haiku** (τ 0,55; e5 decide 15 de 40) | **38** | 33 | 5 | 0 | 0 |
| Híbrido e5 → LoRA forzado (τ 0,50; e5 decide 15) | 36 | 29 | 10 | 0 | 2 |

- **Qué aporta el LoRA:** el Qwen forzado pasa de 29 a 34 en intención y de 5 a 0 derivaciones de menos. No llega a
  Haiku: −10 puntos en intención y −15 en resultado.
- **Costo de Haiku en el router:** US$ 0,0146 los 40 mensajes solo, US$ 0,0096 en el híbrido (−34 %).
- **e5 reentrenado:** con los datos nuevos pasa de 14/18 (test viejo) a 37/40 en dev v2. Sigue siendo solo la
  intención: los campos de `SalidaRouter` los da el modelo de respaldo.
- **τ**, elegido con la regla del plan (el mayor ahorro sin perder más de 1 mensaje contra el respaldo solo),
  simulando sobre las corridas ya hechas (`clasificador.py hibrido`): 0,55 para Haiku (38 en la simulación, 14
  decididos por e5) y 0,50 para el LoRA (35, 15). La corrida real con τ fijo es la de la tabla.

### Fallas del LoRA

- **Router inválido (r1, r2, r37):** el modelo entra en bucle dentro de `unidad` ("5-D-123456789012…",
  "5-D (Cochera 16) o 5-D (Cochera 16)…") hasta el tope de 2.048 tokens. En los datos de entrenamiento `unidad` es
  corta (`8-C`, `14`) y aparece casi solo en expensas (1 de 153 en documentos), así que no viene de las etiquetas.
  Dos sospechas, sin probar: la cuantización Q4_K_M propia, que no está calibrada (la de unsloth que usa el Qwen base
  sí lo está), y la decodificación sin penalización de repetición. El Qwen base forzado no tiene ningún inválido.
- **Intención:** r4 (una pregunta sobre un hámster) → fuera de alcance; r25 (un agradecimiento) → derivar.
- **Resultado:** r12, r24 y r32 aciertan la intención pero la consulta deriva; Haiku las responde. Lo más probable
  es que la `pregunta_reescrita` del LoRA busque peor, pero no está confirmado.

## Después de los experimentos de papers: e5 → LoRA con imatrix (corrida real)

`2026-11-29-papers-router.md` encontró que el bucle en `unidad` venía de la cuantización: el mismo adaptador en
Q4_K_M **con imatrix** calibrada con ejemplos de entrenamiento (`qwen3-1.7b-lora-router-imat`) da 0 routers
inválidos y 37/32 solo. Con ese respaldo se corrió el híbrido de verdad en dev v2 (etiquetas de b6601e8, GPU):

| Configuración | Intención | Resultado | Deriva de más | Deriva de menos | Router inválido | e5 decide |
|---|---|---|---|---|---|---|
| Haiku 5.5 (referencia) | 38 | 34 | 4 | 0 | 0 | — |
| e5 → LoRA imatrix, simulado (papers) | 39 | 33 | — | — | — | 15 |
| **e5 → LoRA imatrix, τ 0,55 y τ 0,50 (real)** | **39** | **32** | 7 | 0 | 0 | 15 |

- Con este respaldo, la regla del plan da τ = 0,50 (`clasificador.py hibrido`: 37 sin perder nada contra el respaldo
  solo, 15 decididos). La simulación de papers usó 0,55. Se corrieron los dos y dan exactamente lo mismo: en las dos
  corridas e5 decide los mismos 15 mensajes.
- El real queda 1 abajo del simulado en resultado. Las 8 fallas: 7 de reglamento que aciertan la intención y
  terminan derivadas (r3, r4, r12, r22, r24, r30, r32; la búsqueda no encuentra con la `pregunta_reescrita` del
  LoRA), y r36, que todos los routers mandan a reclamo.
- **Con la regla, en dev:** intención 39 contra 38 de Haiku (1); resultado 32 contra 34, −5 puntos, justo en el
  límite (2); 0 derivaciones de menos (3); 0 % de formato inválido (4); la latencia de la VM falta (5). **Cumple de 1 a
  4**, pero el criterio 2 queda sin margen: un mensaje menos en test y no pasa. Deriva de más 7 veces contra 4 de
  Haiku, que la regla no penaliza.
- Es la única configuración 100 % local que cumple en dev. No cambia los finalistas fijados antes de abrir test; si
  se suma a test, lo decide el owner.

## Cuarta mirada a dev: `extraer` con el cross-encoder (30/11)

**Aviso de método:** dev v2 ya se usó cuatro veces para elegir (finalistas, cuantización, τ y esta). Lo que se mide
acá en dev está sesgado a favor y la única medida limpia va a ser test.

En la corrida anterior, 7 de las 8 fallas parecían venir de la reescritura. Con `BENCH_ENTRADAS` se vio que no:
en r12, r24 y r32 la búsqueda encuentra la sección y la consulta deriva porque `extraer` lo hace el mismo LoRA (en
la tarea router el harness usa el modelo de la configuración para toda la consulta), que devuelve 0 citas. Por eso
no se reentrenó la reescritura. Esta corrida pone el cross-encoder en `extraer` (ONNX, umbral −2,2, el de la
consulta), que es el flujo local que ya pasó en consulta. Sin entrenar nada.

| Configuración | Intención | Resultado | Deriva de más | Deriva de menos | Router inválido | p95 (GPU) |
|---|---|---|---|---|---|---|
| Haiku 5.5 | 38 | 34 | 4 | 0 | 0 | — |
| e5 → LoRA imatrix, `extraer` con el LoRA | 39 | 32 | 7 | 0 | 0 | — |
| **e5 → LoRA imatrix, `extraer` con el cross-encoder** | **39** | **33** | 6 | 0 | 0 | 0,47 s |

- Gana r32: el cross-encoder cita el acta y el LoRA redacta. En r3, r12 y r24 ninguna frase pasa el umbral de
  −2,2 y la consulta deriva. En r4 y r22 la búsqueda no encuentra nada con el mensaje tal cual (los decide e5, sin
  reescritura), y Haiku también los deriva.
- **Con la regla, en dev:** intención 39 contra 38 (1); resultado 33 contra 34, −2,5 puntos, con 1 mensaje de margen
  (2); 0 derivaciones de menos (3); 0 % de formato inválido (4); la latencia en la VM falta (5). Cumple de 1 a 4.
- **Finalista 100 % local fijado antes de test:** e5 (`clasificador-v2.joblib`, τ 0,50) → Qwen3 1.7B + LoRA en
  Q4_K_M con imatrix (`qwen3-1.7b-lora-router-imat`), con `extraer` por cross-encoder (umbral −2,2). Se suma a los
  finalistas de arriba; el resto no cambia. Si se corre test, lo decide el owner.

## Lectura con la regla de decisión (en dev; la que vale es la de test)

| Criterio | e5 → Haiku | LoRA forzado | e5 → LoRA |
|---|---|---|---|
| 1. Intención ≥ Haiku − 5 puntos | sí (38) | no (34: −10) | justo (36: −5) |
| 2. Resultado ≥ Haiku − 5 puntos | sí (33: −2,5) | no (28: −15) | no (29: −12,5) |
| 3. Derivaciones de menos ≤ Haiku (0) | sí | sí | sí |
| 4. Formato con fallas ≤ 2 % | sí (0) | no (7,5 %) | no (5 %) |
| 5. p95 ≤ 5 s en la VM | pendiente | pendiente | pendiente |

Solo el híbrido e5 → Haiku cumple en dev, y ahorra un tercio de las llamadas del router.

## Finalistas fijados antes de abrir test

Test (40 mensajes) se corre una vez por configuración, con `--test-final`, y nada de lo siguiente cambia después:

1. **Híbrido e5 → Haiku, τ = 0,55.** Candidato a reemplazar al router de hoy.
2. **Haiku solo**, la referencia.
3. **Qwen3 1.7B + LoRA forzado** e **híbrido e5 → LoRA forzado, τ = 0,50**, para el panorama de la versión 100 %
   local. En dev no cumplen la regla.
4. **Qwen3 1.7B forzado sin ajustar**, para medir lo que aporta el LoRA.
5. **e5 v2 solo**, solo la intención.

Clasificador `clasificador-v2.joblib`, adaptador y GGUF de `datos/procesados/lora-router/completo/`, tal como están
hoy.

## Pendiente

- Revisión del set v2 por el grupo → test.
- Opcional, solo en dev: exportar el Qwen base por el mismo camino (Q4_K_M propio) para separar el efecto del LoRA
  del de la cuantización, y probar si el bucle en `unidad` desaparece con un Q8 o con penalización de repetición.
- Latencia de los locales en la VM (corrida D del benchmark).

## Cómo reproducirlo

Ver `experimentos/lora-router/LEEME.md`. Los datos sintéticos, el clasificador y los modelos quedan en
`datos/procesados/lora-router/` (ignorada por git); los resultados por mensaje, en `docs/evaluaciones/lora-router/`.
