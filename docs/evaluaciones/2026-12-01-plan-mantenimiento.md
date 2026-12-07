# Plan de evaluación del mantenimiento (fijado el 01/12/2026)

Qué se mide, contra qué y con qué reglas, escrito **antes** de correr con un modelo. Los resultados van en otro archivo
de esta carpeta. El diseño del módulo está en `docs/mantenimiento.md`.

## Qué se mide

La **interpretación** de dos textos libres: lo que responde el proveedor cuando se coordina una visita y lo que cuenta
la administración después. Quien interpreta devuelve la intención y la fecha, o el resultado. Con eso, el código valida
la fecha y elige el paso siguiente (`paso_siguiente`): si interpreta mal, se propone una fecha equivocada, se repregunta
de más, o un problema no llega a la administración.

## Hipótesis

En test, **el agente interpreta mejor que el baseline**. Se sostiene si se cumplen las tres:

- acierta el paso siguiente en más casos que el baseline (sobre los 31 de test);
- no es peor en fecha y hora exactas (sobre los 5 de test cuyo paso esperado es `proponer_fecha`);
- no tiene más escalados de menos que el baseline (sobre los 31).

Con 31 casos, uno mueve 3,2 puntos: se informan cantidades y casos, no solo porcentajes.

## Baseline

Expresiones regulares y palabras clave (`mantenimiento/baseline.py`), con la misma salida que el agente. Quedó congelado
antes de escribir los casos de test.

Su resultado en dev (32 de 33 en paso siguiente) está inflado: las palabras clave se eligieron mirando esos mismos casos.
No dice cuánto generaliza, y en dev el agente casi no tiene margen para superarlo: la comparación que vale es la de test.

## Agente

`mantenimiento/coordinador.py`, con los prompts de `skills/mantenimiento/SKILL.md`. El modelo es `claude-haiku-5-5`
(`anthropic`), el mismo con el que el grupo corrió test. Fijado el 01/12, antes de la primera corrida.

> **Cambio de método (02/12), antes de correr test.** La primera versión (skill 0.1.0) solo clasificaba el mensaje: en la
> prueba real con el portal (parte 6b) no usaba la conversación y respondía con plantillas. Se reemplazó por un agente
> con herramientas (skill 0.2.0), que es lo que se mide desde ahora. La corrida de dev con la 0.1.0
> (`2026-12-02-mantenimiento-agente-dev-skill-0.1.0.json`, 33 de 33 en paso) queda como antecedente: midió otro método.

Para cada caso de proveedor corre el agente real, con las herramientas en un almacén en memoria y el contexto del CSV:
el `mensaje_previo` es el último mensaje nuestro de la conversación, y si dice que la visita quedó confirmada, esa es la
visita confirmada. El paso sale de lo que hizo el agente:

| Lo que hizo | Paso |
|---|---|
| `registrar_cancelacion`, aunque después haya guardado otra fecha | `reprogramar` |
| `confirmar_visita` guardó una fecha | `proponer_fecha`, con su inicio |
| `escalar`, o un tercer mensaje fuera de tema | `escalar` |
| Cualquier otra cosa (responder, repreguntar, ver horarios, pasar a la administración) | `repreguntar` |

El CSV no tiene los datos del trabajo: el agente recibe unos genéricos ("visita de mantenimiento", "el edificio").

Se miden paso y fecha exacta (el criterio de la hipótesis), escalados de más y de menos, costo y latencia. **La etiqueta
no se mide para el agente:** no clasifica. Los casos de cierre siguen con `interpretar_cierre`, y ahí sí se mide.

El agente recibe también un calendario de los 28 días que siguen a `ahora`, con su día de la semana. Es parte del método:
sale solo de `ahora`, que el baseline también recibe, y evita que el modelo calcule en qué fecha cae un día.

## Set

`datos/mantenimiento/casos.csv`: 64 mensajes inventados, 33 en dev y 31 en test. Los de dev y 23 de test los escribió
Claude; los otros 8 de test los escribió Daniela (columna `autor`). Las columnas y los criterios de
etiquetado están en `datos/mantenimiento/LEEME.md`.

| Tipo | Etiqueta | Dev | Test |
|---|---|---|---|
| Proveedor | acepta | 5 | 3 |
| | propone | 6 (2 no sirven) | 4 (2 no sirven) |
| | ambigua | 4 | 5 |
| | pregunta | 2 | 2 |
| | rechaza | 2 | 3 |
| | cancela | 2 | 3 |
| Cierre | realizada | 4 | 3 |
| | no_vino | 2 | 2 |
| | no_pudo_entrar | 2 | 2 |
| | parcial | 2 | 1 |
| | requiere_seguimiento | 2 | 3 |

Cada método ve el mensaje, el mensaje previo y la fecha y hora del caso. El horario, el límite, las visitas ocupadas y
la duración los usa solo el código.

## Métricas

Por tipo, por autor y en total:

| Métrica | Qué cuenta |
|---|---|
| Etiqueta | La intención o el resultado es el esperado |
| Fecha exacta | La fecha y la hora son las esperadas, en los casos cuyo paso esperado es `proponer_fecha` |
| Paso siguiente | El paso que elige el código es el esperado |
| Escalados de más | Salió `escalar` y no correspondía |
| Escalados de menos | Correspondía `escalar` y salió otra cosa |
| Costo y latencia | USD y segundos por caso (en el baseline, cero) |

La observación del cierre no se mide: es texto libre.

## Reglas

1. Las etiquetas y la partición quedan fijas, revisadas a mano (`datos/mantenimiento/revisar.md`) y commiteadas antes de
   la primera corrida con un modelo. No se cambian mirando resultados de test.
2. Test incluye 8 casos escritos por Daniela y no se le suman más. Las métricas se informan también por autor, porque
   los otros 23 los escribió Claude, que también escribe el baseline y el agente.
3. Dev se corre todas las veces que haga falta. Cada cambio al prompt del agente se anota en `docs/desarrollo/bitacora.md`. El
   baseline no se cambia más.
4. Test se corre una sola vez por método, con la versión final, y no se ajusta nada mirándolo. Lo que salga se informa,
   gane quien gane. El baseline corre en test el mismo día que el agente.
5. Los dos métodos corren sobre los mismos casos, con el mismo `paso_siguiente` y la misma versión de `holidays`.
6. Los resultados crudos se guardan en JSON en esta carpeta: `<fecha>-mantenimiento-<método>-<partición>.json`. Con el
   modelo simulado llevan `-fake` y no son resultados.
7. Un caso en el que el modelo falla cuenta como error. En los de proveedor el paso es `repreguntar`, porque el sistema
   real deja una pregunta pendiente y no escala; en los de cierre, `escalar`.

## Cambios de medición (02/12, mirando dev)

Hechos después de la primera corrida de dev con el agente con herramientas (skill 0.2.4) y antes de correr test. Los
dos se aplican también al baseline, que no cambió: su dev se recalculó con la medición nueva.

1. **Fecha exacta, solo en los casos cuyo paso esperado es `proponer_fecha`** (9 en dev, 5 en test). Antes contaban
   también las propuestas que no sirven (feriado, fuera de horario, después del límite, choque). En esos casos el
   agente, bien hecho, no guarda ninguna fecha, así que nunca podía acertarla: en dev falló p10 y p11 con el paso
   correcto, y en test habría llegado como mucho a 5 de 7. Que esas propuestas terminen en repreguntar ya lo mide el
   paso.
2. **`registrar_cancelacion` va antes que la fecha guardada en el mapeo del agente.** En p21 ("tengo que cancelar lo del
   viernes, ¿puede ser el lunes 21 a las 9?") el agente verificó el lunes, registró la cancelación y confirmó la fecha
   nueva: movió la visita en un solo mensaje. Con el mapeo anterior salía `proponer_fecha`; la etiqueta es `cancela`,
   y el paso que corresponde es `reprogramar`.

## Ajustes del agente mirando dev

- **Skill 0.2.5 (02/12), por p09.** El proveedor propuso "mismo dia pero 11.30 te va?"; el agente verificó que servía y
  preguntó "¿Lo confirmamos así?" en vez de guardarlo. Se sumó una línea al prompt: si el proveedor propone día y hora,
  aunque sea como pregunta, y el horario sirve, se confirma sin pedir otra confirmación. Es un ajuste hecho mirando un
  caso de dev, así que ese caso ya no dice cuánto generaliza.

## Guiones de conversación: set de regresión, no de test

Sumado el 03/12, después de la corrida de test. `datos/mantenimiento/conversaciones.json` tiene conversaciones completas,
de pruebas reales a mano, que se corren con `make evaluar-mantenimiento CONVERSACIONES=1` (`docs/mantenimiento.md`, §11).
No entran en las métricas de este plan ni cambian sus reglas: se corren todas las veces que haga falta, se puede ajustar
el agente mirándolos, y por eso no dicen cuánto generaliza. Sirven para ver que un cambio no rompió lo que ya andaba.
Los resultados quedan en `<fecha>-mantenimiento-conversaciones.json`, con un resumen en `.md`.

## Limitaciones

- El agente usa Claude Haiku 5.5, y los casos los escribió un modelo de la misma familia (Claude Code): eso puede
  favorecerlo.
  Además, quien arma el agente conoce los mensajes con los que se lo mide. Casos de test escritos por Daniela: 8 de 31.
  El plan original pedía reescribir al menos 12 de los otros 23: se reemplazó por esos 8 antes de correr ningún modelo.
