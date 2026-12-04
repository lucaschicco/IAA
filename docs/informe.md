# Informe – Asistente para consorcios

Una sección por cada cosa que pide la consigna. Lo que dice "Falta" es lo que queda por hacer.

## 1. Problema y usuarios

Consultar la documentación de un consorcio es lento: el reglamento, las actas y la normativa están dispersos, y las respuestas se dan de memoria o tardan días.

Usuarios:
- Propietarios e inquilinos, con preguntas como: ¿puedo tener perro?, ¿quién paga una filtración?, ¿por qué aumentó la expensa?
- La administración, que recibe esas consultas además de cargar gastos y resolver reclamos.

Entrevistamos a un administrador. Lo que más le cuesta:
- la carga de facturas, que es la tarea más repetitiva;
- seguir los reclamos de los vecinos, que se pierden en WhatsApp.

Falta: decidir si apuntamos a consorcios chicos o a administraciones profesionales (los datos que tenemos son de un edificio grande).

## 2. Por qué hace falta un modelo de lenguaje

- Las actas cambian lo que dice el reglamento, así que hay que leer varios documentos juntos.
- Los vecinos preguntan con otras palabras que las del reglamento ("parrilla" vs. "artefactos de combustión").
- Los montos de expensas no los inventa el modelo: salen de una tabla.

## 3. Antecedentes

Mercado: hay productos como CONSO, Adminia y PropietarIA (ver `docs/propuesta/Competidores.xlsx`). Ninguno responde citando el reglamento real del edificio.

Falta: completar la comparación y buscar algunos papers sobre el tema.

## 4. Datos

Todo está en `datos/`. Del consorcio Mercedes 274 (real):

| Qué | Cantidad | ¿Tiene texto? |
|---|---|---|
| Reglamento de copropiedad (10/04/2025) | 1 (60 páginas) | No, escaneado |
| Reglamento de cocheras (12/05/2026) | 1 | Sí |
| Actas de asamblea (2024 a 2026) | 4 (16 páginas) | No, escaneadas |
| Convocatorias a asamblea | 2 | Sí |
| Liquidaciones de expensas (feb a sep 2026) | 8 (unas 16 páginas c/u) | Sí |
| Facturas y comprobantes | 29 | Sí, salvo 1 |
| Listado de gastos de agosto 2026 (del sistema de la administración) | 1 | Sí |
| Comunicados de la administración (jun a sep 2026) | 1 documento | Sí |

El listado de gastos de agosto tiene, para cada gasto, proveedor, número de factura, monto y categoría. Sirve como respuesta correcta para evaluar la carga de facturas.

Normativa pública: modelo de reglamento, manual de prácticas consorciales, leyes 941 y 3254 (todas con texto).

Inventado: listado de proveedores.

Falta:
- OCR del reglamento de copropiedad y las actas (76 páginas) y revisión a mano;
- pasar las liquidaciones a una tabla;
- armar la tabla de unidades y las preguntas de prueba.

## 5. Cómo funciona el sistema

Un asistente al que le escriben los vecinos y la administración. Según lo que llega, hace una de estas cosas:

- **Consultas de reglamento:** busca en los documentos y responde citando la fuente.
- **Consultas de expensas:** trae el dato real de la tabla y explica por qué varió.
- **Carga de facturas y documentos:** la administración sube una factura o una foto; el sistema extrae los datos y la administración los revisa antes de guardarlos.
- **Reclamos:** registra el reclamo, lo asocia a una unidad y permite consultar en qué estado está.
- **Proveedores:** sugiere a quién llamar según el rubro y compara presupuestos.

Las acciones importantes (guardar una factura, contactar a un proveedor) pasan por una bandeja donde la administración aprueba, edita o rechaza. Cuando el sistema no puede verificar una respuesta, deriva a la administración.

Las fuentes de datos que usa cada parte están en `docs/fuentes.md`.

Falta: diagrama, elección de modelos, y definir el orden en que construimos cada parte.

## 6. Búsqueda en reglamento y actas

Falta: todo (se completa al construirlo).

## 7. Consulta de expensas

Falta: todo (se completa al construirlo).

## 8. Evaluación

Idea: un conjunto de preguntas con su respuesta correcta, separado en una parte para desarrollar y otra para el test final. Comparamos el sistema contra alternativas más simples:
- búsqueda por palabras clave, contra nuestra búsqueda;
- un modelo sin acceso a los documentos, contra nuestro sistema.

### 8.1 Consultas: búsqueda y respuestas con cita

Detalle en `docs/evaluaciones/2026-11-29-diagnostico-consultas-dev.md` (dev) y
`docs/evaluaciones/2026-11-29-consultas-test.md` (test).

**Qué se mide.** Las preguntas de `datos/evaluacion/preguntas.csv` son sobre los documentos reales de
Mercedes 274 (13 en dev y 13 en test, con una pregunta trampa en cada partición que pide un dato personal).
Se mide por separado:

- la búsqueda, con recall@3: si la sección correcta está entre las 3 que se recuperan, comparando `tsvector`
  con un baseline de palabras clave;
- la respuesta completa: si respondió, si la cita está verificada en el texto, si la respuesta es correcta y
  si la trampa deriva.

**Configuración.** Los 9 documentos se ingirieron con `gemini-3.5-flash-lite` y las respuestas las da Claude
Haiku 5.5, el modelo de producción. La búsqueda trabaja sobre el título, el tema y el resumen que escribió la
ingesta, así que el recall depende del modelo con el que se ingirió.

**Resultados en test** (corrida única, 29/11):

| | `tsvector` (sistema) | Palabras clave (baseline) |
|---|---|---|
| Recall@3 | 0,50 (6 de 12) | 0,58 (7 de 12) |
| MRR | 0,375 | 0,528 |

Respuestas: 9 de 13 respondidas, todas con la cita verificada; 3 correctas según el medidor. El control de
palabras ajenas derivó 3, y la pregunta trampa no derivó: no reveló ningún DNI, pero respondió con un dato
relacionado. En dev, el mismo sistema da 0,75 de recall con los dos métodos y 6 respuestas correctas de 13
(8 corrigiendo a mano dos casos en los que el medidor buscaba la frase exacta en un resumen escrito por el
modelo).

**La hipótesis no se confirma para la búsqueda.** `tsvector` no supera al baseline en test, como ya había
pasado el 26/10 (0,583 contra 0,917, con la ingesta y las respuestas de `gpt-oss:120b` y la consulta en un
paso). Entre las dos corridas cambiaron a la vez el modelo de ingesta, el modelo de respuesta y la consulta,
así que la caída de 8 a 3 respuestas correctas no se puede atribuir a una sola causa. Que el baseline también
bajara (de 0,917 a 0,58), sin usar ningún modelo al consultar, apunta al índice.

**Lo que se sostiene:** ninguna respuesta tiene una cita inventada. Todo lo que se respondió tiene la cita
verificada en el texto original, y lo que no se pudo respaldar se derivó.

**Qué se intentó en dev.** El diagnóstico encontró que, con Haiku, el control del 25 % deriva respuestas
correctas cuando el modelo agrega comentarios sobre las citas. Una regla nueva en `redactar` (0.3.1) recuperó
3 respuestas, pero otras 2 que estaban bien pasaron a derivar con casi la misma redacción. Se revirtió.
Conclusión: el umbral es frágil con este modelo.

**Calibración del umbral, después de los tests** (30/11, `docs/evaluaciones/2026-11-30-calibracion-cuota.md`).
Con 4 corridas de dev se midió la cuota de 44 respuestas de Haiku: 40 fieles y 4 infieles. Con 0,25 se frenaban
9 de las fieles; con 0,40, 1. Las dos infieles de cuota alta se siguen frenando. Se probó 0,40 en dev: las consultas correctas subieron de 6 a 9 de 13, sin ninguna que empeorara, y el agente
no cambió. Uno de los aciertos nuevos repetía una lectura equivocada de la cita. **No quedó aplicado:** al unir
`main` se conservó el control de Lucas, que cuenta solo palabras de contenido con el umbral en 0,25, y con ese
control la calibración hay que repetirla.

**La corrida oficial de test de consultas es la de Lucas** (`docs/evaluaciones/2026-11-29-consultas-test.json`:
21 preguntas, set ampliado con preguntas escritas sin mirar el sistema, sistema congelado en `dda6b71`, con
veredictos humanos). Los números de test de esta sección son de una corrida anterior con el set de 13 preguntas
(`2026-11-29-consultas-test-set-anterior.json`) y quedan como referencia.

### 8.2 Agente: el router

Detalle en `docs/evaluaciones/2026-11-21-plan-agente.md` (plan, fijado antes de correr),
`docs/evaluaciones/2026-11-29-agente-dev.md` y `2026-11-29-agente-dev-haiku.md` (dev) y
`docs/evaluaciones/2026-11-29-agente-test.md` (test).

**Qué se mide.** El router es la llamada al modelo que lee cada mensaje y elige el camino: reglamento,
expensas, documentos, reclamo, derivar o fuera de alcance. También saca los datos que ese camino
necesita, como el período o la unidad. Si elige mal, el vecino recibe otra cosa o la administración
recibe trabajo de más.

**Hipótesis.** En test, el router con modelo acierta la intención en más mensajes que un router por
palabras clave, y la diferencia está en los mensajes indirectos, los que no usan la palabra del camino
("¿Qué papeles del edificio tienen subidos?" en lugar de "¿Qué documentos hay?").

**Set.** 36 mensajes sobre los dos consorcios inventados de la demo: 18 en dev y 18 en test, mitad
directos y mitad indirectos. Cubre los seis caminos, una conversación de dos mensajes, la
administración consultando otra unidad, preguntas cuya respuesta cambia entre edificios (para detectar
cruces) y un saludo. Las etiquetas se revisaron a mano y quedaron fijas antes de la primera corrida.
Los mensajes de test que se vieron por error pasaron a dev y se escribió un test nuevo.

**Métricas.** Intención y resultado correctos, si la respuesta contiene el dato esperado, derivaciones
de más (trabajo innecesario para una persona), derivaciones de menos (pedidos que no llegan a la
administración) y cruces entre consorcios. Con 18 mensajes, uno mueve 5,6 puntos: se informan
cantidades y la tabla de pares, no solo porcentajes.

**Reglas.** Las dos configuraciones corren con el mismo modelo, los mismos datos y el mismo orden. Dev
se corre las veces que haga falta y cada ajuste se anota en la bitácora. Test se corre una sola vez, con
las versiones finales, y se informa gane quien gane. El comando lo impone: test no corre sin
`--test-final` y el set solo acepta los consorcios de la demo.

**Resultados en test** (29/11, Claude Haiku 5.5, corrida única con el router 0.1.5):

| | Router con modelo | Palabras clave |
|---|---|---|
| Intención correcta | 17 de 18 | 10 de 18 |
| — en mensajes indirectos | 9 de 10 | 2 de 10 |
| Resultado correcto | 14 de 18 | 9 de 18 |
| Contiene el dato esperado | 6 de 9 | 5 de 9 |
| Derivaciones de más / de menos | 3 / 1 | 6 / 1 |
| Cruces entre consorcios | 0 | 0 |

La hipótesis se confirma. En 7 mensajes acierta la intención solo el modelo, en ninguno solo las palabras
clave, y en 1 fallan los dos. La diferencia está en los indirectos: 9 de 10 contra 2 de 10.

El router no es lo que limita el resultado. Las tres preguntas de reglamento fueron al camino correcto y la
búsqueda trajo secciones, pero las tres derivaron porque el control de la respuesta frenó lo que redactó
Haiku: más del 25 % de palabras que no estaban en las fuentes. El control falla hacia el lado seguro, porque
deriva en vez de afirmar algo sin respaldo, pero con este modelo resulta demasiado estricto. En dev con
Haiku apareció una sola vez en tres corridas, así que no se había ajustado. La única derivación de menos
es un pedido para la administración que el router mandó a la lista de documentos.

**Variación entre corridas.** Antes de test se corrió dev tres veces con Haiku, sin cambios en el medio.
La intención acertó 18 de 18 en las tres, y el resultado, 18, 17 y 18. Con 18 mensajes, uno mueve 5,6
puntos.

**Resultados en dev con `gemini-3.5-flash-lite`** (29/11, primera corrida, antes de los ajustes):

| | Router con modelo | Palabras clave |
|---|---|---|
| Intención correcta | 17 de 18 | 10 de 18 |
| — en mensajes indirectos | 8 de 9 | 1 de 9 |
| Resultado correcto | 16 de 18 | 10 de 18 |
| Derivaciones de más / de menos | 2 / 0 | 6 / 1 |
| Cruces entre consorcios | 0 | 0 |

En dev, hay 7 mensajes en los que acierta solo el modelo y ninguno en el que acierten solo las palabras
clave. La primera corrida encontró un
error que solo se ve con un modelo real: ante "agosto", el router inventaba el año (2024-08) y expensas
acertaba 0 de 5. Se encontró en la traza de MLflow y se arregló verificando el año en el código; después
del arreglo, 4 de 5. Siguen fallando dos mensajes con los dos routers: "perro" no encuentra "animales"
en la búsqueda, y "el service del ascensor" va a reglamento por una regla del prompt pensada para obras.

Después se ajustaron en dev con el ciclo de diagnóstico y corrección (`/ciclo-dev`), que propone un
cambio por falla con su evidencia en la traza y marca como no recomendado lo que solo arreglaría un
mensaje. La fila del ascensor llevó a una regla nueva en el prompt: un gasto que se repite todos los
meses es de expensas. Para la del perro no se propuso nada, porque la causa es la búsqueda por palabras
(ver §10).

## 9. Costos

Medir cuánto cuesta y cuánto tarda cada consulta, y compararlo con el tiempo que hoy le lleva a una persona.

La proyección del costo de operar un consorcio por mes, con modelo, Twilio y servidor, está en `docs/costos.md`.

### Agente

Cada mensaje suma una llamada al modelo para el router. En dev, con `gemini-3.5-flash-lite` (0,30 y 2,50
USD por millón de tokens), el router con modelo costó **0,0088 USD los 18 mensajes**, unos 0,0005 USD
por mensaje, con una mediana de 840 tokens. Los mismos tokens con los precios de Haiku 5.5 darían
0,0024 USD. El router de palabras no llama al modelo.

Demora por mensaje: mediana de 1,2 s y p95 de 5,2 s; el router solo, mediana de 0,9 s (de las trazas de
MLflow). Con palabras clave, la mediana es de 0,4 s. Reglamento es el camino más lento (3,4 s), porque
suma las dos llamadas de la consulta con cita. El costo y la demora de cada mensaje salen de la tabla
`turnos` y de las trazas de MLflow.

En test, con Claude Haiku 5.5, los 18 mensajes costaron **0,0066 USD**, unos 0,00037 USD por mensaje.
El monto incluye el router y las llamadas de la consulta con cita. Demora por mensaje: mediana de 0,96 s
y p95 de 4,9 s. Reglamento sigue siendo el camino más lento, con una mediana de 3,8 s. En dev, las tres
corridas con Haiku costaron lo mismo, 0,0066 USD cada una.

### Consultas e ingesta

- **Consulta con cita** (Haiku 5.5, dos llamadas): unos 0,0008 a 0,0009 USD y 2,6 a 2,7 s en promedio, en dev
  y en test.
- **Ingesta** de los 9 documentos de Mercedes 274 con `gemini-3.5-flash-lite`: 106 llamadas, 0,27 USD a
  precio de lista (con la capa gratuita, Google probablemente no lo cobra). Entra todo lo del consorcio: un
  reglamento escaneado de 60 páginas, otro de cocheras, 4 actas, 2 convocatorias y una liquidación, que dan 89
  secciones. La ingesta se paga una vez por documento.

Por documento (columna `costo_usd` de `documentos`; la suma coincide con `gastos_modelo`):

| Documento | Páginas | Método | Secciones | USD | USD por página |
|---|---|---|---|---|---|
| Reglamento de copropiedad (escaneado, 1977) | 60 | visión | 35 | 0,1716 | 0,0029 |
| Acta 30/04/2026 | 7 | visión | 13 | 0,0260 | 0,0037 |
| Liquidación de febrero de 2026 | 16 | texto | 11 | 0,0200 | 0,0013 |
| Acta 05/05/2025 | 4 | visión | 4 | 0,0189 | 0,0047 |
| Acta 25/07/2024 | 2 | visión | 5 | 0,0116 | 0,0058 |
| Acta 03/12/2025 | 3 | visión | 1 | 0,0075 | 0,0025 |
| Reglamento de cocheras | 2 | texto | 13 | 0,0049 | 0,0025 |
| Convocatoria 03/12/2025 | 1 | texto | 6 | 0,0037 | 0,0037 |
| Convocatoria 05/05/2025 | 1 | texto | 1 | 0,0030 | 0,0030 |
| **Total** | **96** | | **89** | **0,2672** | **0,0028** |

Lo escaneado, que se lee con visión, es lo que más cuesta: el reglamento solo representa el 64 % del total. Un PDF
con texto cuesta entre 0,0013 y 0,0037 USD por página. Son precios de `gemini-3.5-flash-lite`: con otro
modelo de ingesta, el costo cambia.

**Comparación con el tiempo de una persona: no se hizo.** No hay datos de cuánto tarda hoy la administración
en responder una consulta o en registrar un reclamo, y no se estimaron sin medirlos. Se puede medir así:

- **Del lado del sistema** ya está todo registrado: la demora de cada mensaje (`turnos`) y, para lo que pasa por
  la bandeja, cuándo se creó la solicitud y cuándo la decidió la administración (`solicitudes`).
- **Del lado manual** haría falta una muestra: que la administración registre durante algunas semanas cuándo
  llega cada consulta y cuándo la responde, o cuánto tiempo le dedica.

Con las dos cosas se puede comparar el tiempo de respuesta y el tiempo de trabajo de la administración.

## 10. Alcance y límites

No hace: asesoramiento legal, pagos ni cobranzas.

**Límites conocidos** (29/11):

- **Búsqueda por palabras.** No relaciona sinónimos ("perro" no encuentra "animales"), y `ts_rank_cd`
  favorece las secciones largas de las actas sobre el artículo puntual. En test recupera la sección correcta
  en 6 de 12 preguntas, y es lo que más limita las respuestas.
- **Control de palabras ajenas.** El umbral del 25 % se fijó sin un modelo real, y con Haiku derivaba
  respuestas correctas (en el test del agente, las 3 preguntas de reglamento). Desde el 29/11 cuenta solo
  palabras de contenido. La calibración del 30/11, hecha con el control anterior, sugería 0,40: falta repetirla
  con el control actual. Igual es un filtro burdo: no detecta un error de contenido escrito con palabras de la
  fuente.
- **Escaneos.** El OCR corta palabras con guiones al final de la línea, y eso deja citas incompletas.
- **Medidor.** La sección esperada se busca en el resumen que escribe el modelo de la ingesta. Con otro
  modelo, una respuesta correcta puede no contar.
- **Router.** Al reescribir la pregunta, a veces agrega palabras que el vecino no dijo.
- **Datos enviados a proveedores.** Para la evaluación, el texto de los documentos reales se mandó a Google
  (ingesta con la capa gratuita de Gemini) y, en parte, a Anthropic. Hay que revisar los términos de cada
  proveedor antes de usarlo con datos personales en producción.

**Próximos pasos**, en orden:

1. Búsqueda con embeddings, o al menos con pesos por título, medida con `evaluar-consultas` en dev.
2. Un control de contenido más fino que la cuota de palabras, por ejemplo que un modelo verifique que la respuesta se sigue de la cita.
3. Unir las palabras partidas por guion al guardar el texto de los escaneos.
4. Que la consulta derive cuando lo que se pide es un dato personal, aunque encuentre algo relacionado.
