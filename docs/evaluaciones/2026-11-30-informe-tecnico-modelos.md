# Informe técnico: modelos de la versión de prueba del 3/12 (borrador, 30/11/2026)

Resume y justifica qué modelo hace cada tarea en la versión de prueba. Todas las cifras salen de:

- `2026-11-28-plan-benchmark-modelos.md` y `2026-11-29-benchmark-modelos.md`;
- `2026-11-29-plan-lora-router.md` y `2026-11-29-lora-router.md`;
- `2026-11-29-papers-router.md`;
- `docs/bitacora.md`.

Lo que todavía no se midió está marcado con **[PENDIENTE]**.

## 1. Resumen

- **Extracción de citas (`extraer`):** un cross-encoder de 118M (mmarco-mMiniLMv2-L12, ONNX int8, umbral −2,2). Con
  él, los modelos chicos pasan de no responder nada a competir con Haiku, y las citas son literales por construcción.
- **Consulta (`redactar`):** Qwen3 1.7B Q4_K_M con salida forzada, después del cross-encoder. En test acierta 15 de
  39 contra 16 de Haiku (McNemar p = 1,0) y contesta 2 preguntas que debía derivar, contra 3 de Haiku. Cumple la
  regla, salvo la latencia en la VM, que falta medir.
- **Router:** el híbrido e5 → Qwen3 1.7B + LoRA (Q4_K_M con imatrix), con `extraer` por cross-encoder. Es la única
  configuración 100 % local que cumple en dev los criterios 1 a 4 (39/33 contra 38/34 de Haiku), pero test no se
  corrió. Si no cumple en test, el router queda con e5 → Haiku o con Haiku solo.

## 2. Tareas y regla de decisión

| Tarea | Qué hace el modelo | Set |
|---|---|---|
| Consulta | `extraer` (hasta 3 citas textuales) y `redactar` (la respuesta, a partir de las citas verificadas) | `preguntas_benchmark.csv`, dev 39 y test 39 |
| Router | Una llamada `SalidaRouter`: intención más los campos (pregunta reescrita, período, unidad, título y detalle) | `mensajes_agente.csv` (dev y test, 18 cada uno) y `mensajes_router_v2.csv` (dev y test, 40 cada uno) |

La referencia es Claude Haiku 5.5, que es lo que se usa hoy. La regla se fijó antes de ver resultados. Un modelo
local reemplaza a Haiku en una tarea si cumple todo esto **en test**:

1. Correctas, o intención en el caso del router, ≥ Haiku − 5 puntos, sin una diferencia significativa en contra por
   McNemar.
2. Solo para el router: resultado de punta a punta ≥ Haiku − 5 puntos.
3. Derivaciones de menos ≤ las de Haiku. Contestar lo que había que derivar no se compensa con nada.
4. Fallas de formato ≤ 2 %.
5. Latencia p95 en la VM: hasta 20 s por consulta y hasta 5 s por mensaje del router.

Los finalistas se fijan por escrito con dev, antes de abrir test. Si un finalista no cumple, la tarea sigue con
Haiku y no se toma al segundo de test en su lugar.

## 3. Experimentos realizados

1. **Benchmark de modelos** (corridas A y C).
   - Qué se probó: Haiku contra Qwen3 1.7B y 0.6B, LFM2 700M y 350M y Gemma 3 270M, en CPU con 4 núcleos y 8 GB,
     con el JSON pedido por prompt o forzado. Además, una vía sin chat: e5-small con una regresión logística para el
     router y un cross-encoder para `extraer`.
   - Qué dio: extrayendo con el modelo de chat, los locales quedan en 8 a 13 de 39 y tardan de 4 a 60 s. Con el
     cross-encoder, Qwen3 1.7B forzado llega a 19 de 39 (Haiku 23). Forzar el JSON lleva la validez del 0–61 % al
     94–100 %. En test, e5 cae de 17 a 14 de 18 (Haiku 17).
2. **DSPy** (BootstrapFewShot y MIPROv2 light, solo con Haiku).
   - Qué se probó: optimizar los prompts del router y de `redactar`.
   - Qué dio: ninguna diferencia fuera del ruido (router 18 → 18 y 17; `redactar` 0,56 → 0,61 y 0,58), por US$ 3,5.
     Con los locales no se corrió.
3. **LoRA de Qwen3 1.7B.**
   - Qué se probó: QLoRA con 1.263 mensajes sintéticos que generó y etiquetó Sonnet 5.5 (destilación).
   - Qué dio: intención de 29 a 34 de 40 y derivaciones de menos de 5 a 0. Quedan 3 routers inválidos por un bucle
     dentro de `unidad`.
4. **Cuantización con imatrix.**
   - Qué se probó: el mismo adaptador en Q4_K_M sin calibrar, en Q4_K_M con una imatrix calibrada con 64 ejemplos de
     entrenamiento y en Q8_0.
   - Qué dio: con imatrix, 0 bucles, 40/40 JSON válidos y 37/32. El p95 en GPU baja de 14,3 s a 1,4 s. Q8_0 sin
     calibrar sigue con 2 bucles: lo que importa es la calibración, no la precisión.
5. **Cross-encoder en `extraer` dentro del router.**
   - Qué se probó: en el híbrido e5 → LoRA, que el cross-encoder haga `extraer` en lugar del LoRA.
   - Qué dio: el resultado pasa de 32 a 33 de 40 (Haiku 34), con un p95 de 0,47 s en GPU.
6. **Papers aplicados**, solo en dev.
   - **Formato contra contenido** (arXiv 2609.23742).
     - Qué se probó: medir por separado si el JSON valida y si la intención es la correcta.
     - Qué dio: forzar arregla la forma, no el contenido (LFM2 700M pasa de 1 a 15 JSON válidos y sigue en 7 de
       intención). Ollama 0.40.18 no aplica `pattern`, ni `maxLength` dentro de `anyOf`; `enum` sí.
   - **Capa de clasificación** (arXiv 2607.03801).
     - Qué se probó: Qwen3 0.6B y 1.7B con una cabeza de 6 intenciones, contra generar el JSON.
     - Qué dio: 35 de 40, contra 37 de e5: no le gana. El 0.6B generativo empata a e5 (37) y además da el
       `SalidaRouter` entero, pero no se midió de punta a punta.
   - **DDAIR** (arXiv 2601.11234).
     - Qué se probó: sacar los ejemplos más cerca del centroide de otra intención. Salen 217 de 1.263 y quedan los
       datos v3.
     - Qué dio: el 0.6B baja de 37 a 34, con más errores entre reglamento y fuera de alcance. Se queda la v2.
   - **Rescate y daño** (arXiv 2609.07786).
     - Qué se probó: contar en qué mensajes Haiku acierta donde el local erra (rescates) y al revés (daños).
     - Qué dio: entre 4 y 8 desacuerdos en dev. Con menos de 15, no se entrenó un selector.
   - **Regla por confianza e intervalo de e5.**
     - Qué se probó: una regla ilustrativa que manda a Haiku cuando el JSON no valida o la confianza baja de τ, y el
       intervalo de Clopper-Pearson del error de e5 en lo que decide (arXiv 2610.09541).
     - Qué dio: con imatrix ya no hay inválidos, y la regla por confianza no rescata nada y paga un daño. El error de
       e5 da 0/15, con un IC de 0 a 21,8 %. Hacen falta unos 100 mensajes de dev para demostrar una cota del 10 %.
7. **Modelos de decisión (familia "System One").** Son modelos que eligen entre opciones descritas y dan una
   probabilidad por opción. Estos datos vienen de una investigación bibliográfica y de una sesión de entrenamientos,
   no de los docs de esta carpeta.
   - Qué se probó: revisión de la evidencia publicada, sin correr ninguno. Además se está ajustando Laya multilingüe
     (322M, CPU) con los 1.263 mensajes sintéticos.
   - Qué dio: con etiquetas propias, un embedding con regresión logística les gana en intenciones. En CLINC-150,
     BGE-small con regresión logística saca 0,948 y Jev, 0,913 ([arXiv 2610.00346](https://www.alphaxiv.org/abs/2610.00346)).
     Los modelos de decisión solo ganan cuando hay mucho fuera de alcance y no hay etiquetas. Laya: **[PENDIENTE]**,
     está corriendo.

## 4. Resultados por configuración finalista

### Consulta (39 preguntas por partición: 31 con respuesta y 8 que deben derivar)

| Configuración | Correctas dev | Correctas test | Deriva de más (dev · test) | Deriva de menos (dev · test) | JSON válido | s/consulta, p50 · p95 (CPU simulada, dev) | US$ / 1.000 |
|---|---|---|---|---|---|---|---|
| Haiku 5.5 | 23 (42–74 %) | 16 (26–58 %) | 9 · 13 | 2 · 3 | 100 % | 2,2 · 3,7 | 0,84 |
| **Qwen3 1.7B forzado + cross-encoder** | 19 (32–65 %) | **15** (23–55 %) | 15 · 14 | **0 · 2** | 100 % | 1,5 · 9,0 | 0,08* |

\* Costo de capacidad, con un supuesto de US$ 0,10 por hora de VM; el marginal es 0. Los locales de test corrieron
en GPU, donde solo vale la calidad. La latencia en la VM y en CPU es **[PENDIENTE]**.

### Redacción: juez Sonnet 5.5 a ciegas (dev, respuestas ya guardadas)

Puntaje medio de 1 a 5 sobre las respuestas no derivadas de cada finalista (`experimentos/benchmark/juez.py`, US$ 0,23).
Cada modelo contestó preguntas distintas, así que las medias no son pares.

| Configuración | Respuestas juzgadas | Pertinencia | Fidelidad a las citas | Claridad | Coincide con la referencia | Fidelidad ≤ 2 |
|---|---|---|---|---|---|---|
| Haiku 5.5 | 24 | 4,12 | 2,71 | 3,88 | 3,62 | 11 |
| Qwen3 1.7B forzado + cross-encoder | 16 | 4,12 | 3,38 | 4,25 | 2,94 | 5 |

- El juez todavía no está validado: la planilla de 25 respuestas para puntuar a mano se generó recién ahora y está
  vacía, así que el acuerdo con el puntaje humano es **[PENDIENTE]**.
- Lectura provisoria: el local se apega más a las citas y Haiku llega más seguido a la conclusión de la referencia.

### Router (dev v2, 40 mensajes)

| Configuración | Intención | Resultado | Inválidos | Deriva de más | Deriva de menos | p95 | US$ / mensaje |
|---|---|---|---|---|---|---|---|
| Haiku 5.5 | 38 (83–99 %) | 34 (70–94 %) | 0 | 4 | 0 | — | 0,000364 |
| e5 → Haiku (τ 0,55; e5 decide 15) | 38 (83–99 %) | 33 (67–93 %) | 0 | 5 | 0 | — | 0,000240 |
| LoRA imatrix solo | 37 (80–98 %) | 32 (64–91 %) | 0 | 5 | 0 | 1,4 s (GPU) | 0 |
| e5 → LoRA imatrix (`extraer` con el LoRA) | 39 (87–100 %) | 32 (64–91 %) | 0 | 7 | 0 | — | 0 |
| **e5 → LoRA imatrix + cross-encoder** | **39** (87–100 %) | **33** (67–93 %) | 0 | 6 | 0 | 0,47 s (GPU) | 0 |

- Test del router v2 para todas las configuraciones: **[PENDIENTE]**.
- p95 en CPU, en la VM: **[PENDIENTE]**.
- Referencia en el set real (dev 18): Haiku 17/17 y el LoRA imatrix 17/14, con 1 derivación de menos contra 0 de
  Haiku.

## 5. Conclusiones y modelos elegidos

| Tarea | Para el 3/12 | Condición |
|---|---|---|
| Extracción | Cross-encoder mmarco-mMiniLMv2-L12, ONNX int8, umbral −2,2 | — |
| Consulta | Qwen3 1.7B Q4_K_M forzado | Cumple la regla en test; falta la latencia en la VM **[PENDIENTE]** |
| Router | e5 (τ 0,50) → Qwen3 1.7B + LoRA, Q4_K_M con imatrix | Cumple los criterios 1 a 4 en dev; test y latencia **[PENDIENTE]**. Si no cumple, e5 → Haiku |

- **El costo no es el argumento.** Haiku cuesta US$ 0,84 cada 1.000 consultas, y la VM recién conviene pasadas unas
  87.000 consultas por mes (con el supuesto de US$ 0,10 por hora). Lo que justifica el cambio es la privacidad,
  funcionar sin conexión y no depender de un proveedor.

**Descartes:**

| Descartado | Motivo |
|---|---|
| Modelos de chat en `extraer` | De 8 a 13 de 39 y de 4 a 60 s por consulta |
| Qwen3 0.6B, LFM2 700M y 350M, Gemma 3 270M | Por debajo de Qwen3 1.7B en dev. Gemma y LFM2 350M no llegan a 1 de 18 en el router |
| JSON pedido por prompt | Por debajo de 2B, entre 0 y 61 % de JSON válido |
| e5 solo en el router | Da solo la intención, y en test cayó a 14 de 18 |
| DSPy | Sin mejora fuera del ruido con Haiku |
| LoRA en Q4_K_M sin calibrar y en Q8_0 | Bucles en `unidad` (3 y 2 de 40) |
| Capa de clasificación | No le gana a e5 (35 contra 37) y da solo la intención |
| Datos v3 con DDAIR | Bajan de 37 a 34 |
| Selector de rescates y regla por confianza | Pocos desacuerdos para entrenarlo, y la regla no rescata nada con imatrix |
| Qwen3 0.6B generativo | Empata a e5, pero falta el GGUF y la corrida de punta a punta. Queda para después |
| pplx-decider-flash v1.3 (4,5B), sin correrlo | Pesa 9,08 GB en BF16: no entra en la GPU de 8 GB ni en la VM de 8 GB sin GPU. En dev v2, e5 duda en un solo mensaje (r39), así que no hay casos para que decida. Y aunque decida la intención, el respaldo sigue haciendo falta para completar `SalidaRouter` |
| Kev | Solo inglés |
| Tev1 | No da probabilidades |
| Nimble y GLiDE | Licencia |
| Modelos de decisión de 26B o más | No entran en el hardware |
| Laya multilingüe (322M) | Sin decidir: **[PENDIENTE]** |

## 6. Limitaciones

- **Dev se miró 5 veces.**
  - Dev v2 se usó para elegir los finalistas, la cuantización, τ y el cross-encoder, además de los pasos de los
    papers.
  - Los números de dev del router están sesgados a favor. La única medida limpia es test **[PENDIENTE]**.
  - El precedente lo muestra: e5 empataba con Haiku en dev (17/18) y cayó a 14/18 en test.
- **Sets chicos.**
  - Dev tiene 40 mensajes en el router y 39 preguntas en la consulta, así que un caso mueve 2,5 puntos.
  - El criterio 2 queda con 1 mensaje de margen en dev.
  - Los intervalos de Clopper-Pearson del error de e5 van de 0 a 21,8 % (0/15) y de 0,2 a 33,9 % (1/14).
  - Entre paréntesis, en la sección 4, el IC de Clopper-Pearson al 95 % de cada fila (scipy, sobre las cifras de esa tabla). Los intervalos de Haiku y del finalista local se superponen en todas las filas.
  - "Sin diferencia significativa" no quiere decir "iguales".
- **Preference leakage.**
  - Sonnet 5.5 generó y etiquetó los datos de entrenamiento del LoRA y está previsto como juez de la redacción.
  - El LoRA puede copiar sus errores de etiqueta: 51 de 1.893 discrepan de la intención buscada.
  - El juez de la redacción también es Sonnet 5.5, así que puede favorecer respuestas parecidas a las suyas, y en
    particular las del LoRA, que aprendió de sus etiquetas. Ninguna redacción juzgada viene del LoRA (son de Haiku y
    del Qwen3 base de consulta), pero el riesgo vale para cualquier juicio futuro del router. Validar el juez contra
    las 25 respuestas puntuadas a mano es **[PENDIENTE]**; un juez de otra familia lo mitigaría.
  - El set v2 también es sintético. Lo mitiga la revisión del grupo, pero no lo resuelve.
- **Latencia en la VM.**
  - Las latencias de este informe son de una CPU simulada (4 núcleos de un i5-14400F, con otros procesos
    corriendo) o de GPU (RTX 4060 Ti). No representan la VM.
  - La corrida D, con la latencia y la RAM en CPU, y el costo real por hora de la VM están **[PENDIENTE]**.
  - Hay que fijar `num_thread` igual a las vCPUs y `num_ctx` ≥ 16.384. Si no, la lectura cae 4 a 5 veces o la
    consulta se trunca.
- **Laya multilingüe** (322M, CPU, ajustada con los 1.263 sintéticos): **[PENDIENTE]**, está corriendo.
