# Benchmark de modelos: Haiku contra modelos chicos locales (dev y test, 29/11/2026)

Plan, hipótesis y regla de decisión: `2026-11-28-plan-benchmark-modelos.md`, fijado antes de correr.

**Estado:**
- Están completas la corrida A (base, en dev), la etapa de Haiku de la corrida B (DSPy) y la corrida C (test,
  una vez por configuración). La sección "Test" tiene el resultado y la aplicación de la regla.
- Faltan:
  - el juez, que mide la redacción (la métrica "correcta" mide la fuente citada);
  - DSPy con los modelos locales;
  - la corrida D (latencia en la VM).
- Salvo la sección "Test", lo que sigue es **dev**, en CPU, y el umbral del reranker se ajustó en dev.

Datos de cada corrida:
- en `benchmark/*.json`, uno por configuración;
- los KPIs, en `benchmark/kpis-dev.json`;
- las tablas, en `benchmark/tablas-dev.md`;
- los gráficos, en `benchmark/graficos/`;
- test y dev repetidos en GPU: los locales en `benchmark/gpu/`, Haiku en `benchmark/haiku-*-test.json`, y
  `kpis-`, `tablas-` y `graficos/` con el sufijo `dev-gpu` o `test-gpu`.

Se reproduce con `experimentos/benchmark/` (ver su `LEEME.md`).

## Resumen

**Resultado en test**, con la regla del plan sobre los finalistas fijados en dev:

- **Consulta: el finalista local pasa.** Qwen3 1.7B forzado con el cross-encoder acierta 15 de 39 contra 16 de 39
  de Haiku (McNemar p = 1,0) y contesta 2 preguntas que debía derivar, contra 3 de Haiku. Falta confirmar la
  latencia en la VM y la redacción con el juez.
- **Router: sigue con Haiku.** El clasificador e5 baja de 17 a 14 de 18 en test, contra 17 de 18 de Haiku: pierde
  17 puntos y la regla admite 5. Falla sobre todo en los mensajes indirectos (7 de 10, Haiku 10 de 10).

Lo que sigue es lo que se vio en dev.

1. **En CPU, ningún modelo de chat chico reemplaza a Haiku leyendo los documentos.**
   - Cuando el modelo tiene que leer las tres secciones (unos 3.400 tokens) y copiar citas literales, los de
     0,27B a 1,7B quedan en 8 o 9 de 39. Eso es lo mismo que derivar todo, que da 8 de 39 porque hay 8
     preguntas que deben derivar.
   - Además tardan de 4 a 60 s por consulta.
2. **Separar la extracción del modelo de chat cambia el resultado.**
   - Un reranker de 118M (ONNX int8, sin torch) elige las frases y el modelo de chat solo redacta, sobre unos
     600 tokens.
   - Así, Qwen3 1.7B con la estructura forzada llega a **19 de 39 contra 23 de 39 de Haiku**. No hay
     diferencia significativa (McNemar p = 0,34), no contesta ninguna pregunta que debía derivar (Haiku
     contestó 2) y tarda 1,5 s por consulta en 4 núcleos.
3. **El router no necesita un modelo de chat.**
   - Un clasificador (e5-small y una regresión logística, entrenado con 260 mensajes sintéticos) acierta
     **17 de 18, igual que Haiku**, en 3 ms y con 559 MB de RAM.
   - El mejor modelo de chat local, Qwen3 1.7B, acierta 12 de 18 y tarda 2,5 s.
4. **Forzar la estructura es condición necesaria por debajo de 2B.**
   - Pidiendo el JSON por prompt, el porcentaje de llamadas válidas cae al 0–61 %.
   - Forzándolo con el `format` de Ollama, queda entre el 94 y el 100 %.
5. **El costo no justifica ir a lo local.**
   - Haiku cuesta US$ 0,84 cada 1.000 consultas.
   - Una VM de US$ 0,10 por hora, que es un supuesto porque falta el dato real, recién es más barata pasadas
     unas 87.000 consultas por mes.
   - El argumento para usar modelos locales es la privacidad, poder funcionar sin conexión y no depender de un
     proveedor. No es el precio.
6. **Con Haiku, DSPy no mejora nada medible:** el router ya acertaba 18 de 18 y en redactar las diferencias
   quedan dentro del ruido. Falta probarlo con los modelos locales, que es donde más suele rendir.

## Qué se comparó

| | Modelo | Tamaño | Cuantización | RAM con el modelo cargado* |
|---|---|---|---|---|
| Referencia | Claude Haiku 5.5 (API) | — | — | — |
| Techo local | Qwen3-1.7B (`hf.co/unsloth/Qwen3-1.7B-GGUF:Q4_K_M`) | 1,7B | Q4_K_M | 2,3 GB |
| | Qwen3-0.6B (`hf.co/unsloth/Qwen3-0.6B-GGUF:Q4_K_M`) | 0,6B | Q4_K_M | 1,6 GB |
| | LFM2-700M (`hf.co/LiquidAI/LFM2-700M-GGUF:Q4_K_M`) | 0,7B | Q4_K_M | 1,0 GB |
| | LFM2-350M (`hf.co/LiquidAI/LFM2-350M-GGUF:Q4_K_M`) | 0,35B | Q4_K_M | 0,7 GB |
| | Gemma 3 270M (`gemma3:270m`, librería de Ollama) | 0,27B | Q8_0 | 0,7 GB |
| Vía sin chat | multilingual-e5-small + LogisticRegression (router) | 118M | ONNX int8 por canal | 0,56 GB |
| Vía sin chat | mmarco-mMiniLMv2-L12 (reranker de citas) | 118M | ONNX int8 por canal | 0,69 GB |

\* RAM del contenedor de Ollama con contexto de 8.192, de la prueba de humo. Con 16.384 de contexto es mayor.
La RAM de la vía sin chat es el pico del proceso.

**Variantes de cada modelo local:**
- **prompt**: el JSON Schema va en el prompt, como hoy en producción;
- **forzada**: el schema va como `format` a Ollama, que restringe la generación;
- **+ reranker**: `extraer` lo hace el reranker y el modelo de chat solo hace `redactar`.

**Condiciones:**
- Ollama 0.40.18 en Docker, solo CPU, limitado a 4 núcleos de un i5-14400F y 8 GB, para simular la VM;
- `num_thread` 4, temperatura 0, contexto de 16.384 tokens y tope de salida de 2.048 tokens;
- Qwen3 sin razonamiento.

## Consulta (dev, 39 preguntas: 31 con respuesta y 8 que deben derivar)

![Correctas por configuración](benchmark/graficos/consulta-correctas.png)

| Configuración | Correctas | IC 95 % | Contesta lo que debía derivar | Deriva de más | JSON válido | s/consulta (p50 · p95) | Palabras | US$/1.000 | McNemar contra Haiku |
|---|---|---|---|---|---|---|---|---|---|
| Haiku 5.5 · prompt | **23/39** | 44–74 % | 2 | 9 | 100 % | 2,2 · 3,7 | 54 | 0,84 | — |
| Qwen3 1.7B · forzada + reranker | **19/39** | 33–64 % | **0** | 15 | 100 % | **1,5** · 9,0 | 26 | 0,08 | p = 0,34 |
| LFM2 700M · forzada + reranker | 17/39 | 28–59 % | 0 | 21 | 100 % | 1,5 · 7,1 | 44 | 0,07 | p = 0,15 |
| LFM2 350M · forzada + reranker | 16/39 | 28–56 % | 0 | 21 | 94 % | 1,6 · 3,9 | 21 | 0,05 | p = 0,09 |
| Haiku 5.5 · prompt + reranker | 16/39 | 26–56 % | 0 | 17 | 100 % | 1,6 · 3,9 | 58 | 0,10 | p = 0,07 |
| Qwen3 1.7B · prompt + reranker | 15/39 | 23–54 % | 0 | 21 | 61 % | 1,2 · 6,0 | 21 | 0,06 | p = 0,04 |
| Qwen3 1.7B · prompt (extrae con chat) | 13/39 | 20–49 % | 3 | 16 | 82 % | 60,5 · 178 | 26 | 2,08 | p = 0,01 |
| Qwen3 0.6B · las dos + reranker | 11/39 | 15–44 % | 0 | 27 | 100 % | 1,4 · 4,1 | 22 | 0,04 | p = 0,004 |
| LFM2 700M · forzada (extrae con chat) | 9/39 | 10–36 % | 2 | 25 | 91 % | 20,8 · 42 | 59 | 0,65 | p = 0,003 |
| Las otras 13 configuraciones | 8/39 | 8–33 % | 0 | 31 | 0–100 % | 0,5 a 33 | — | — | p < 0,001 |

La tabla completa está en `benchmark/tablas-dev.md`. Cómo leerla:

- **Correctas** es el criterio de `evaluar_generacion`: si la pregunta debía derivar, cuenta como correcta
  cuando el sistema derivó; si no, cuando respondió citando la sección esperada. No mide si la redacción es
  buena: eso lo mide el juez, que está pendiente.
- **Derivar todo** da 8/39. Por eso las 13 configuraciones con 8/39 no responden nada bien, y con Qwen3 1.7B
  forzada extrayendo con chat pasa lo mismo: deriva las 39. Con el reranker, el mismo modelo pasa a 19.
- **Con buena búsqueda.** En 10 de las 31 preguntas con respuesta, la búsqueda (tsvector) no trae la sección
  correcta en el top 3, así que el techo de cualquier modelo es 29/39. Haiku llega a 23 de esas 29.
- **US$/1.000** en los modelos locales es el costo de capacidad: segundos de consulta × US$ 0,10 por hora de
  VM. El costo marginal es 0.

![Calidad contra latencia](benchmark/graficos/consulta-calidad-latencia.png)

![Cómo termina cada consulta](benchmark/graficos/consulta-derivacion.png)

## Router (dev, 18 mensajes de la demo)

![Router](benchmark/graficos/router-intencion.png)

| Configuración | Intención | Directos | Indirectos | Resultado del turno | s router (p50 · p95) | McNemar |
|---|---|---|---|---|---|---|
| Haiku 5.5 · prompt | **17/18** | 9/9 | 8/9 | 17/18 | 0,85 · 1,2 | — |
| **Clasificador e5-small · ONNX int8** | **17/18** | 9/9 | 8/9 | — | **0,003** · 0,006 | p = 1,00 |
| Qwen3 1.7B · forzada | 12/18 | 7/9 | 5/9 | 11/18 | 2,5 · 15,7 | p = 0,12 |
| Qwen3 1.7B · prompt | 12/18 | 7/9 | 5/9 | 6/18 | 3,6 · 4,3 | p = 0,12 |
| LFM2 700M · forzada | 7/18 | 5/9 | 2/9 | 6/18 | 5,2 · 16,1 | p = 0,002 |
| Qwen3 0.6B · forzada | 5/18 | 4/9 | 1/9 | 4/18 | 2,2 · 78,9 | p < 0,001 |
| El resto | 0–3/18 | | | 2–3/18 | | p < 0,001 |

- **El clasificador** falla en un solo mensaje, "¿Y en julio?". Lo que tiene que hacer depende del mensaje
  anterior, y el clasificador no ve el historial. Haiku falla en otro mensaje.
- **Sus datos de entrenamiento:** 260 mensajes sintéticos generados con Haiku por US$ 0,02. Se descartaron los
  que se parecían a los del set de evaluación (coseno > 0,9).
- **Su versión ONNX int8** acierta lo mismo que la de torch, con la mitad de RAM (559 MB contra 1.220) y un
  cuarto del disco (129 MB contra 470).
- **Resultado del turno:** el clasificador solo elige la intención. Los datos que necesita cada camino
  (período, unidad, título del reclamo) tendrían que salir de reglas, como en el router por palabras clave de
  `evaluar-agente`. Esa combinación todavía no se midió de punta a punta.

## Formato de la salida estructurada

![Formato](benchmark/graficos/formato.png)

- **Por prompt**, por debajo de 1B el JSON válido cae a entre 0 y 5 % (LFM2) y entre 29 y 56 % (Gemma). Qwen3
  0.6B queda entre 98 y 100 %, pero deriva casi todo.
- **Forzado** queda entre el 94 y el 100 %. Lo que todavía falla son los campos con `pattern`, que el `format`
  de Ollama no aplica: por ejemplo, `periodo="AAAA-MM"`.
- **Router:** también falla `propia: null`, porque producción pide en el prompt "los opcionales van en null" y
  `propia` no es opcional.

## DSPy (corrida B, etapa Haiku)

| Nodo | Sin optimizar (skill actual) | BootstrapFewShot | MIPROv2 light |
|---|---|---|---|
| Router (aciertos sobre 18; sin historial) | 18 | 18 | 17 |
| Redactar (métrica 0–1, validación cruzada de 3 folds sobre 18) | 0,56 | 0,61 | 0,58 |

- **Ruido:** el mismo programa sin optimizar dio 0,58 en una corrida y 0,67 en otra. Haiku y Sonnet 5.5 no
  aceptan `temperature`, así que no son deterministas. Con 6 ejemplos por fold, una respuesta mueve la métrica
  entre 0,08 y 0,17. **Ninguna diferencia es real.**
- **Costo:** US$ 3,5, del que MIPRO se llevó US$ 2,75 entre los dos nodos.
- **Programas compilados:** los del router están en `experimentos/benchmark/dspy/programas/`; los de redactar,
  que llevan texto de documentos reales, en `datos/procesados/benchmark/dspy/`, que está ignorada por git.

## Hallazgos sobre el sistema (fuera de la comparación)

| Hallazgo | Efecto | Dónde |
|---|---|---|
| El tope de salida no llega a Ollama: `langchain_openai` manda `max_completion_tokens` y Ollama 0.40 lo ignora | Un modelo en bucle genera hasta llenar el contexto: el freno de CLAUDE.md §7 no corre para `ollama` | `llm.py` |
| llama.cpp lanza un hilo por cada 2 núcleos que ve (8 de 16), no según el límite del contenedor | Con 4 CPUs, la lectura de la entrada cae 4 a 5 veces (Qwen3 0.6B: 45 contra 208 tokens/s; LFM2 350M: 114 contra 605) | Configuración de la VM: `num_thread` = vCPUs |
| El contexto por defecto de Ollama en CPU es 4.096, y la consulta más larga pide unos 10.400 tokens | Trunca sin avisar en versiones viejas, o rechaza con un 400 | `num_ctx` ≥ 16.384 |
| La instrucción "los opcionales van en null" choca con campos `bool` obligatorios | `router_invalido` y deriva | `llm.py` (`_estructurado_por_prompt`) |
| `preguntar` lanza ValueError si `redactar` devuelve un JSON inválido | Dentro de `atender` se captura; la evaluación por `preguntar` se cae | `consulta/grafo.py` |
| Con tsvector, la sección correcta llega al top 3 en 37 de 62 preguntas no derivables, y en 5 de 16 indirectas | Techo común a todos los modelos | Búsqueda (ya anotado en TODO 1.2) |
| Las preguntas de expensas que nombran el mes ("junio de 2026") no encuentran "Expensas 2026-06" | Fallan casi todas | Búsqueda |

## Desvíos del plan

- **Lista de modelos:** cambió dos veces el 28/11 para bajar a menos de 2B, con el objetivo de que el modelo
  corra rápido en memoria, al estilo de parakeet. Gemma 3 4B, Qwen3-4B, LFM2.5-1.2B, lfm3-1.7b y mnn-pocket
  quedaron afuera antes de correr.
- **Vía sin chat:** se agregó el 28/11, por pedido del grupo.
- **Umbral del reranker:**
  - con 0, el reranker no encontraba respaldo en 18 preguntas, 10 de ellas con la sección correcta a mano;
  - en dev, las preguntas que deben derivar tienen como máximo −2,5 y varias con respuesta quedan entre −2,4 y
    −1,3;
  - se fijó en **−2,2**, mirando dev. Las corridas con 0 quedaron en `benchmark/umbral0/`.
- **Tope de salida:** 2.048 tokens en vez de los 16.000 de producción, porque en CPU un bucle con ese tope
  tarda decenas de minutos sin cambiar el resultado.
- **Contexto:** se subió de 8.192 a 16.384 después de la primera cola, porque Qwen rechazó una consulta de
  8.375 tokens. Las corridas que extraen con chat se repitieron todas con 16.384.
- **Latencias:** las de este archivo se midieron con otros procesos en la máquina; son orden de magnitud. Las
  definitivas salen de la corrida D.

## Costo de esta etapa

| Concepto | US$ |
|---|---|
| Haiku en las corridas A: consulta, consulta con reranker y router, más la corrida para guardar ejemplos | unos 0,10 |
| Generación de los 260 mensajes sintéticos (dos veces) | 0,04 |
| DSPy, etapa Haiku (con Sonnet como maestro y juez) | unos 3,5 |
| **Total** | **unos 3,6**, de los 30 del tope |

## Finalistas fijados antes de ver test (29/11)

Test se corre con todas las configuraciones para mostrar el panorama, pero la decisión se toma solo entre estos
finalistas, elegidos con los resultados de dev en CPU. Si el ganador se eligiera mirando test, el número de test
quedaría inflado por la elección, igual que en dev.

| Tarea | Finalista local | Contra |
|---|---|---|
| Consulta | Qwen3 1.7B, salida forzada, `extraer` con cross-encoder (umbral −2,2, hasta 3 citas) | Haiku |
| Router | Clasificador e5-small + regresión logística (ONNX int8) | Haiku |

- Se aplica la regla de decisión del plan, sin cambios.
- Si un finalista no la cumple en test, la tarea sigue con Haiku. No se toma al segundo de test en su lugar.
- Esta sección se escribió con la cola de test ya en marcha (en GPU), pero antes de abrir cualquier resultado de
  test. Tampoco se miraron todavía los resultados de dev repetidos en GPU: si ordenan distinto, se informa, pero los
  finalistas no cambian.
- Queda para una iteración siguiente: probar más citas en el cross-encoder (k de 2 a 5) y mejorar la búsqueda, que
  encuentra la sección correcta en 37 de las 62 preguntas con respuesta. Las dos cosas se ajustan en dev.

## Test (corrida C, 29/11)

- Corrió una vez por configuración, después de fijar los finalistas. Los modelos locales corrieron en la GPU de la
  PC (RTX 4060 Ti, `docker-compose.gpu.yml`); Haiku, por la API. El clasificador del router, en CPU con ONNX
  (`sin_chat/router/evaluar_onnx.py`, que reproduce el 17 de 18 de dev antes de correr test).
- Antes, dev se repitió en GPU para que dev y test se midan igual. El finalista de consulta dio lo mismo que en
  CPU (19 de 39). Otros se movieron 2 preguntas (LFM2 700M con reranker, de 17 a 15; LFM2 350M con reranker, de
  16 a 18): CPU y GPU suman en distinto orden y a veces cambia un token. Con 39 preguntas eso es ruido.
- En GPU solo vale la calidad. Los segundos y el costo de los locales de esas tablas no representan la VM.

### Consulta (39 preguntas: 31 con respuesta y 8 que deben derivar)

| Configuración | Dev | Test | IC 95 % test | Deriva de más | Deriva de menos | JSON válido | McNemar p |
|---|---|---|---|---|---|---|---|
| Haiku 5.5 | 23/39 | 16/39 | 26–56 % | 13 | 3 | 100 % | — |
| Haiku 5.5 + reranker | 16/39 | 17/39 | 28–59 % | 17 | 1 | 100 % | 1,00 |
| **Qwen3 1.7B forzada + reranker (finalista)** | 19/39 | **15/39** | 23–54 % | 14 | **2** | 100 % | **1,00** |
| LFM2 700M forzada + reranker | 15/39 | 14/39 | 20–51 % | 19 | 2 | 100 % | 0,73 |
| LFM2 350M forzada + reranker | 18/39 | 17/39 | 28–59 % | 18 | 1 | 96 % | 1,00 |

Dev de los locales en GPU. Tabla completa en `benchmark/tablas-test-gpu.md`.

| Regla del plan | Haiku | Finalista | Cumple |
|---|---|---|---|
| Correctas ≥ Haiku − 5 puntos, McNemar no en contra | 41 % | 38 % (−2,6), p = 1,0 | Sí |
| Derivaciones de menos ≤ Haiku | 3 | 2 | Sí |
| Fallas de formato ≤ 2 % | — | 0 % | Sí |
| p95 ≤ 20 s en la VM | — | 9 s en la CPU simulada (dev) | Falta la VM |

### Router (18 mensajes)

| Configuración | Dev | Test | Directos | Indirectos | McNemar p |
|---|---|---|---|---|---|
| Haiku 5.5 | 17/18 | 17/18 | 7/8 | 10/10 | — |
| **Clasificador e5 ONNX (finalista)** | 17/18 | **14/18** | 7/8 | 7/10 | 0,38 |
| Qwen3 1.7B forzada | 12/18 | 13/18 | 7/8 | 6/10 | 0,22 |

- El finalista no cumple el primer criterio: 78 % contra 94 % de Haiku, 17 puntos abajo. La tarea sigue con
  Haiku. No se toma al segundo de test: la sección de finalistas lo descarta.
- Es lo único que se entrenó, y es lo que más cayó de dev a test. En dev empataba con Haiku: sin test se habría
  recomendado reemplazarlo.

### Lecturas

- **Todo bajó de dev a test, Haiku incluido** (de 23 a 16). Test tiene menos preguntas donde la búsqueda encuentra
  la sección (24 contra 29), y las diferencias caen dentro de intervalos de unos 30 puntos de ancho.
- **Haiku con el cross-encoder** saca 17 de 39 y contesta 1 pregunta que debía derivar, contra 16 y 3 de Haiku
  solo, por US$ 0,12 cada 1.000 consultas en vez de 0,87. No era una pregunta del plan: queda como hipótesis para
  la iteración siguiente.
- **Lo que no dice:** 39 y 18 casos solo detectan diferencias grandes. "Sin diferencia significativa" no es
  "iguales".

## Pendiente

1. ~~El juez (Sonnet a ciegas) sobre las respuestas de dev~~: corrido el 30/11 sobre los dos finalistas de consulta
   (40 juicios, US$ 0,23; resultados en `2026-11-30-informe-tecnico-modelos.md`). `Juicio` pasó de `ge/le` a
   `Literal[1..5]`, y el juez lee los originales sin tapar. Falta puntuar a mano la planilla de 25
   (`datos/procesados/benchmark/originales/juez-manual-dev.csv`) y medir cuánto coincide con el juez.
2. DSPy con Qwen3 1.7B y LFM2 700M (+ reranker) en redactar y en el router.
3. Las variantes de DSPy que mejoren en dev, una vez en test.
4. La corrida D: latencia y RAM en la VM, o en esta PC con todo lo demás quieto si no hay acceso a la VM.
5. El costo real de la VM por hora, para reemplazar el supuesto de US$ 0,10.
6. La recomendación por tarea con la regla del plan, y el resumen en `docs/resultados.md`.
