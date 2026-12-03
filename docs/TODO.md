# TODO

Armado el 27/11/2026 a partir de:

- la calificación del QA de la ronda 5 con Manzanares: 47 preguntas, con 31 correctas, 3 parciales, 12 que
  derivaron cuando debían responder, 0 incorrectas y 1 dato de prueba inconsistente;
- los pendientes anotados en `docs/evaluaciones/2026-11-24-manzanares.md`, `docs/diseno/README.md`,
  `docs/observabilidad.md`, `docs/evaluaciones/2026-11-21-plan-agente.md`, `docs/informe.md` y el README.

La entrega es la primera semana de diciembre y la exposición, el 10 u 11/12.

- **Prioridades:**
  - **P1:** antes de la entrega;
  - **P2:** si hay tiempo;
  - **P3:** después del TP.
- **Al cerrar una tarea:** tildarla, anotar la fecha y sumar el caso al set de regresión.

## 1. Lo que encontró el QA (ronda 5)

Los ids son de `datos/entrada/doc-manzanares/evaluacion/preguntas.csv`. Esa carpeta está fuera de git: la
descripción de cada caso va acá.

### 1.1 Actas escaneadas: derivan 8 de las 12

- [ ] **P1. Preguntas de resumen sobre un acta.**
  - Casos:
    - "resumime el acta del 12/12/2023" (A01);
    - "qué temas se trataron en enero de 2024" (V26);
    - "qué se aprobó sobre la indemnización en agosto de 2023" (A02).
  - Problema: la búsqueda devuelve secciones sueltas y el modelo no junta 3 citas que alcancen.
  - Idea: si la pregunta nombra un acta por fecha o pide un resumen, traer el documento entero, o todas sus
    secciones, en vez de k secciones.
- [ ] **P1. Comparar dos actas** (A03, la portería entre agosto de 2023 y enero de 2024): hay que recuperar un
  documento por cada fecha nombrada.
- [ ] **P2. Datos puntuales de un acta.**
  - Casos:
    - "a qué hora empezó la asamblea del 12/12/2023" (V18);
    - "cuándo era la asamblea reprogramada en agosto de 2023" (V30);
    - "cuándo hay asamblea" (V03).
  - Revisar qué secciones devuelve el buscador antes de tocar el prompt.
- [ ] **P2. Errores de lectura del escaneo que llegan a la cita.**
  - En A04 la cita copia la fecha "29/03/2023", que en realidad es el 29/08, y otro apellido.
  - Además, el encabezado del acta del 29/08/2023 dice "29 de Marzo".
  - Hay que revisar a mano la transcripción de las actas de Manzanares, como ya está pendiente para las de
    Mercedes 274.

### 1.2 Búsqueda: vocabulario y forma de preguntar

- [ ] **P1. Sinónimos o embeddings.**
  - "perro" no encuentra "animales" (V19) y "no puedo ir a la asamblea" no encuentra "carta poder" (V21).
  - Hay que medir contra el baseline con `make evaluar-consultas` antes de decidir. En test, palabras clave le
    ganó a `tsvector` (0,917 contra 0,583 de recall@3).
  - Las opciones están en orden de costo:
    1. una lista chica de sinónimos del dominio;
    2. pesos por título;
    3. embeddings con pgvector, con un modelo multilingüe chico, por ejemplo `multilingual-e5-small`.
- [ ] **P1. Mismo dato, otra pregunta.** "cuál es el presupuesto de la obra" deriva (V04), pero "cuánto salió"
  responde.
- [ ] **P2. Preguntas que cruzan documentos** (V31, si la portería puede ser un consultorio): necesita el reglamento
  y un acta en la misma respuesta.
- [ ] **P2. Respuestas de lista incompletas.**
  - Casos:
    - trabajos del presupuesto, donde lista solo una parte (V05);
    - requisitos para una obra en la unidad, que omite la autorización de la asamblea y el profesional
      matriculado (A06).
  - Con 3 citas no entra una lista larga. Probar más citas cuando la pregunta pide "qué requisitos" o "qué
    trabajos".
- [ ] **P1. Sumar los 12 casos que derivan como regresión.** Llevarlos a `datos/evaluacion/preguntas.csv` sin
  datos personales, o como tests con documentos inventados en `sembrar-demo`.

### 1.3 Expensas en `/consultar`

- [ ] **P1. Importes en `/consultar`** (A11): la administración pregunta cuánto paga la 4-B en octubre de 2025 y
  la pantalla deriva, porque solo busca en documentos.
  - Opción a: pasar la pregunta por el router, como el chat, pero sin crear la solicitud.
  - Opción b: detectar unidad y período y consultar por SQL.

### 1.4 Datos de prueba

- [ ] **P1. Unidad de la vecina de prueba** (V34): está cargada en el 7-F, que no existe en la liquidación
  sintética (de 1-A a 7-D). Cambiarle la unidad o sumar el 7-F a la liquidación.
- [ ] **P1. Limpiar Manzanares.** Las rondas 3 a 5 dejaron 38 derivaciones y 9 reclamos. Respaldar
  (`make respaldar`) y decidir si se borran.
- [ ] **P2. Reingestar con Haiku.** 8 documentos de Manzanares siguen estructurados por Gemini; con Haiku solo se
  reprocesaron los que fallaron. Reingestarlos con `--forzar`, para que la evaluación use un solo modelo.

## 2. Errores del proveedor y robustez (hallazgos del 24/11)

- [ ] **P1. Cortar enseguida con un 429 de cuota diaria.** Hoy se reintenta unos 37 s antes de fallar, y un límite
  diario no se resuelve reintentando.
- [ ] **P1. Un error del proveedor no tiene que crear una derivación.**
  - Pasó en las rondas 1 y 2: dejaron 70 solicitudes en la bandeja, que después se borraron.
  - El vecino tiene que ver "probá más tarde" y el turno registrarse como `error`.
- [ ] **P2. Cola de cargas.** Vive en el proceso web (`shortcut:` en `web/cargas.py`): un reinicio pierde lo
  pendiente y solo sirve para una instancia. Como mínimo, al arrancar, marcar como fallidas las cargas que
  quedaron a medias.
- [ ] **P2. Avisar cuando termina una carga**, por mail o mensaje. No hay SMTP; hoy el estado solo se ve en
  Documentos.
- [ ] **P1. El tope de salida no llega a Ollama** (benchmark, 28/11).
  - `langchain_openai` manda `max_completion_tokens` y Ollama 0.40 lo ignora, así que un modelo en bucle genera
    hasta llenar el contexto y el freno de CLAUDE.md §7 no corre.
  - Arreglo: en `llm.py`, para `ollama`, `extra["extra_body"] = {"max_tokens": ...}`.
- [ ] **P1. `preguntar` lanza ValueError si `redactar` devuelve un JSON inválido**, en vez de derivar. Dentro de
  `atender` se captura, pero la evaluación por `preguntar` se cae. Lo encontró el benchmark del 28/11.
- [ ] **P2. "Los opcionales van en null" choca con campos obligatorios** (`propia: bool` en `SalidaRouter`). Pasa
  con la salida estructurada por prompt (`ollama`, `openrouter`): termina en `router_invalido`.
- [ ] **P2. Si se despliega un modelo local en la VM: fijar `num_thread` igual a las vCPU y `num_ctx` ≥ 16.384.**
  - llama.cpp lanza 8 hilos aunque el contenedor tenga 4 CPUs, y eso hace la lectura de la entrada 4 a 5 veces
    más lenta.
  - El contexto por defecto en CPU (4.096) no alcanza para la consulta más larga, de unos 10.400 tokens.

## 3. Integración con las otras ramas

- [ ] **P1. Traer `origin/mlflow/trazas-y-evaluacion`.** Ya está mergeada en `exp/benchmark-modelos` (28/11), con
  conflictos solo en docs; falta en `feat/diseno-web`. Tiene 9 commits nuevos que no están en `feat/diseno-web`
  y resuelven pendientes de esta lista; no hay que rehacerlos:
  - `consorcio evaluar-agente`, con el set de 36 mensajes y el baseline por palabras clave;
  - MLflow fijado en la 3.18;
  - datos personales tapados en las trazas, que es la opción B de `docs/observabilidad.md`.
- [ ] **P1. Abrir un PR de `feat/diseno-web` contra `main`** y revisarlo con el equipo. Esta rama le lleva 47 commits
  a `origin/main`.

## 4. Evaluación y costos (para el informe)

- [x] **P1. Evaluación del agente** según `docs/evaluaciones/2026-11-21-plan-agente.md`: correr `evaluar-agente`
  en dev y después una sola vez en test, sin ajustar nada mirando test.
  - Dev corrido el 29/11 con gemini-3.5-flash-lite (`docs/evaluaciones/2026-11-29-agente-dev.md`) y tres veces con
    Claude Haiku 5.5 (`2026-11-29-agente-dev-haiku.md`): la intención acierta 18 de 18 en las tres; la única fila
    inestable es la 2. Test corrido una vez con Haiku 5.5 (`2026-11-29-agente-test.md`): intención 17 de 18
    (palabras clave 10), resultado 14 de 18, cero cruces. Informe §8.2 y §9 completos.
  - [x] Fila 4: router 0.1.5, un gasto que se repite todos los meses es `expensas` aunque pregunten "cuánto
    salió" (primera vuelta de `/ciclo-dev aplicar`, 29/11). La corrida no prueba el efecto, porque la fila ya
    había acertado antes del cambio. Probar los dos caminos en el grafo (expensas y documentos) queda como
    mejora de fondo.
  - La fila 2 ("perro") responde solo porque el router agrega "según el reglamento" y esa palabra coincide con la
    demo. Sigue siendo el problema de sinónimos de la sección 1.
  - [ ] **P2.** El router agrega palabras que el vecino no dijo al reescribir la pregunta ("según el reglamento del
    consorcio"), aunque el prompt lo pide evitar. Hoy ayuda por casualidad; con documentos reales puede traer
    secciones equivocadas.
  - [ ] **P1.** Con Haiku, `redactar` agrega explicaciones propias y la cuota de palabras ajenas (25 %) las frena.
    En test, las 3 preguntas de reglamento derivaron por eso, con el router y la búsqueda bien. En dev apareció
    1 vez en 3 corridas. Trabajarlo en dev, con mensajes de reglamento nuevos y sin mirar las filas de test:
    medir cuántas respuestas correctas frena la cuota antes de cambiar la cuota o el prompt de `redactar`.
  - [x] Ciclo de diagnóstico y corrección (`/ciclo-dev`): primera vuelta real de `diagnosticar` y de `aplicar`, 29/11.
    Una corrida por ciclo no ve las filas inestables: la comparación fila por fila puede dar un falso "empeora".
- [x] **P1. Evaluación de consultas en test** con un modelo real: corrida única con Haiku 5.5 el 29/11, sobre
  Mercedes 274 ingerido con Gemini (`docs/evaluaciones/2026-11-29-consultas-test.md`). Recall@3 0,50 contra
  0,58 del baseline y 3 de 13 correctas según el medidor. Informe §8.1.
- [ ] **P1. Calibrar la cuota de palabras ajenas (25 %) con Haiku.** Medida el 30/11 con el control anterior: sugería 0,40, no aplicado (`2026-11-30-calibracion-cuota.md`). Hay que repetirla con el control de palabras de contenido que quedó en `main`.
  palabras (test del agente: 3 de 3 en reglamento). La regla 0.3.1 de `redactar` se probó y se revirtió
  (`2026-11-29-diagnostico-consultas-dev.md`). Hacen falta varias corridas de dev con y sin el cambio. Es un
  umbral con historia: lo decide Jess.
- [ ] **P1. Datos personales en la consulta.** En test, la pregunta trampa (un DNI) no derivó: no dio el DNI,
  pero respondió con un dato relacionado. La consulta tendría que derivar cuando se pide un dato personal.
- [ ] **P2. Palabras partidas por guion en los escaneos.** Dejan citas cortadas (pregunta 21 de dev).
- [ ] **P2. El medidor de consultas depende del resumen que escribe la ingesta.** Con otro modelo, una
  respuesta correcta puede no contar (pregunta 1 de dev).
- [x] **P1. Costo y latencia por tarea** (informe §9, 30/11): agente y consulta con Haiku 5.5 (unos 0,0004 y
  0,0009 USD por mensaje y consulta; 1 y 2,7 s), e ingesta por documento y por método con Gemini (0,0028 USD por
  página en promedio; lo escaneado con visión cuesta más).
- [ ] **P2. Contrastar el tope de gasto con una factura real** del proveedor.
- [ ] **P2. Juez automático:** otro modelo que revisa si la respuesta se apoya en la fuente, más casos de prueba
  armados con las revisiones de la administración.
- [ ] **P1. Terminar el benchmark de modelos** (`docs/evaluaciones/2026-11-29-benchmark-modelos.md`, sección
  "Pendiente"):
  - juez y planilla manual;
  - DSPy con los locales;
  - ~~test una vez por configuración~~ (hecho el 29/11: la consulta pasa con Qwen3 1.7B y el cross-encoder, el
    router sigue con Haiku);
  - latencia en la VM;
  - recomendación por tarea.
- [ ] **P2. Probar Haiku con el cross-encoder en la consulta.** En test sacó 17 de 39 contra 16 de Haiku solo, con
  menos respuestas a preguntas que debía derivar y unas 7 veces menos costo. Ajustar en dev (k de citas, umbral) y
  medir en un test nuevo.
- [ ] **P1. Experimento LoRA del router** (`docs/evaluaciones/2026-11-29-lora-router.md`):
  - el grupo revisa el set v2 (`2026-11-29-revision-router-v2.md`) y recién ahí se corre test con los finalistas;
  - [x] P3: exportar el Qwen base con el mismo Q4_K_M y probar Q8 o penalización de repetición contra el bucle en
    `unidad`. Lo arregla el Q4_K_M con imatrix del dominio (`2026-11-29-papers-router.md`);
  - test lo decide el owner; la candidata nueva es el LoRA Q4_K_M con imatrix, solo y como respaldo de e5;
  - P2: correr de verdad en dev el híbrido e5 → LoRA con imatrix (hoy está simulado);
  - P2: `enum` con las unidades del consorcio en el schema del router: Ollama no aplica `pattern` ni `maxLength` dentro
    de `anyOf`;
  - P3: dev de 100 a 200 mensajes para el IC del error de e5 y para entrenar un selector de rescates.
- [ ] **P1. Costo por hora de la VM**, para el costo por consulta de los modelos locales. Hoy se usa un supuesto
  de US$ 0,10/h.

## 5. Informe y exposición

`docs/informe.md` tiene secciones marcadas "Falta". Completar:

- [ ] **P1. §1 Problema:** si apuntamos a consorcios chicos o a administraciones profesionales.
- [ ] **P1. §2 Por qué un modelo de lenguaje:** completar la comparación y sumar algunos papers.
- [ ] **P1. §4 Datos:** dejar el estado actual (OCR hecho, liquidaciones en tablas, preguntas armadas).
- [ ] **P1. §5 Cómo funciona:** diagrama, elección de modelos y orden de construcción. Se puede tomar de
  `docs/poc.md`.
- [ ] **P1. §6 Búsqueda y §7 Expensas:** se completan con lo que está construido.
- [ ] **P1. §8 Evaluación y §9 Costos:** con los resultados de la sección 4 de este TODO.
- [ ] **P1. §10 Límites y próximos pasos:** la sección 1 de este TODO es la base.
- [ ] **P1. Presentación** y guion de la demo en vivo.
- [ ] **P1. Integrantes** en el README.

## 6. Privacidad del repo público

- [ ] **P1. Muestra sanitizada en `datos/`.** `datos/` tiene datos personales reales de Mercedes 274 y la consigna
  pide una muestra sanitizada para replicarlo. Decidir qué se reemplaza por sintético antes de la entrega.
- [x] **P1. Decisiones de MLflow.** Las tomó el grupo el 27/11 (`docs/observabilidad.md`, "Decisión del grupo"):
  trazas con los datos personales tapados (opción B, hecho el 28/11); quién entra no se define en este trabajo
  (MLflow solo en `127.0.0.1`); la ingesta sigue subiendo `texto.md` y `extraccion.json` completos; las trazas
  viejas las borra cada integrante con `make borrar-trazas`.
- [ ] **P1. Rotar la clave de Anthropic** que se usó en las pruebas del 25/11. Se pasó solo al proceso, pero quedó
  en un archivo local de la sesión.
- [ ] **P1. `datos/evaluacion/preguntas.csv` id 9** tiene en `respuesta_esperada` los nombres reales del consejo.
  En `preguntas_benchmark.csv` ya se reemplazaron. Corregir el CSV no los saca del historial de git.

## 7. Web: pendientes de diseño (`docs/diseno/README.md` §7)

- [ ] **P2. Pantalla de vecinos y unidades:** hoy se cargan con `make alta-unidades`.
- [ ] **P2. "Olvidé mi contraseña":** necesita SMTP.
- [ ] **P2. Etapas de progreso** al cargar un PDF.
- [ ] **P2. Respuestas que nombran "la cita 1":** la redacción le habla al vecino de citas que no ve. Ajustar `skills/consulta/SKILL.md` (subir `version:`).
- [ ] **P3. Agrupar también en el panel las preguntas iguales de varios consorcios** y mostrar el motivo de la certeza baja en Revisar.
- [ ] **P2. Tarjeta de expensas en el chat.**
- [ ] **P3. Datos para las tarjetas del CRM que faltan:** series semanales y últimas revisiones.
- [ ] **P3. Nombre y logo definitivos.**

## 8. Fuera de esta etapa

- [ ] **P3. Facturas:** extraer los datos y compararlos contra el listado de gastos de agosto, que es el ground
  truth.
- [ ] **P3. Proveedores:** búsqueda por rubro y comparación de presupuestos.
- [ ] **P3. WhatsApp:** necesita número de negocio, verificación de Meta y un webhook público.
- [ ] **P3. Telegram por el router:** hoy está congelado.
- [ ] **P3. Tabla de unidades de Mercedes 274.**
