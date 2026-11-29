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

Falta: los resultados de `evaluar-consultas` (set `datos/evaluacion/preguntas.csv`).

### 8.2 Agente: el router

Detalle en `docs/evaluaciones/2026-11-21-plan-agente.md` (plan, fijado antes de correr) y
`docs/evaluaciones/2026-11-29-agente-dev.md` (resultados en dev).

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

**Resultados en dev** (29/11, `gemini-3.5-flash-lite`, provisorios):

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

Falta: la corrida en test, una sola vez, con Claude Haiku 5.5, que es el modelo del sistema en
producción.

## 9. Costos

Medir cuánto cuesta y cuánto tarda cada consulta, y compararlo con el tiempo que hoy le lleva a una persona.

### Agente

Cada mensaje suma una llamada al modelo para el router. En dev, con `gemini-3.5-flash-lite` (0,30 y 2,50
USD por millón de tokens), el router con modelo costó **0,0088 USD los 18 mensajes**, unos 0,0005 USD
por mensaje, con una mediana de 840 tokens. Los mismos tokens con los precios de Haiku 5.5 darían
0,0024 USD. El router de palabras no llama al modelo.

Demora por mensaje: mediana de 1,2 s y p95 de 5,2 s; el router solo, mediana de 0,9 s (de las trazas de
MLflow). Con palabras clave, la mediana es de 0,4 s. Reglamento es el camino más lento (3,4 s), porque
suma las dos llamadas de la consulta con cita. El costo y la demora de cada mensaje salen de la tabla
`turnos` y de las trazas de MLflow.

Falta: los mismos números en test con Haiku 5.5, el costo de las consultas y la ingesta, y la
comparación con el tiempo de una persona.

## 10. Alcance y límites

No hace: asesoramiento legal, pagos ni cobranzas.

Falta: limitaciones y próximos pasos, al final.
