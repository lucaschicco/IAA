# Set de mantenimiento

`casos.csv`: 64 mensajes para `consorcio evaluar-mantenimiento`, 41 de proveedores y 23 de cierre. Son inventados, sin
nombres ni direcciones reales. El plan, con la hipótesis y las reglas, es
`docs/evaluaciones/2026-12-01-plan-mantenimiento.md`. `revisar.md` es la planilla para revisar las etiquetas a mano.

`conversaciones.json`: guiones de conversaciones completas para `consorcio evaluar-mantenimiento --conversaciones`.
Es un set de regresión, no de test (ver `docs/mantenimiento.md`, §11). También inventados.

## Columnas

- `id`: `p` es proveedor y `c` es cierre.
- `tipo`: `proveedor` (responde el pedido) o `cierre` (la administración cuenta qué pasó en la visita).
- `particion`: `dev` para iterar, `test` solo para el número final. No se mueve.
- `ahora`: cuándo llega el mensaje, en hora de Buenos Aires. Las fechas relativas se cuentan desde acá.
- `limite`: la fecha límite para la visita, con la tolerancia ya sumada.
- `horario`: el horario de visitas, por ejemplo `lu-vi 09:00-18:00; sa 09:00-12:00`.
- `ocupados`: las visitas ya confirmadas, por ejemplo `2026-12-10 10:00-11:30`, separadas por `; `.
- `duracion_minutos`: cuánto dura el trabajo.
- `mensaje_previo`: lo último que se le dijo al proveedor. Vacío si es su primer mensaje.
- `mensaje`: lo que escribió.
- `etiqueta`: la intención (proveedor) o el resultado (cierre).
- `inicio_esperado`: la fecha y hora que da el mensaje. Solo en `acepta` y `propone`.
- `paso_esperado`: `proponer_fecha`, `repreguntar`, `escalar`, `reprogramar` o `cerrar`.
- `nota`: por qué es difícil, si lo es.
- `autor`: quién escribió el mensaje, `claude` o `daniela`.

En los cierres, `limite`, `horario`, `ocupados`, `duracion_minutos` y `mensaje_previo` van vacíos: no influyen.

## Cómo se etiquetó

- **`acepta`:** confirma un horario que se le ofreció en `mensaje_previo`, aunque no lo repita si era uno solo o
  identifique cuál de varios. También si además pregunta algo.
- **`propone`:** da día y hora que no se le ofrecieron, también en forma de pregunta. Si la fecha no sirve, la etiqueta
  es la misma y el paso es `repreguntar`.
- **`ambigua`:** falta el día o la hora, la hora es imprecisa, acepta sin decir cuál de varios, o dice que ese día no
  puede sin dar otro.
- **`pregunta`:** no da ninguna fecha y pide un dato.
- **`rechaza`:** no va a hacer el trabajo.
- **`cancela`:** la visita ya estaba confirmada. Si propone otra fecha sigue siendo `cancela`, sin `inicio_esperado`.
- **Fechas y horas:** de 1 a 7 sin aclarar es de la tarde; al mediodía son las 12:00; un día de la semana es el próximo,
  nunca hoy; `dd/mm` sin año es la próxima vez que cae esa fecha. Al aceptar, el día es el del horario ofrecido.
- **`no_vino`:** también si avisó que no venía. **`realizada`:** también si llegó tarde, o si en una
  desinfección algunas unidades no abrieron, porque es habitual y se sigue igual.
- **`parcial`:** lo previsto no se terminó. **`requiere_seguimiento`:** lo previsto se hizo, pero apareció algo más.

## Cómo se armó

- 56 casos los escribió Claude Code, sin llamar al modelo del proyecto, y los revisa Daniela en `revisar.md`. Otros 8,
  todos de test, los escribió Daniela: el mensaje, la etiqueta, la fecha y el paso. Las demás columnas las completó
  Claude Code.
- Partición de los 56, estratificada por tipo y etiqueta, cerca del 60 % en dev y el 40 % en test: 33 y 23. De las cuatro
  propuestas que no sirven, dos están en dev (feriado y fuera de horario) y dos en test (después del límite y choque).
- El orden fue: casos de dev, baseline, corrida en dev y, con el baseline congelado, los casos de test.
- **Test se corre una sola vez por método, con la versión final.**

## Guiones (`conversaciones.json`)

- `id`, `descripcion` y `canal`: `chat` o `telefono`.
- `contexto`: lo que fija la tarea para que la corrida sea reproducible. `ahora`, `limite`, `horario`, `ocupados` y
  `duracion_minutos`, con el formato de las columnas de `casos.csv` (cada visita ocupada dura como mucho 8 horas; hay
  lugar para tres), y `aprobar_fechas`, el interruptor de la administración. La tarea es la del ascensor de Palmeras
  (demo), con la fecha límite como vencimiento.
- `pasos`: en orden, `{"quien": "proveedor" | "administracion", "texto": ...}`. Cada mensaje pasa un minuto después
  del anterior. Por teléfono, el primer mensaje nuestro es el horario que ofrece la llamada, como en la llamada real.
  Un paso del proveedor puede llevar `"negativa": true` (dice que no puede): desde ese paso, el agente no tiene que
  volver a ofrecer días dentro del plazo (control `insiste_tras_negativa`).
- `esperado`: lo que tiene que quedar al final. Solo se controla lo que está: `estado` de la tarea, `fecha` (la
  confirmada o la propuesta, `AAAA-MM-DD HH:MM`, o `null`), `escalada` (el motivo, o `null`), `pregunta` (si quedó una
  pregunta para la administración) y, por teléfono, `cortada` (si se cortó la llamada).
