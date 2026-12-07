# Plan del benchmark de modelos (fijado el 28/11/2026)

Qué se compara, cómo se mide y con qué regla se elige, escrito **antes** de correr, como los planes
anteriores de esta carpeta. Los resultados van en `2026-11-XX-benchmark-modelos.md` y los JSON en
`benchmark/`. Rama: `exp/benchmark-modelos`, que trae `evaluar-agente` de `mlflow/trazas-y-evaluacion`.
Esta etapa no cambia el código de producción: si un modelo gana una tarea, enrutar por tarea es una
decisión posterior.

## Pregunta

¿Puede un modelo chico, cuantizado y gratis por llamada, corriendo en la VM sin GPU, hacer las tareas que
hoy hace Claude Haiku 5.5 con una calidad aceptable? Si puede, ¿desde qué volumen de consultas conviene?
¿La optimización de prompts con DSPy achica la diferencia?

## Tareas

Las dos llamadas de texto que más se repiten en uso normal (la ingesta pasa una vez por documento):

| Tarea | Qué hace el modelo | Cómo se corre |
|---|---|---|
| **Consulta** | `extraer` (hasta 3 citas textuales) y `redactar` (la respuesta a partir de las citas verificadas) | `evaluar_generacion` de `consulta/evaluar.py` con el set ampliado |
| **Router** | Una llamada `SalidaRouter`: camino más datos (período, unidad, título del reclamo) | `consorcio evaluar-agente` con `mensajes_agente.csv` (36 mensajes, demo) |

Quedan fuera la ingesta (`estructurar`, liquidaciones) y el OCR. Los modelos especializados de extracción y
OCR (NuExtract, PaddleOCR-VL) usan otro formato de prompt y van a una etapa aparte.

## Modelos (Haiku y 4 locales)

Los locales corren con Ollama dentro del `docker-compose`, en CPU, como GGUF bajados de Hugging Face
(`ollama pull hf.co/<repo>:<quant>`). Entran por el proveedor `ollama` que ya existe, sin cambios de
código, y piden la salida estructurada por prompt (`ESTRUCTURADO_POR_PROMPT`).

| # | Modelo | Parámetros | Cuantización | Por qué está |
|---|---|---|---|---|
| 0 | Claude Haiku 5.5 (API) | — | — | La referencia: lo que se usa hoy |
| 1 | Qwen3-1.7B | 1,7B | Q4_K_M | El techo: si ninguno de menos de 1B alcanza, mide cuánto falta. Híbrido: se corre sin razonamiento |
| 2 | Qwen3-0.6B | 0,6B | Q4_K_M | La misma familia a un tercio del tamaño |
| 3 | LFM2-700M (Liquid AI) | 0,7B | Q4_K_M | Arquitectura pensada para CPU |
| 4 | LFM2-350M (Liquid AI) | 0,35B | Q4_K_M | La misma familia a la mitad |
| 5 | Gemma 3 270M IT | 0,27B | Q4_K_M | El más chico. Google lo publica como base para ajustar a una tarea puntual |

El objetivo es que un modelo responda **casi al instante en CPU y con poca RAM**, como
parakeet-tdt-0.6b-v3 en voz a texto. Por eso el rango quedó por debajo de 1B, con un solo techo de 1,7B. La
lista cambió dos veces el 28/11:
- primero salió Gemma 3 4B y entraron lfm3-1.7b y mnn-pocket;
- después salieron Qwen3-4B, LFM2.5-1.2B, lfm3-1.7b y mnn-pocket.

Las dos versiones anteriores quedan en el historial de git.

- Los repos exactos se fijan al bajarlos y se anotan aquí con su hash.
- Pleias-RAG-1B queda fuera: responde con su propio formato de citas y pide un adaptador. Se reconsidera si
  la consulta resulta ser el cuello de botella.
- En los modelos Qwen3 se apaga el modo de razonamiento (`/no_think`), para que el costo y la latencia
  sean comparables.

## Sets

- **Consulta.** `datos/evaluacion/preguntas_benchmark.csv`: las 26 de `preguntas.csv` más unas 50 nuevas,
  con las mismas columnas y dos más:
  - `tipo`: `directa`, `indirecta` (sin las palabras del documento), `trampa` (debe derivar: datos de otra
    unidad o personales) y `sin_respuesta` (el tema no está en los documentos: debe derivar).
  - `respuesta_esperada` completa, para el juez.

  Sobre Mercedes 274, que tiene más documentos. Las genera Claude mirando las secciones de la base,
  **ustedes revisan las etiquetas antes de la primera corrida** y desde ahí quedan fijas. La partición es
  dev/test 50/50, estratificada por tipo y documento.
- **Router.** `mensajes_agente.csv` tal como está: las etiquetas ya están revisadas y fijas (bitácora 23/11).
- **Regla de test** (la misma de `2026-11-21-plan-agente.md`): DSPy y cualquier ajuste miran solo dev. Test
  se corre una vez por configuración, al final. Para el router hay que coordinar con la corrida de test
  prevista para el 29/11.

## Métricas por respuesta

| Métrica | Cómo se calcula |
|---|---|
| Correcta | `correcta` de `evaluar_generacion`: deriva si debía, y si no, responde desde la fuente correcta |
| Correcta con buena búsqueda | La misma tasa, pero solo sobre las preguntas en que la búsqueda trajo la sección correcta en el top 3, más todas las que deben derivar. Aísla al modelo de la búsqueda: el 28/11, tsvector encuentra la sección en 37 de las 62 preguntas no derivables, y eso le pone a todos los modelos el mismo techo |
| Derivación | Matriz derivó / no derivó contra debía / no debía. Se informan **derivaciones de más** (trabajo extra para la administración) y **de menos** (contestó lo que no debía: es la grave) |
| Cita verificada | Lo que ya mide el verificador. Una cita inventada es imposible por diseño, pero cuenta cuántas descarta |
| Coherencia con lo consultado | Juez **Claude Sonnet 5.5**, a ciegas (no sabe qué modelo respondió), con una rúbrica de 1 a 5 en tres ejes: responde lo que se preguntó, es fiel a la cita y es clara. Se valida contra 25 respuestas puntuadas a mano (concordancia: kappa ponderado) |
| Largo | Palabras de la respuesta, y su cociente contra `respuesta_esperada` |
| Fallas de formato | Tres niveles por llamada: (a) el JSON se puede parsear, (b) pasa la validación de pydantic y (c) es correcto para la tarea. Separarlos distingue "no sabe escribir JSON" de "llena mal un campo". El `format` de Ollama no aplica `pattern` ni `max_length`, así que con la estructura forzada lo que falla es (b): con mnn-pocket, en la prueba de humo del 28/11, quedó `unidad="mascotas"` y eso en producción termina en `router_invalido` y deriva. Las respuestas cortadas por el límite de tokens (`finish_reason=length`) se cuentan aparte, porque en los modelos que razonan las agota el razonamiento y no son un error de formato |
| Router | Acierto de intención y de resultado, directo contra indirecto, por camino, derivaciones de más y de menos (salida de `evaluar-agente`) |
| Tokens | De entrada y de salida, por nodo (`Contador`), y tokens por segundo de generación |
| RAM pico | El máximo de `docker stats` del contenedor `ollama` durante la corrida, sin GPU |
| Latencia | Segundos por consulta y por llamada: mediana y p95. **Se mide en la VM.** La calidad puede medirse en otra máquina, porque con temperatura 0 la salida no depende del hardware |
| Costo por consulta | Haiku: los precios de `config.py`. Local: costo por hora de la VM × segundos por consulta. Se informan las dos cosas, la marginal (0 USD) y la de capacidad |

## Vía sin chat (aparte de los 5 modelos)

Parakeet es rápido porque no escribe la salida token por token. Dos de las tres llamadas admiten lo mismo:

| Tarea | Modelo | Cómo |
|---|---|---|
| Router | `intfloat/multilingual-e5-small` (118M) y una regresión logística | Clasifica la intención entre las 6 posibles. Los datos que necesita cada camino (período, unidad) salen de reglas, como en el baseline por palabras clave de `evaluar-agente`. Se entrena con unos 300 mensajes sintéticos generados por un LLM, sin datos personales, y se mide contra `mensajes_agente.csv`. Esos mensajes no se usan para entrenar |
| Extraer citas | `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` (118M) y, si no alcanza, `BAAI/bge-reranker-v2-m3` (568M) | Parte en frases las 3 secciones que trajo la búsqueda, las ordena por relevancia contra la pregunta y se queda con las 3 primeras que superan un umbral. Si ninguna lo supera, deriva. Las citas son literales por construcción. Después redacta el mismo modelo de chat de cada configuración, y así se mide `extraer=reranker` contra `extraer=llm` |

Se miden con las mismas métricas. En el router no hay niveles de formato, porque no hay JSON. Las
dependencias (`sentence-transformers` con torch para CPU) van en `experimentos/benchmark/requirements.txt`
y no en `pyproject.toml`. El umbral del reranker y el clasificador se ajustan solo con dev.

## Variante: estructura forzada

En los modelos de menos de 2B, forzar la estructura separa "no entiende la tarea" de "no sabe escribir el
JSON". Por eso cada modelo local se corre de dos maneras:

- **por prompt**: el JSON Schema va en el prompt, como hoy en producción;
- **forzada**: el schema de pydantic se pasa como `format` o `response_format` a Ollama, que restringe la
  generación con una gramática.

La variante forzada se arma en el script del experimento, sin tocar `llm.py`. Si gana, pasarla a producción
se decide después, junto con el enrutamiento por tarea.

## Optimización con DSPy

Va en `experimentos/dspy/` (fuera de `src/`) y con `dspy` como dependencia opcional, para que la imagen de
producción no cambie.

1. **Programa.** Tres firmas que copian las llamadas actuales: `ExtraerCitas(pregunta, secciones) →
   citas`, `Redactar(pregunta, citas) → respuesta` y `Rutear(mensaje, historial) → SalidaRouter`. Las
   instrucciones iniciales son las del `SKILL.md` actual, así que el punto de partida es la base.
2. **Métrica** (en código, salvo un eje):
   - 0,4 × correcta;
   - 0,2 × cita verificada (se usa la misma función de verificación);
   - 0,2 × derivación correcta;
   - 0,2 × coherencia del juez normalizada.

   Para el router, la métrica es acierto de intención más acierto de los datos.
3. **Optimizador.**
   - `BootstrapFewShot` como primer paso (barato);
   - después `MIPROv2` en modo `light`, con Sonnet 5.5 proponiendo instrucciones y el modelo local
     ejecutando.
4. **Datos.** Entrena con dev y elige con validación cruzada dentro de dev. Se compara base contra
   optimizado en test.
5. **Salida.** Las instrucciones y los ejemplos optimizados de cada modelo, guardados en JSON. Si se
   adoptan, pasan a una nueva versión del `SKILL.md`, como pide la regla de skills. No se integran en esta
   etapa.

Se optimizan Haiku, los dos mejores modelos locales de la corrida base y el mejor de menos de 2B, si no está
entre esos dos. En los modelos chicos es donde los ejemplos de DSPy suelen rendir más. Optimizarlos todos no
entra en el presupuesto.

## Corridas

| Corrida | Configuraciones | Set |
|---|---|---|
| A. Base | 5 modelos × 2 tareas, prompts actuales | dev (en test recién al final) |
| B. DSPy | Haiku y los 2 mejores locales, optimizados | Entrena con dev |
| C. Final | Las 5 base y las 3 optimizadas, una vez | test |
| D. Latencia | Las configuraciones locales de C, 20 consultas y 20 mensajes cada una | En la VM |

Todo queda en MLflow (un run por configuración, con `modelo`, `tarea`, `variante=base|dspy` y `particion`)
y en `docs/evaluaciones/benchmark/<config>-<particion>.json`. Con eso se reproduce desde el repo.

## Estadística

- Con 35 a 40 preguntas por partición, una pregunta mueve 2,5 a 3 puntos. Se informan cantidades e
  intervalos de confianza al 95 % por bootstrap.
- Para comparar contra Haiku, pregunta por pregunta, se usa la prueba de McNemar sobre los pares.
- Una diferencia no significativa se informa como empate, no como ventaja.

## Informe

`docs/evaluaciones/2026-11-XX-benchmark-modelos.md`, con:

- tabla de KPIs por modelo y tarea;
- gráficos generados por `experimentos/benchmark/graficos.py` en `benchmark/`:
  - calidad contra costo por 1.000 consultas (frontera de Pareto);
  - latencia en cajas;
  - matriz de derivación;
  - base contra DSPy;
  - largo de respuesta;
- el punto de equilibrio: cuántas consultas por mes necesita la VM para costar menos que Haiku;
- la recomendación por tarea.

El resumen pasa a la sección de evaluación y costos de `docs/resultados.md`.

## Regla de decisión (fijada antes de ver resultados)

Un modelo local reemplaza a Haiku en una tarea si cumple todo esto en test:

1. Correctas ≥ las de Haiku − 5 puntos, y McNemar no da una diferencia significativa en contra.
2. Derivaciones de menos ≤ las de Haiku. Contestar lo que debía derivarse no se compensa con nada.
3. Fallas de formato ≤ 2 %.
4. Latencia p95 en la VM: hasta 20 s por consulta y hasta 5 s por mensaje del router.

La regla se aplica **por tarea**: puede ser que el router alcance con 1B y que la redacción necesite 4B. El
resultado principal es **el modelo más chico que cumple, para cada tarea**, con una curva de calidad contra
tamaño y RAM pico. Esa curva es la que alimenta la decisión de enrutar.

Si más de uno cumple, gana el más chico y, si empatan en tamaño, el más barato por consulta en capacidad. Si ninguno cumple, queda Haiku, y el
informe dice cuánto falta y si DSPy lo acercó.

## Presupuesto

Tope: US$ 30.

| Concepto | Estimación |
|---|---|
| Haiku en las corridas | menos de US$ 1 |
| DSPy | unos US$ 8 a 12 (Sonnet proponiendo; los locales no cuestan) |
| Juez Sonnet | unos 600 juicios, US$ 4 a 6 |

Cada script corta solo si el `Contador` pasa los US$ 25.

## Datos sensibles

- El set de consulta corre sobre documentos reales de Mercedes 274. Los locales no sacan nada de la
  máquina; a Haiku y al juez les llega el mismo texto que ya procesa Haiku hoy.
- Los JSON de resultados se guardan en el repo, como `2026-10-26-consultas-*.json`. Antes de commitearlos
  se revisa que no haya nombres de vecinos ni datos de unidades. Si hay, se guarda solo el resumen.
