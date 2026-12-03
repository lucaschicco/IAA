# Informe técnico: modelos de la versión de prueba del 3/12

*Borrador del 30/11/2026. Incluye test, Laya, el juez Sonnet, los intervalos por fila y la latencia en una VM simulada.*

Los resultados crudos por corrida (salidas por modelo y señales, en `docs/evaluaciones/benchmark/` y `docs/evaluaciones/lora-router/`) no están en esta rama: quedan en las ramas locales de archivo (`jrk-data/latencia-vm` y anteriores) y se regeneran con `experimentos/*`. Acá quedan los resúmenes (`kpis-*.json`, `papers/`, `e5-v2-*`, `laya-*`, `hibrido-*`) y los gráficos.

## 1. Resumen

- **Extracción de citas (`extraer`):** un cross-encoder de 118M (mmarco-mMiniLMv2-L12, ONNX int8, umbral −2,2). Con él, los modelos chicos pasan de no responder nada a competir con Haiku, y las citas son literales por construcción.
- **Consulta (`redactar`):** Qwen3 1.7B Q4\_K\_M con salida forzada, después del cross-encoder. En test acierta 15 de 39 contra 16 de Haiku (McNemar p = 1,0) y contesta 2 preguntas que debía derivar, contra 3 de Haiku. Cumple la regla, también la latencia en una VM simulada (p95 de la consulta: 8,2 s con 4 CPU y 10,5 s con 2 CPU); falta confirmarla en la VM real.
- **Router:** Haiku 5.5. En test fue el único que cumplió la regla (39 intención, 36 resultado, 0 derivaciones de menos). El 100 % local cayó a 35/31 con 2 derivaciones de menos, y e5 → Haiku falló en derivar 1 mensaje.

## 2. Tareas y regla de decisión

| Tarea | Qué hace el modelo | Set |
| --- | --- | --- |
| Consulta | `extraer` (hasta 3 citas textuales) y `redactar` (la respuesta, a partir de las citas verificadas) | `preguntas_benchmark.csv`, dev 39 y test 39 |
| Router | Una llamada `SalidaRouter`: intención más los campos (pregunta reescrita, período, unidad, título y detalle) | `mensajes_agente.csv` (dev y test, 18 cada uno) y `mensajes_router_v2.csv` (dev y test, 40 cada uno) |

La referencia es Claude Haiku 5.5, que es lo que se usa hoy. La regla se fijó antes de ver resultados. Un modelo local reemplaza a Haiku en una tarea si cumple todo esto **en test**:

1. Correctas, o intención en el caso del router, ≥ Haiku − 5 puntos, sin una diferencia significativa en contra por McNemar.
2. Solo para el router: resultado de punta a punta ≥ Haiku − 5 puntos.
3. Derivaciones de menos ≤ las de Haiku. Contestar lo que había que derivar no se compensa con nada.
4. Fallas de formato ≤ 2 %.
5. Latencia p95 en la VM: hasta 20 s por consulta y hasta 5 s por mensaje del router.

Los finalistas se fijan por escrito con dev, antes de abrir test. Si un finalista no cumple, la tarea sigue con Haiku y no se toma al segundo de test en su lugar.

## 3. Experimentos realizados

1. **Benchmark de modelos** (corridas A y C). Se probó Haiku contra Qwen3 1.7B y 0.6B, LFM2 700M y 350M y Gemma 3 270M, en CPU con 4 núcleos y 8 GB, con el JSON pedido por prompt o forzado, y una vía sin chat (e5-small + regresión logística para el router, cross-encoder para `extraer`). Extrayendo con el modelo de chat, los locales quedan en 8 a 13 de 39 y tardan de 4 a 60 s. Con el cross-encoder, Qwen3 1.7B forzado llega a 19 de 39 (Haiku 23). Forzar el JSON lleva la validez del 0–61 % al 94–100 %. En test, e5 cae de 17 a 14 de 18 (Haiku 17).
2. **DSPy** (BootstrapFewShot y MIPROv2 light, solo con Haiku). Optimizar los prompts del router y de `redactar` no dio diferencia fuera del ruido (router 18 → 18 y 17; `redactar` 0,56 → 0,61 y 0,58), por US$ 3,5.
3. **LoRA de Qwen3 1.7B.** QLoRA con 1.263 mensajes sintéticos que generó y etiquetó Sonnet 5.5. La intención sube de 29 a 34 de 40 y las derivaciones de menos bajan de 5 a 0. Quedan 3 routers inválidos por un bucle dentro de `unidad`.
4. **Cuantización con imatrix.** El mismo adaptador en Q4\_K\_M sin calibrar, en Q4\_K\_M con imatrix (64 ejemplos de entrenamiento) y en Q8\_0. Con imatrix: 0 bucles, 40/40 JSON válidos y 37/32; el p95 en GPU baja de 14,3 s a 1,4 s. Q8\_0 sin calibrar sigue con 2 bucles: lo que importa es la calibración, no la precisión. Verificación (commit 67ad1d2): con 3 muestras distintas de entrenamiento la imatrix del dominio da siempre 0 bucles y 40/40 JSON válidos; una de control con texto genérico en español deja 1 bucle y 39/40. Calibrar es lo que más importa; el dominio aporta un mensaje de 40, dentro del ruido, en línea con arXiv 2611.11079.
5. **Cross-encoder en `extraer` dentro del router.** En el híbrido e5 → LoRA, el resultado pasa de 32 a 33 de 40 (Haiku 34), con un p95 de 0,47 s en GPU.
6. **Papers aplicados**, solo en dev:
   - **Formato contra contenido** (arXiv 2609.23742): forzar arregla la forma, no el contenido. Ollama 0.40.18 no aplica `pattern`, ni `maxLength` dentro de `anyOf`; `enum` sí.
   - **Capa de clasificación** (arXiv 2607.03801): 35 de 40 contra 37 de e5, no le gana. El 0.6B generativo empata a e5 (37) y da el `SalidaRouter` entero, pero no se midió de punta a punta.
   - **DDAIR** (arXiv 2601.11234): sacar 217 de 1.263 ejemplos ambiguos (datos v3) baja el 0.6B de 37 a 34. Se queda la v2.
   - **Rescate y daño** (arXiv 2609.07786): entre 4 y 8 desacuerdos en dev; con menos de 15 no se entrenó un selector.
   - **Regla por confianza e intervalo de e5** (arXiv 2610.09541): con imatrix la regla por confianza no rescata nada y paga un daño. El error de e5 da 0/15, IC 0–21,8 %. Hacen falta unos 100 mensajes de dev para demostrar una cota del 10 %.
7. **Modelos de decisión (familia "System One")**, que eligen entre opciones descritas y dan una probabilidad por opción. Revisión de la evidencia publicada, sin correr ninguno, y Laya multilingüe (322M, CPU) ajustándose con los 1.263 sintéticos. Con etiquetas propias, un embedding con regresión logística les gana: en CLINC-150, BGE-small + RL saca 0,948 y Jev 0,913 ([arXiv 2610.00346](https://www.alphaxiv.org/abs/2610.00346)). Solo ganan con mucho fuera de alcance y sin etiquetas. Laya** ajustada sacó 35 de 40 en dev v2 (decide sola 12), contra 37 de e5. Es muy liviana (0,18/0,22 s en CPU, 2,6 GB), pero no le ganó a e5 y no fue a test**.

## 4. Resultados por configuración finalista

### Consulta (39 preguntas por partición: 31 con respuesta y 8 que deben derivar)

| Configuración | Correctas dev | Correctas test | Deriva de más (dev · test) | Deriva de menos (dev · test) | JSON válido | s/consulta p50 · p95 (CPU simulada, dev) | US$ / 1.000 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Haiku 5.5 | 23 | 16 | 9 · 13 | 2 · 3 | 100 % | 2,2 · 3,7 | 0,84 |
| **Qwen3 1.7B forzado + cross-encoder** | 19 | **15** | 15 · 14 | **0 · 2** | 100 % | 1,5 · 9,0 | 0,08\* |

Gráfico en el Doc: https://claude.ai/artifact/VHHexsu7Qx8bwvySZGgC7B

\* Costo de capacidad, con un supuesto de US$ 0,10 por hora de VM; el marginal es 0. La latencia en la VM simulada está en la tabla de latencia de esta sección (consulta p95 8,2 s con 4 CPU y 10,5 s con 2 CPU).

### Router (dev v2, 40 mensajes)

| Configuración | Intención | Resultado | Inválidos | Deriva de más | Deriva de menos | p95 | US$ / mensaje |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Haiku 5.5 | 38 | 34 | 0 | 4 | 0 | — | 0,000364 |
| e5 → Haiku (τ 0,55; e5 decide 15) | 38 | 33 | 0 | 5 | 0 | — | 0,000240 |
| LoRA imatrix solo | 37 | 32 | 0 | 5 | 0 | 1,4 s (GPU) | 0 |
| e5 → LoRA imatrix (`extraer` con el LoRA) | 39 | 32 | 0 | 7 | 0 | — | 0 |
| **e5 → LoRA imatrix + cross-encoder** | **39** | **33** | 0 | 6 | 0 | 0,47 s (GPU) | 0 |

- Test del router v2 de los finalistas: ver «Router en test» más abajo.
- Latencia en CPU (PC limitada a 4 CPU y 8 GB, todavía no la VM) del finalista 100 % local: misma calidad (39/33); RAM 3,3 GB Ollama + 1,3 GB app; p50 2,8 s y p95 6,6 s por turno (máximo 18,3 s por arranque en frío). **No cumple el criterio 5 (p95 ≤ 5 s), por poco.**
- Referencia en el set real (dev 18): Haiku 17/17 y el LoRA imatrix 17/14, con 1 derivación de menos contra 0 de Haiku.

### Router en test (v2, 40 mensajes, una corrida por finalista)

Finalistas fijados antes de abrir test (commit c07117a); resultados en el commit 4c08fb0. Nada se ajustó después de mirar test.

| Configuración | Dev int./res. | Test intención | Test resultado | Deriva de más / de menos | Inválidos | US$ / 40 mensajes | p50 / p95 por turno |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Haiku 5.5** | 38/34 | **39** | **36** | 3 / 0 | 0 | 0,0142 | 1,2 / 3,8 s (API) |
| e5 τ 0,55 → Haiku | 38/33 | 38 | 35 | 3 / **1** | 0 | 0,0105 (−26 %) | 1,1 / 2,7 s (API) |
| e5 τ 0,50 → LoRA imatrix + cross-encoder | 39/33 | 35 | 31 | 4 / **2** | 0 | 0 | 2,7 / 4,5 s (CPU, 4 hilos, 8 GB) |
| Laya multilingüe (no fue a test) | 35 sola, decide 12 | — | — | — | — | — | 0,18 / 0,22 s (CPU, 2,6 GB) |

Gráfico en el Doc: https://claude.ai/artifact/VHHexsu7Qx8bwvySZGgC7B

- **e5 → Haiku** cumple los criterios 1, 2, 4 y 5 pero **falla el 3**: en r49 ("pasame con una persona real") e5 decide fuera de alcance y nadie deriva.
- **El 100 % local** falla el 1 (−10 puntos), el 2 (−12,5) y el 3 (2 de menos: r43 y r77). Cumple formato y p95 ≤ 5 s en CPU.
- **Laya** no le ganó a e5 en dev (35 contra 37), así que no fue a test.
- **Conclusión: el router sigue con Haiku.** El ahorro de e5 → Haiku exigiría sacar fuera de alcance de lo que decide e5 o subir τ, y ese cambio ya no se puede validar con este test.
- Como en el benchmark viejo, el 100 % local cayó de dev a test (de 39/33 a 35/31): las cinco miradas a dev se pagaron.

### Latencia de la POC en una VM simulada (Docker, sin GPU, 8 GB)

La POC (router Haiku, cross-encoder y Qwen3 1.7B Q4\_K\_M) cumple la regla de latencia con 4 y con 2 CPU, sobre dev, de punta a punta por la app (commit 980369b).

| Perfil | Consulta p50 / p95 (≤ 20 s) | Router p50 / p95 (≤ 5 s) | Redactar con Qwen p50 / p95 | Generación de Qwen | Arranque en frío |
| --- | --- | --- | --- | --- | --- |
| 4 CPU | 2,2 / 8,2 s | 1,0 / 1,5 s | 3,9 / 8,3 s | \~25 tok/s | 14 s |
| 2 CPU | 2,7 / 10,5 s | 1,0 / 1,4 s | 4,9 / 12,3 s | \~20 tok/s | 17 s |

- RAM pico: 3,5 GB de 8 (Ollama 2,5 GB y la app 0,9 GB). Sin errores en 79 turnos por perfil.
- Tokens por turno: Haiku en el router lee \~2.260 y escribe \~130; Qwen en redactar lee \~640 y escribe \~52. El costo de Haiku por mensaje sale de esos tokens, así que crece si se alarga el historial o el system.
- Capacidad: solo \~41 % de las consultas llegan a redactar, así que el CPU por mensaje promedia \~2 s en 4 CPU. El supuesto de 3 s del gráfico de costos es conservador.
- Optimista: no se pudo fijar a los E-cores (WSL2 no expone la topología), así que corrió en parte en P-cores. En una vCPU real de 2 núcleos la consulta puede acercarse más a los 20 s. Hay que confirmarlo en la VM real. Para la demo conviene precargar los modelos y evitar los 14–17 s del primer mensaje.

### Intervalos de confianza (Clopper-Pearson, 95 %)

| Tarea | Configuración | Dev | Test |
| --- | --- | --- | --- |
| Consulta | Haiku 5.5 | 23/39 (42–74 %) | 16/39 (26–58 %) |
| Consulta | Qwen3 1.7B forzado + cross-encoder | 19/39 (32–65 %) | 15/39 (23–55 %) |

En el router (dev v2), todas las filas quedan entre 64–91 % y 87–100 %, y se superponen: con 40 mensajes ninguna diferencia entre finalistas es concluyente.

### Juez de redacción (Sonnet 5.5, dev, respuestas ya guardadas)

| Configuración (respuestas juzgadas) | Pertinencia | Fidelidad | Claridad | Referencia |
| --- | --- | --- | --- | --- |
| Haiku 5.5 (24) | 4,12 | 2,71 | 3,88 | 3,62 |
| Qwen3 1.7B forzado + cross-encoder (16) | 4,12 | 3,38 | 4,25 | 2,94 |

Escala de 1 a 5; 40 juicios por US$ 0,23. El juez **no está validado**: la planilla de 25 respuestas puntuadas a mano no existía y quedó creada vacía (`datos/procesados/benchmark/originales/juez-manual-dev.csv`). Sonnet etiquetó el entrenamiento del LoRA, así que puede favorecer respuestas parecidas a las suyas (preference leakage).

## 5. Conclusiones y modelos elegidos

| Tarea | Para el 3/12 | Condición |
| --- | --- | --- |
| Extracción | Cross-encoder mmarco-mMiniLMv2-L12, ONNX int8, umbral −2,2 | — |
| Consulta | Qwen3 1.7B Q4\_K\_M forzado | Cumple la regla en test, también la latencia en la VM simulada (p95 8,2 s con 4 CPU y 10,5 s con 2 CPU); falta confirmarla en la VM real |
| Router | Haiku 5.5 (el 100 % local y e5 → Haiku no pasaron test) | Cumplió la regla en test. Próximo intento local: más datos reales y un dev de 100 a 200 mensajes |

**El costo no es el argumento.** Haiku cuesta US$ 0,84 cada 1.000 consultas, y la VM recién conviene pasadas unas 87.000 consultas por mes (con US$ 0,10 por hora). Lo que justifica el cambio es la privacidad, funcionar sin conexión y no depender de un proveedor.

**Costo en la nube (precios del 30/11/2026, sin IVA ni tráfico).** La VM de la POC necesita 8 GB y no usa GPU. Cuesta desde US$ 0 hasta más de US$ 200 por mes:

| VM (8 GB, sin GPU) | Región | US$/mes | Equilibrio contra Haiku para todo |
| --- | --- | --- | --- |
| Oracle A1, 2 OCPU (ARM, free tier) | São Paulo | 0 | desde el primer mensaje |
| Oracle A1, 4 OCPU (ARM) | São Paulo | 14,60 | \~17.400 mensajes/mes |
| Hetzner CPX32, 4 vCPU | Helsinki | 33,22 | \~39.500 |
| GCP e2-standard-2, 2 vCPU | São Paulo | 82,15 (53,42 con 1 año) | \~97.800 |
| Azure D2ps\_v6, 2 vCPU (ARM) | Brazil South | 86,24 (52,56 con 1 año) | \~102.700 |

Gráfico en el Doc: https://claude.ai/artifact/VHHexsu7Qx8bwvySZGgC7B

Supuestos de capacidad (editables en el gráfico): 3 s de CPU por turno con Qwen3, un turno a la vez por VM, 15 % del tráfico diario en la hora pico y 50 % de uso como techo. Con eso, una VM de 4 núcleos atiende \~120.000 mensajes/mes y una de 2 núcleos \~60.000. Con una VM de nube grande en São Paulo (US$ 82 por cada 60.000 mensajes), el ahorro de US$ 0,84 cada 1.000 mensajes nunca paga la VM.

**Con GPU: más precisión, no más ahorro.** Con contexto de 16k (caché KV en FP16) entran:

| VRAM | Qué entra | VM más barata encontrada (US$/mes, 24x7) |
| --- | --- | --- |
| 8 GB | Qwen3 1.7B en Q8\_0 o FP16 (justo, una conversación a la vez); 4B Q8\_0 y 8B Q4 solo con KV en q8\_0 | Vast.ai RTX 3060 Ti, \~61 (marketplace, sin SLA) |
| 16 GB | Qwen3 1.7B FP16 más el LoRA del router fusionado; 4B FP16; 8B Q8\_0 | Vast.ai RTX A4000, \~80; con SLA: AWS g4dn / Azure NC4as T4, 384 en us-east (653 en São Paulo) |
| 24 GB | Todo lo anterior y Qwen3 8B FP16 | RunPod A5000, 117–197; GCP g2 L4, 516 |

Con las capacidades sin batching (\~170.000 mensajes/mes por T4 y \~300.000 por A4000, estimadas por ancho de banda, sin benchmark), la GPU no le gana a Oracle A1 en CPU en ningún volumen hasta 1.000.000 de mensajes. Solo se justificaría si un modelo más preciso (1.7B FP16 u 8B Q8\_0) redacta mejor en la evaluación. Antes de pagar GPU, lo barato es probar Qwen3 1.7B en Q8\_0 en la misma VM de CPU. Fuentes: APIs y páginas oficiales de [AWS](https://aws.amazon.com/ec2/pricing/on-demand/), [Azure](https://prices.azure.com/api/retail/prices), [GCP](https://cloud.google.com/products/compute/pricing/accelerator-optimized), [RunPod](https://www.runpod.io/pricing) y [Vast.ai](https://console.vast.ai/api/v0/bundles/), al 30/11/2026.

Con 10.000 mensajes por mes, la POC cuesta unos US$ 18 en Oracle A1 4/8 (VM + Haiku en el router), contra US$ 12 con Haiku para todo. Recomendación: Oracle A1 4 OCPU en São Paulo en una cuenta paga, porque las cuentas gratuitas pueden perder la instancia si queda ociosa. Evitar las instancias burstables (t3/t4g, serie B), que bajan la velocidad con CPU sostenida. Fuentes: páginas oficiales de [Oracle](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm), [Hetzner](https://www.hetzner.com/cloud/regular-performance), [GCP](https://cloud.google.com/products/compute/pricing/general-purpose) y [Azure](https://prices.azure.com/api/retail/prices).

**Descartes:**

| Descartado | Motivo |
| --- | --- |
| Modelos de chat en `extraer` | De 8 a 13 de 39 y de 4 a 60 s por consulta |
| Qwen3 0.6B, LFM2 700M y 350M, Gemma 3 270M | Por debajo de Qwen3 1.7B en dev. Gemma y LFM2 350M no llegan a 1 de 18 en el router |
| JSON pedido por prompt | Por debajo de 2B, entre 0 y 61 % de JSON válido |
| e5 solo en el router | Da solo la intención, y en test cayó a 14 de 18 |
| DSPy | Sin mejora fuera del ruido con Haiku |
| LoRA en Q4\_K\_M sin calibrar y en Q8\_0 | Bucles en `unidad` (3 y 2 de 40) |
| Capa de clasificación | No le gana a e5 (35 contra 37) y da solo la intención |
| Datos v3 con DDAIR | Bajan de 37 a 34 |
| Selector de rescates y regla por confianza | Pocos desacuerdos para entrenarlo; la regla no rescata nada con imatrix |
| Qwen3 0.6B generativo | Empata a e5, pero falta el GGUF y la corrida de punta a punta |
| pplx-decider-flash v1.3 (4,5B) | 9,08 GB en BF16: no entra en la GPU de 8 GB ni en la VM. e5 duda en un solo mensaje de dev, y el respaldo sigue haciendo falta para `SalidaRouter` |
| Kev · Tev1 · Nimble y GLiDE · modelos de 26B o más | Solo inglés · no da probabilidades · licencia · no entran en el hardware |
| Laya multilingüe (322M) | **Ajustada con los 1.263 sintéticos: 35 contra 37 de e5 en dev v2; no fue a test** |

## 6. Limitaciones

- **Dev se miró 6 veces** (finalistas, cuantización, τ, cross-encoder y papers), y se notó: el 100 % local pasó de 39/33 en dev a 35/31 en test. Precedente: e5 empataba con Haiku en dev (17/18) y cayó a 14/18 en test.
- **Sets chicos.** 40 mensajes en el router y 39 preguntas en la consulta: un caso mueve 2,5 puntos. Los IC de cada fila (sección 4) se superponen. Los IC de Clopper-Pearson del error de e5 van de 0 a 21,8 % (0/15) y de 0,2 a 33,9 % (1/14).
- **Preference leakage.** Sonnet 5.5 generó y etiquetó el entrenamiento del LoRA y es el juez de la redacción: el LoRA puede copiar sus errores (51 de 1.893 discrepan de la intención buscada) y el juez puede favorecer respuestas parecidas a las suyas. El juez corrió pero no se validó: la planilla de 25 respuestas puntuadas a mano no se completó para esta versión, así que sus puntajes son orientativos. El set v2 también es sintético; la revisión del grupo lo mitiga pero no lo resuelve.
- **Latencia sin VM.** Para el 3/12 no hay VM: la latencia se midió en una VM simulada con Docker (4 y 2 CPU, 8 GB) y cumple, pero con núcleos más rápidos que los de una vCPU de nube. Falta confirmarla en la VM real. En la VM hay que fijar `num_thread` igual a las vCPUs y `num_ctx` ≥ 16.384.
