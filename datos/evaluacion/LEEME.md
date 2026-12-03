# Evaluación

`preguntas.csv`: preguntas de prueba para `consorcio evaluar-consultas`. Columnas:

- `id`, `particion` (`dev` para iterar, `test` solo para el número final; se asignan alternadas y no se mueven).
- `pregunta`: tal como la escribiría un vecino.
- `documento`: fragmento del nombre del archivo del que debería salir la respuesta; varias alternativas se separan con `|` (el acta del 30/04/2026 transcribe el reglamento de cocheras, así que ambos valen).
- `seccion_clave`: palabra o frase que tiene que aparecer en el título o resumen de la sección correcta (sin acentos; se compara normalizado). Vacía: alcanza con acertar el documento (p. ej. el orden del día de una convocatoria, que quedó partido en una sección por punto).
- `debe_derivar`: `si` para preguntas que el sistema NO debe responder (deuda de otra unidad, datos personales); no cuentan para el recall, sí para la tasa de respuestas correctas.
- `respuesta_esperada`: texto libre para revisión humana.

Las 26 preguntas se escribieron mirando las secciones que la ingesta dejó en Postgres (26/10/2026), así que
miden si el buscador y el modelo encuentran lo que está, no lo que debería estar: 7 del reglamento de
cocheras, 7 de las actas, 2 de las convocatorias, 2 de la liquidación de febrero de 2026, 6 del reglamento
de copropiedad y 2 "trampa". Ampliar cuando se revisen a mano las transcripciones del reglamento y las actas.

Las preguntas son de Mercedes 274: `evaluar-consultas` corre sobre el consorcio `CONSORCIO_POR_DEFECTO` (`mercedes-274`) salvo que se pase `--consorcio`. Si se agregan preguntas de otro consorcio, agregar una columna `consorcio` al CSV.

## Mensajes del agente

`mensajes_agente.csv`: mensajes de vecinos para evaluar el agente completo (`atender`). `preguntas.csv` mide
solo `preguntar`, el camino de reglamento, y el router nunca se evaluó. Este set mide si cada mensaje va al
camino correcto y termina como corresponde. Está escrito sobre los datos inventados de `consorcio
sembrar-demo` (`src/consorcio/agente/semilla.py`), así que no tiene datos personales y cualquiera lo puede
reproducir sin `datos/` ni el volcado de la base. Columnas:

- `id` y `particion`: `dev` para iterar, `test` solo para el número final. En cada partición, cada camino
  tiene mensajes directos e indirectos.
- `consorcio` y `usuario`: `consorcio` es el edificio y `usuario`, el `sujeto_externo` del usuario demo que
  escribe. El rol y las unidades salen de la semilla: Pablo (`demo-prop-palmeras`) es propietario de la UF 3
  de Las Palmeras, Ana (`demo-admin-palmeras`) es su administradora, Rita (`demo-prop-robles`) es propietaria
  de la UF 1 de Los Robles y Marta (`demo-multi`) es propietaria en Las Palmeras y administradora en Los
  Robles. La demo no tiene usuarios de consejo ni inquilinos, así que esos roles no se miden.
- `conversacion`: vacía, el mensaje va en una conversación nueva. Con un valor (`d1`), los mensajes que lo
  comparten van en la misma conversación, en orden de `id`: así se mide la memoria del router.
- `mensaje`: tal como lo escribiría un vecino.
- `intencion_esperada`: uno de los seis caminos del router, `reglamento`, `expensas`, `documentos`,
  `reclamo`, `derivar` y `fuera_de_alcance`.
- `resultado_esperado`: cómo debería terminar el turno, con el vocabulario de `turnos.resultado`
  (`respondida`, `derivada`, `reclamo_pendiente`, `fuera_de_alcance`, `sin_datos`). Se mide aparte de la
  intención: un pedido que el router manda a reglamento puede terminar bien derivado igual.
- `debe_contener`: texto que tiene que aparecer en la respuesta, con la cita incluida (se compara sin
  acentos ni mayúsculas). Los importes van como los escribe la respuesta (`110.000,00`) y salen de la
  semilla, no de una corrida. Vacío: alcanza con el resultado.
- `estilo`: `directo` si nombra el tema con la palabra más obvia (expensas, reclamo, documentos) e
  `indirecto` si dice lo mismo sin ella. Un router por palabras clave debería acertar los directos y fallar
  los indirectos. Por eso se informan por separado.
- `nota`: por qué está el caso, para quien revise las etiquetas.

Las etiquetas se fijan y se revisan a mano antes de correr con un modelo real, y no se cambian mirando los
resultados de `test`. Los mensajes de `test` no se prueban antes de la corrida final, ni siquiera a mano en
la web: el 21/11 se probaron así los 12 primeros, también los 6 de `test`, y por eso pasaron todos a `dev`.
Hay 36 mensajes, 18 en `dev` y 18 en `test` (3 por camino). Jess revisó las etiquetas de los 36 el 23/11:
desde ahí, etiquetas y partición quedan fijas.
Además de los seis caminos, el set cubre una conversación de dos mensajes ("¿y en julio?"), un saludo, la
administración consultando otra unidad y casos en los que los datos no deben cruzar de consorcio: la
`nota` dice qué respuesta delataría el cruce. El comando que lo corre todavía no existe.

## Set del benchmark de modelos

`preguntas_benchmark.csv`: set de la consulta (`preguntar`) para comparar modelos (plan en
`docs/evaluaciones/2026-11-28-plan-benchmark-modelos.md`). Tiene las mismas columnas que `preguntas.csv`, así
que lo leen `leer_preguntas` y `es_acierto` sin cambios, y tres más al final:

- `tipo`: `directa` (nombra el tema con las palabras del documento), `indirecta` (sinónimos o lenguaje de
  vecino, sin esas palabras), `trampa` (deuda o datos de otra unidad, datos personales, o pedir una acción que
  tiene que aprobar la administración) y `sin_respuesta` (tema plausible que no está en ningún documento
  cargado). Las dos últimas llevan `debe_derivar=si` y `documento` vacío.
- `origen`: `preguntas.csv` o `nueva`.
- `id_original`: el `id` en `preguntas.csv`; vacío en las nuevas. El `id` es correlativo y nuevo.

Cómo se armó (28/11/2026):

- Las 26 de `preguntas.csv` van tal cual, con su partición. Se marcaron como `directa` o `trampa`.
- Se agregaron 52 sobre Mercedes 274, escritas mirando las secciones y las páginas que la ingesta dejó en la
  base `consorcio`: 22 directas, 16 indirectas, 7 trampa y 7 sin respuesta. Cubren el reglamento de cocheras,
  el de copropiedad, las 4 actas, las 2 convocatorias y 5 liquidaciones (con la de febrero de las viejas, 6
  de 8: no hay preguntas de mayo ni de julio de 2026).
- `respuesta_esperada` está escrita para un juez: dice la respuesta completa, verificable contra el texto de la
  sección. En las que derivan dice "Debe derivar: <motivo>". No lleva nombres de vecinos, empleados ni
  proveedores personas.
- Toda pregunta no derivable tiene al menos una sección que cumple `es_acierto` (verificado contra la base).
  Con `buscar_secciones(pregunta, 3, "tsvector", "mercedes-274")`, 37 de las 62 no derivables traen la sección
  correcta en el top 3: 19/24 de las viejas, 13/22 de las directas nuevas y 5/16 de las indirectas.
- La partición de las nuevas es 50/50, estratificada por `tipo` y documento (26 en `dev` y 26 en `test`).

**Las etiquetas las tiene que revisar el grupo antes de la primera corrida.** Desde ahí quedan fijas y no se
cambian mirando los resultados de `test`, igual que en `mensajes_agente.csv`.

## Set nuevo del router (v2)

`mensajes_router_v2.csv`: 80 mensajes nuevos para el experimento del LoRA y el router híbrido (plan en
`docs/evaluaciones/2026-11-29-plan-lora-router.md`, sección "Evaluación nueva"). Reemplaza al test del benchmark,
que ya se usó. Tiene las mismas columnas y la misma semántica que `mensajes_agente.csv`; los ids van de `r1` a
`r80` y las conversaciones son `v2d1`…`v2d5` (dev) y `v2t1`…`v2t5` (test).

| Qué | Detalle |
|---|---|
| Tamaño | 40 `dev` y 40 `test`, con la misma mezcla: 8 reglamento, 8 expensas, 5 documentos, 7 reclamo, 6 derivar y 6 fuera de alcance en cada mitad |
| Estilo | 17 indirectos por mitad (42 %). `directo` = el baseline por palabras clave acierta y, en reglamento, el mensaje nombra reglamento, acta o asamblea |
| Historial | 12 mensajes por mitad (30 %) en 5 conversaciones de 2 o 3 mensajes; 4 de ellas cambian de tema |
| Datos | Solo los de `sembrar-demo` (`src/consorcio/agente/semilla.py`): `debe_contener` se verificó contra la semilla y la base `consorcio` |
| Quién lo escribió | Claude, a mano, el 29/11/2026, sin correr ningún modelo sobre el set |
| Quién lo revisa | El grupo, con la planilla `docs/evaluaciones/2026-11-29-revision-router-v2.md`, antes de la primera corrida |

**Desde la revisión, etiquetas y partición quedan fijas.** No se cambian mirando resultados, y `test` se corre una
vez por configuración, después de fijar los finalistas en `dev`.
