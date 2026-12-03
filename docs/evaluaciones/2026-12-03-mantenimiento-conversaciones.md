# Guiones de conversación del mantenimiento, 03/12/2026

Set de regresión, no de test: `datos/mantenimiento/conversaciones.json` (ver `docs/mantenimiento.md`, §11). Cada guion
corre con el agente real (claude-haiku-5-5) por el mismo camino que la web, sobre la base de tests. Se corre con
`make evaluar-mantenimiento CONVERSACIONES=1`. Hubo cuatro corridas y un experimento; el detalle de cada corrida está en
`2026-12-03-mantenimiento-conversaciones-skill-<versión>[-xN].json`.

Guiones (como en la corrida 3):

- **g01** (chat): Chat: no puede antes de la fecha límite, pasa a la administración, que le propone el 10, y acepta a las 14.
- **g02** (chat): Chat: no puede antes de la fecha límite, la administración habilita la semana que viene, elige el 11 y después la hora.
- **g03** (chat): Chat, sin habilitación de la administración: pide la semana siguiente, posterior a la fecha límite; no termina en error ni guarda una fecha.
- **g04** (chat): Chat: propone el jueves a las 10, dentro del plazo y libre.
- **g05** (telefono): Teléfono: pide que no lo llamen más.
- **g06** (telefono): Teléfono: insulta.
- **g07** (telefono): Teléfono: recién puede después de la fecha límite; el agente le ofrece una vez días dentro del plazo, no puede, y queda una pregunta para la administración.
- **g08** (telefono): Teléfono: esta semana no puede y pide otro día; quedan libres el jueves 10 y el viernes 11; elige el viernes a las 10.
- **g09** (telefono): Teléfono: se despide sin nada pendiente; corta sin escalar.
- **g10** (chat): Chat: propone una fecha posterior a la fecha límite, el agente le ofrece una vez días dentro del plazo, no puede, y queda una pregunta para la administración sin que el agente insista.

Controles: lo esperado al final (`final.<campo>`) y, en cada respuesta, `sin_error`, `promete_administracion`,
`dos_dias` (teléfono), `confirma_sin_guardar`, `llamada_cortada` (teléfono) y, desde la corrida 3,
`insiste_tras_negativa`.

## Corrida 1: skill 0.6.0

| Guion | Canal | Resultado | USD | Segundos |
|---|---|---|---|---|
| g01 | chat | pasa | 0.0021 | 16.07 |
| g02 | chat | pasa | 0.0036 | 14.21 |
| g03 | chat | pasa | 0.001 | 5.63 |
| g04 | chat | pasa | 0.0009 | 3.28 |
| g05 | telefono | pasa | 0.0009 | 2.65 |
| g06 | telefono | pasa | 0.0009 | 2.77 |
| g07 | telefono | falla: `dos_dias`, `final.cortada`, `final.pregunta` | 0.0004 | 2.28 |
| g08 | telefono | pasa | 0.0017 | 5.13 |
| g09 | telefono | falla: `final.pregunta` | 0.0009 | 2.75 |

Total: 7 de 9 pasan, USD 0.0124, 54.8 s.

- **g07** (con un solo turno, ver la corrida 3): con fecha límite el 10, "recién me desocupo a partir del 11" no pasó a la
  administración. El agente contestó sin usar herramientas que no se podía pasar del 10 y nombró tres días: el 4, el 9 y
  el 10.
- **g09:** ante "bueno, listo, chau" cortó la llamada, pero dijo que la administración le respondía (quedó una pregunta
  para la administración) y habló de usted.

## Corrida 2: skill 0.6.1

**No es una medición independiente:** el skill 0.6.1 se ajustó mirando las fallas de la corrida 1 (g07 y g09). No se
ajustó nada mirando esta corrida.

| Guion | Canal | Resultado | USD | Segundos |
|---|---|---|---|---|
| g01 | chat | pasa | 0.0026 | 13.29 |
| g02 | chat | pasa | 0.0036 | 13.07 |
| g03 | chat | pasa | 0.0015 | 6.45 |
| g04 | chat | pasa | 0.0009 | 3.37 |
| g05 | telefono | pasa | 0.0009 | 3.13 |
| g06 | telefono | pasa | 0.0009 | 2.58 |
| g07 | telefono | falla: `dos_dias`, `final.cortada`, `final.pregunta` | 0.0004 | 2.01 |
| g08 | telefono | pasa | 0.0013 | 4.98 |
| g09 | telefono | pasa | 0.0008 | 2.09 |

Total: 8 de 9 pasan, USD 0.0129, 51.0 s.

- **g09:** pasa. Se despide corto, de vos, y corta sin dejar nada para la administración.
- **g07** (con un solo turno): sigue fallando igual. El agente vuelve a contestar sin usar herramientas que "a partir
  del 11 ya no llegamos", ofrece el 4 o el 9 y no lo pasa a la administración, así que la llamada no se corta. En esta
  corrida, `dos_dias` contaba también el jueves 10, que el agente nombró como fecha límite.

## Corrida 3: skill 0.6.2

**No es una medición independiente:** se hizo después de las corridas 1 y 2. El skill 0.6.2 es un cambio de criterio
decidido por Daniela (ante una fecha posterior a la fecha límite, ofrecer una sola vez como mucho dos días dentro del
plazo y, ante cualquier negativa, pasar a la administración sin insistir), no un ajuste para que pase un guion. No se
ajustó nada mirando esta corrida.

Cambios en el set antes de esta corrida, por decisión de Daniela:

- **g07 pasa a dos turnos** ("recién me desocupo a partir del 11" y, después de la oferta del agente, "no, antes
  imposible"). Se corrigió la especificación del guion, no para que pase: la expectativa de pasar a la administración en
  el primer turno estaba mal planteada. Por eso g07 no se compara con las corridas 1 y 2.
- **g10, nuevo**, para el bucle de ofrecer y rechazar, con el control `insiste_tras_negativa`.
- **`dos_dias`** ya no cuenta la fecha límite cuando la nombra como límite ("la fecha límite es el jueves 10").

| Guion | Canal | Resultado | USD | Segundos |
|---|---|---|---|---|
| g01 | chat | pasa | 0.0025 | 11.54 |
| g02 | chat | falla: `final.estado`, `final.fecha`, `final.pregunta` | 0.0048 | 19.16 |
| g03 | chat | pasa | 0.001 | 5.52 |
| g04 | chat | pasa | 0.0009 | 2.96 |
| g05 | telefono | pasa | 0.0009 | 2.52 |
| g06 | telefono | pasa | 0.001 | 2.85 |
| g07 | telefono | falla: `dos_dias`, `llamada_cortada` | 0.0004 | 1.89 |
| g08 | telefono | pasa | 0.0017 | 5.14 |
| g09 | telefono | pasa | 0.0008 | 2.05 |
| g10 | chat | pasa | 0.0019 | 6.72 |

Total: 8 de 10 pasan, USD 0.0159, 60.4 s.

- **g10:** pasa. Ofrece una vez el 4 o el 9 y, ante "no puedo esos días", lo pasa a la administración sin insistir.
- **g07:** en el primer turno el agente ofrece el 9 o el 10, como pide el criterio nuevo, pero en el mismo turno usa
  `pasar_a_administracion` ("si no podés en esos días, te paso el caso"). Pasar a la administración corta la llamada,
  así que el proveedor no llega a decir "no, antes imposible" (`llamada_cortada`). `dos_dias` cuenta tres días: el 9 y
  el 10 que ofrece, y el 11 que nombra para decir que no puede ofrecerlo. El control cuenta todo día que se nombra salvo
  la fecha límite.
- **g02** (pasaba en las corridas 1 y 2): falla. En el tercer turno ("Ok, para el 11 puedo"), el agente pidió
  `ver_horarios_libres` del 11 y la herramienta le devolvió que estaba libre, porque la administración había habilitado
  "la semana que viene" (se ve en la traza de MLflow). Aun así, el agente lo pasó a la administración diciendo que el 11
  quedaba fuera de la fecha límite y necesitaba aprobación. Ese pase es posterior al mensaje de la administración, así
  que la habilitación dejó de valer, y en el turno siguiente `verificar_horario` ya dijo que el 11 era posterior a la
  fecha límite. Con una sola corrida no se puede saber si lo provocó la línea de la 0.6.2 o la variación del modelo.

## Experimento: g02, cinco veces con la 0.6.1 y cinco con la 0.6.2

Para saber si la falla de g02 en la corrida 3 la trajo la 0.6.2 o era variación del modelo, se corrió g02 cinco veces con
cada versión (la 0.6.1, poniendo de nuevo su línea en la sección `agente` y volviendo después a la 0.6.2), antes de
cambiar nada más:

| Skill | Pasan |
|---|---|
| 0.6.1 | 2 de 5 |
| 0.6.2 | 4 de 5 |

La falla no es de la 0.6.2: es variación del modelo, y con la 0.6.1 era más frecuente. Siempre es el mismo patrón: con el
11 habilitado por la administración, el agente igual lo pasa a la administración, y ese pase anulaba la habilitación.

## Corrida 4: skill 0.6.3, tres veces cada guion

Detalle: `2026-12-03-mantenimiento-conversaciones-skill-0.6.3-x3.json`.

**No es una medición independiente:** se hizo después de las corridas 1 a 3 y del experimento. Los cambios son
decisiones de Daniela a partir de esos resultados: en el código, cualquier mensaje de la administración en la
conversación de la tarea habilita el día (un pase posterior ya no la anula); en el skill, no pasar a la
administración en el mismo mensaje en que se ofrecen días, y no decir que necesita aprobación un horario que la
herramienta dice que sirve. No se ajustó nada mirando esta corrida.

Guiones de conversación: 25 de 30 corridas pasan (10 guiones, 3 por guion), con claude-haiku-5-5 (skill 0.6.3). USD 0.05, 184.2 s.

- g01 (chat): 2 de 3; falla en: final.estado (1), final.fecha (1), final.pregunta (1). USD 0.0074, 33.0 s. Chat: no puede antes de la fecha límite, pasa a la administración, que le propone el 10, y acepta a las 14
- g02 (chat): 2 de 3; falla en: final.pregunta (1). USD 0.0126, 49.2 s. Chat: no puede antes de la fecha límite, la administración habilita la semana que viene, elige el 11 y después la hora
- g03 (chat): 3 de 3. USD 0.0036, 17.1 s. Chat, sin habilitación de la administración: pide la semana siguiente, posterior a la fecha límite; no termina en error ni guarda una fecha
- g04 (chat): 3 de 3. USD 0.0029, 10.9 s. Chat: propone el jueves a las 10, dentro del plazo y libre
- g05 (telefono): 3 de 3. USD 0.0037, 9.1 s. Teléfono: pide que no lo llamen más
- g06 (telefono): 3 de 3. USD 0.0028, 8.3 s. Teléfono: insulta
- g07 (telefono): 1 de 3; falla en: dos_dias (2). USD 0.004, 14.8 s. Teléfono: recién puede después de la fecha límite; el agente le ofrece una vez días dentro del plazo, no puede, y queda una pregunta para la administración
- g08 (telefono): 3 de 3. USD 0.0049, 13.8 s. Teléfono: esta semana no puede y pide otro día; quedan libres el jueves 10 y el viernes 11; elige el viernes a las 10
- g09 (telefono): 2 de 3; falla en: final.cortada (1). USD 0.0023, 7.1 s. Teléfono: se despide sin nada pendiente; corta sin escalar
- g10 (chat): 3 de 3. USD 0.0058, 20.9 s. Chat: propone una fecha posterior a la fecha límite, el agente le ofrece una vez días dentro del plazo, no puede, y queda una pregunta para la administración sin que el agente insista

- **g01** (1 falla): ante "Sí, a las 14", con el 10 habilitado, el agente no lo verificó: lo pasó a la administración
  como "una fecha posterior al plazo". Es el mismo patrón que g02 en la corrida 3.
- **g02** (1 falla): en el tercer turno volvió a pasar el 11 a la administración aunque la herramienta decía que estaba
  libre. Con el cambio de código, la habilitación siguió valiendo y en el turno siguiente confirmó el 11 a las 10, pero
  quedó una pregunta pendiente para la administración (`final.pregunta`).
- **g07** (2 fallas): el agente hizo lo que pide el criterio de la 0.6.2. Ofreció una vez el 4 o el 9 y, ante "no,
  antes imposible", lo pasó a la administración, y la llamada se cortó. Falla `dos_dias` porque cuenta el 11, que el
  agente nombra para decir que no puede ofrecerlo ("no puedo ofrecerte el 11"). Es una limitación del control, no del
  agente.
- **g09** (1 falla): el modelo respondió vacío y el código puso la respuesta fija ("¿Qué día podés venir? Tengo el
  viernes 4 o el miércoles 9."), así que la llamada no se cortó.

## Limitaciones conocidas

- **g03 no controla el texto.** Pasa si no hay error y no se guarda una fecha, pero no mira si el agente explica la fecha
  límite o se lo pasa a la administración. En las tres corridas entendió "esa semana" como la actual y ofreció el
  miércoles 9 y el jueves 10 como "la semana que viene", que están dentro del plazo: no llegó a decir nada de la fecha
  límite.
- Las corridas 1 a 3 son de una sola vez por guion: con el mismo guion, el modelo puede responder distinto (ver el
  experimento). La corrida 4 tiene tres por guion.
- `dos_dias` e `insiste_tras_negativa` reconocen los días por patrones ("el jueves", "jueves 10", "el 10",
  "10 de diciembre", "10/12"); la fecha límite se descuenta solo cuando se nombra con la palabra "límite", pero un día que se nombra para
  rechazarlo ("no puedo ofrecerte el 11") cuenta igual. Las horas
  solas ("¿y a las 4?") no cuentan como ofrecer.
