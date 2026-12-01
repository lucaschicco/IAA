# Diagnóstico de las consultas en dev (29/11/2026)

Plan: `2026-11-29-plan-cierre.md`. Mercedes 274 ingerido con `gemini-3.5-flash-lite` (9 documentos, 89
secciones) y respuestas con Claude Haiku 5.5. Datos: `2026-11-29-consultas-dev-recall.json` y
`2026-11-29-consultas-dev-haiku.json`. Las preguntas se nombran por su id del set.

## Resultados

| | `tsvector` (sistema) | Palabras clave (baseline) |
|---|---|---|
| Recall@3 (12 preguntas) | 0,75 | 0,75 |
| MRR | 0,708 | 0,653 |

El 26/10, con el índice armado por gpt-oss, había dado 1,000 y 0,917. El índice cambió, así que la comparación
no es directa.

Respuestas con Haiku (13 preguntas): 9 respondidas, todas con la cita verificada; 6 correctas según el medidor;
la pregunta trampa derivó; 0,0114 USD y 2,6 s por consulta en promedio.

## Cada pregunta que falla

| Id | Paso | Qué pasó, según la traza y la corrida | Categoría |
|---|---|---|---|
| 1 | medidor | La respuesta es correcta y cita el artículo correcto. El medidor pide la frase "dos vehículos" en el título o en el resumen de la sección, y el resumen que escribió Gemini dice "2 vehículos". | evaluación |
| 15 | medidor | La respuesta es correcta, pero sale del acta del mismo día y no de la convocatoria. El acta también transcribe el orden del día. | evaluación |
| 5 | búsqueda | El artículo de sanciones del reglamento de cocheras no está entre las 3 secciones; ganan las secciones largas del acta 30-04. La respuesta dice con honestidad que las citas no responden. | búsqueda |
| 13 | búsqueda e ingesta | El acta 3-12-2025 quedó en una sola sección (con Haiku había quedado en 3), y la búsqueda trae otras secciones. La respuesta dice que las citas no explican el motivo. | búsqueda |
| 17 | control | El monto y el porcentaje son correctos y están en la cita. Haiku agrega una aclaración que nadie le pidió ("las citas no muestran el gasto total, así que no puedo confirmar…"), y 4 de 11 palabras quedan como ajenas (36 %). | control |
| 25 | control | Tiene 5 de 18 palabras ajenas (28 %), casi todas de comentarios sobre la cita ("fragmentos incompletos", "no puedo precisar"). | control |
| 21 | cita y control | La cita quedó cortada a mitad de una palabra. El reglamento está escaneado y el OCR corta las palabras con guiones al final de la línea. Con esa cita, Haiku interpreta mal el plazo, y el control la frena con 12 de 19 palabras ajenas (63 %). Frenarla fue correcto. | cita |

Corrigiendo a mano los dos casos del medidor, hay 8 correctas de 13. El control frenó 3 respuestas: una
correcta (17), una casi correcta (25) y una que estaba bien frenar (21).

## Propuestas, sin aplicar

### 1. `redactar`: sin comentarios sobre las citas ni aclaraciones que no se pidieron (recomendada)

- **Causa.** Haiku agrega frases sobre el estado de las citas ("son fragmentos", "el texto está cortado", "no
  puedo confirmar…") y aclaraciones que el vecino no pidió. Esas palabras no están en las fuentes y llevan la
  respuesta por encima de la cuota del 25 %. Es el mismo patrón que en el test del agente (3 de 3 en
  reglamento) y en la fila 2 de dev con Haiku.
- **Cambio.** En `skills/consulta/SKILL.md`, sección `redactar`, sumar una regla: "Si las citas no alcanzan,
  decilo en una frase. No comentes cómo son las citas (fragmentos, cortes) ni agregues aclaraciones o
  recomendaciones que el vecino no pidió." Pasaría a la versión 0.3.1. No cambia la regla 0.3.0 ("decí qué sí
  muestran"), sino que la complementa, y tampoco toca el umbral.
- **Sobreajuste.** Bajo: no menciona ninguna pregunta, palabra del set, monto ni fecha.
- **Bloqueo.** `tests/test_consulta.py:40` tiene fija la versión `0.3.0`. Como se hizo con el agente
  (`f001bb7`), habría que pasar esa línea a `version_skill("consulta")` en un commit previo y aprobado. Por la
  regla del plan, esto lo decide Jess.

### 2. Sumar al control más vocabulario sobre las citas (no recomendada)

Agregar a `_PALABRAS_DE_ENLACE` palabras como "fragmentos", "incompletos", "precisar" o "cortado" resolvería la
pregunta 25, pero esas palabras salen justamente de estas respuestas: es sobreajuste. Además, ablanda el
control. Es mejor atacar la causa en el prompt (propuesta 1).

### 3. Búsqueda: secciones largas y sinónimos (fuera del alcance del cierre)

Las preguntas 5 y 13 son el problema ya conocido de `ts_rank_cd`, que favorece las secciones largas. Lo cubre
la tarea P1 "Sinónimos o embeddings" del TODO (pesos por título o embeddings).

### 4. Citas sobre texto con guiones de OCR (a investigar)

Pregunta 21: en el reglamento escaneado, las palabras partidas con guion al final de la línea dejan citas
cortadas. Habría que ver si conviene unir esas palabras al guardar el texto o tolerarlas en `verificar_cita`.
No hay evidencia suficiente para proponer un cambio concreto.

### 5. El medidor depende del texto que escribe la ingesta (no se aplica)

La `seccion_clave` se busca en el título y el resumen que escribió el modelo de la ingesta. Con otro modelo de
ingesta, una sección correcta puede no contar como acierto (pregunta 1). Cambiar el medidor después de ver los
resultados no corresponde: queda como limitación del informe, con la corrección a mano al lado.

## Resultado de aplicar la propuesta 1 (revertida)

Se aplicó como versión 0.3.1 de `redactar`, con el ciclo completo: test que fallaba antes del cambio, suite y
`revisar_cambio.py`. En dev con Haiku (`2026-11-29-consultas-dev-haiku-0.3.1.json`): correctas 7 de 13 contra
6 antes. Mejoran las preguntas 17, 21 y 25, que ya no frena el control. Empeoran la 3 y la 11, que pasan a
derivar por la cuota de palabras ajenas aunque sus respuestas son casi iguales a las de antes. Como una fila que
acertaba dejó de acertar, se revirtió (`caf20dd`). La lectura es que la cuota del 25 % es frágil con Haiku: un
par de palabras de redacción cambia el resultado. Para separar el efecto de la regla de la variación hacen falta
varias corridas de dev.
