# Spec: el agente de mantenimiento con lo mismo que el chat (02/12/2026)

El chat de consorcios tiene una traza completa por mensaje, datos tapados, métricas, el diagnóstico de cada falla desde
la traza, la comparación fila por fila y un ciclo de diagnóstico y corrección con bloqueos por código. El agente
coordinador de mantenimiento (`mantenimiento/coordinador.py`) tiene una parte: un run por mensaje del proveedor y el
run de su evaluación. Esta spec le suma el resto, sin cambiar lo que el agente hace ni cómo se mide.

Se aprueba antes del código; los casos son la definición de terminado. Va en `mlflow/mantenimiento`, que ya tiene unido
`feat/mantenimiento-preventivo` al 02/12, y llega a esa rama con un pull request.

## Lo que no cambia

- **Ningún número de la evaluación.** El paso, la fecha y los escalados de cada caso salen igual: lo nuevo solo agrega
  ids de traza y métricas. Lo comprueba un test que corre dev con el modelo simulado antes y después.
- El baseline (congelado por la regla 3 del plan), el set y el prompt del agente.
- Test no se corre. El plan lo deja para una corrida única.

## Qué tiene el chat y qué se le suma al agente

| En el chat | En el agente de mantenimiento hoy | Qué se suma |
|---|---|---|
| Una traza por mensaje, con la conversación como sesión | Un run `mantenimiento` por mensaje, sin tarea ni sesión | Etiquetas `tarea_id` y `paso`; la sesión de MLflow es la conversación de la tarea (`tarea-<id>`) |
| Todas las llamadas al modelo trazadas | El pedido, el aviso y la interpretación del cierre llaman al modelo fuera de un run | Cada una dentro de `trazar_paso` (`pedido`, `aviso`, `reporte-visita`) |
| Métricas completas por mensaje | Solo el costo | Llamadas, tokens, segundos, herramientas usadas y si guardó, canceló o escaló |
| Datos personales tapados | Tapado general; el contexto no viaja en el estado | Nombre y contacto de los proveedores en la lista de conocidos (ya hecho) |
| Desde cada mensaje se llega a su traza (`turnos.mlflow_traza_id`) | Sin enlace | **Fase 2:** columna `mlflow_traza_id` en `tareas_eventos` |
| La revisión de la administración, colgada de la traza | La administración aprueba o edita el pedido y el aviso, y confirma el cierre, sin pasar por MLflow | **Fase 2:** ese veredicto como evaluación humana en la traza de la llamada |
| La evaluación es un run con métricas, y cada caso lleva su traza | El run no registra métricas y el detalle no tiene la traza | Métricas del resumen en el run e `mlflow_traza_id` en cada caso |
| `diagnosticar-agente` y `--comparar` | No hay | `diagnosticar-mantenimiento` y su `--comparar` |
| `/ciclo-dev`, `revisar_cambio.py` y el hook | Pensados para el chat | El mismo ciclo, con el módulo como parámetro |

## A. Trazas y métricas

1. `coordinador.atender`: el run suma `tarea_id`, `paso=respuesta-proveedor` y la sesión `tarea-<id>`. El contexto ya
   viaja por afuera del estado; se le agrega `tarea_id`, opcional (la evaluación no tiene tarea). Métricas al salir:
   `llamadas`, `tokens_entrada`, `tokens_salida`, `segundos_modelo`, `costo_usd`, `herramientas`, `guardo`, `cancelo`,
   `escalo`, `error`. `Resultado` suma `traza_id`.
2. `redactar_pedido`, `avisos.redactar` e `interpretar_cierre` corren dentro de `trazar_paso` con su paso. El nodo del
   contador queda como está (`mantenimiento_pedido`, `mantenimiento_aviso`, `mantenimiento_cierre`).
3. Nada del proveedor en las etiquetas: ids y conteos.

## B. Evaluación y diagnóstico

1. `evaluar-mantenimiento` registra en su run las métricas del resumen (paso, fecha exacta, etiqueta, escalados de más
   y de menos, errores, costo, segundos) y guarda `mlflow_traza_id` en cada caso.
2. `consorcio diagnosticar-mantenimiento [archivo] [--comparar ANTERIOR]`, sin modelo, como `diagnosticar-agente`:
   solo dev; por defecto la última `<fecha>-mantenimiento-agente-dev.json`. Lee de la traza las herramientas que usó el
   agente, con sus argumentos y resultados, y clasifica cada falla en la primera categoría que se cumple:

| Categoría | Regla |
|---|---|
| `error_modelo` | el caso terminó con error del modelo |
| `sin_traza` | no hay traza, o no tiene las herramientas |
| `limite_herramientas` | llegó a 5 llamadas a herramientas |
| `escalado_de_mas` / `escalado_de_menos` | salió `escalar` sin corresponder, o al revés |
| `no_guardo` | `verificar_horario` dio que sirve y no hubo `confirmar_visita` (el caso p09) |
| `fecha_distinta` | `confirmar_visita` guardó otra fecha que la esperada |
| `guardo_de_mas` | guardó una fecha y se esperaba repreguntar |
| `cancelacion` | registró una cancelación sin corresponder, o no la registró |
| `cierre_etiqueta` | en un cierre, la etiqueta interpretada no es la esperada |
| `sin_clasificar` | ninguna de las anteriores |

   Deja `docs/evaluaciones/<fecha>-diagnostico-mantenimiento-dev.md`, con la sección de propuestas que no pisa.
3. `--comparar` compara caso por caso `acierta_paso`, `acierta_inicio` y `acierta_etiqueta`, y los escalados de menos.
   Sale con 1 si un caso que acertaba deja de acertar o si aparece un escalado de menos.

## C. El ciclo, con el módulo como parámetro

- `/ciclo-dev [agente|mantenimiento] diagnosticar` y `/ciclo-dev [agente|mantenimiento] aplicar <n>`. Sin módulo, el
  agente del chat, como hoy. La skill suma una tabla por módulo: el comando de evaluación, el del diagnóstico, el set, lo
  protegido y el skill que se puede ajustar.
- `scripts/revisar_cambio.py` protege también `datos/mantenimiento/`, `mantenimiento/evaluar.py` y
  `mantenimiento/baseline.py`, y compara lo agregado a `skills/mantenimiento/` con los mensajes de dev de `casos.csv`.
- `.claude/hooks/bloqueos.py` frena también `--confirmar-test`, la lectura de `datos/mantenimiento/casos.csv` fuera de
  `evaluar-mantenimiento`, las corridas `mantenimiento-*-test*.json` y la edición de lo protegido.
- El umbral es el mismo: cada falla con su causa en la traza y ningún caso peor. Hoy dev da 33 de 33 en paso: el ciclo no
  tiene nada que corregir ahí, y no busca un número. Sirve para diagnosticar lo que aparezca y para que un ajuste no
  rompa lo que anda.

## D. Fase 2, con cambio de esquema

1. Migración nueva: `tareas_eventos.mlflow_traza_id`, nullable. Lo llenan los eventos que nacen de una llamada al modelo
   (`mensaje_agente`, `pedido`, `aviso`, `reporte_visita`).
2. Cuando la administración aprueba o edita un pedido o un aviso, o confirma o corrige la interpretación de un cierre, el
   veredicto (`aprobado_sin_cambios`, `editado`, `rechazado`; en el cierre, `confirmado` o `corregido`) se cuelga de la
   traza de esa llamada como evaluación humana, como `registrar_revision` en el chat. Solo el veredicto: el texto final
   queda en Postgres.
3. Sin MLflow, nada de esto frena la aprobación.

## Casos

A y B (MLflow de mentira, base de prueba):

1. Un mensaje del proveedor deja un run con `tarea_id`, `paso`, la sesión `tarea-<id>` y las métricas de A1; `Resultado`
   trae `traza_id`.
2. El pedido, el aviso y el cierre quedan cada uno en un run `mantenimiento-<paso>`.
3. Sin MLflow, el agente responde lo mismo.
4. La evaluación en dev con el modelo simulado da el mismo detalle antes y después del cambio, salvo `mlflow_traza_id`.
5. El run de la evaluación tiene las métricas del resumen.
6. Una corrida armada con un caso de cada categoría: cada uno con su categoría. p09 sale como `no_guardo`.
7. Una corrida de test no se diagnostica; sin MLflow, todo `sin_traza` y no falla.
8. `--comparar`: cambiar un acierto por otro no pasa; un escalado de menos no pasa.

C:

9. `revisar_cambio.py`: tocar `datos/mantenimiento/`, `evaluar.py` o `baseline.py` de mantenimiento frena; copiar 5
   palabras de un mensaje de dev al skill de mantenimiento frena; 4 no.
10. El hook frena `--confirmar-test`, `cat datos/mantenimiento/casos.csv` y una corrida de test de mantenimiento;
    `make evaluar-mantenimiento` en dev pasa.

D:

11. Un evento del agente guarda su `mlflow_traza_id`; aprobar sin cambios, editar y corregir cuelgan el veredicto que
    corresponde; sin MLflow, aprobar funciona igual.
12. `alembic check` sin diferencias.

## Verificación

- `ruff` y la suite completa en la rama.
- Una corrida real de dev con Claude Haiku 5.5 (unos 0,02 USD): mismos números que la del 02/12, trazas con sesión y
  herramientas visibles en MLflow, y `diagnosticar-mantenimiento` sin fallas para clasificar.

## Para decidir antes del código

1. ¿La fase 2 ahora, o primero A, B y C? La fase 2 suma una migración en la rama de Dani y toca la aprobación en la web,
   que ella sigue construyendo. Recomiendo A, B y C ahora y la fase 2 cuando ella termine la parte 8.
2. ¿Se lo comentás a Dani antes? A, B y C tocan sus archivos (`coordinador.py`, `avisos.py`, `cierre.py`, `evaluar.py`)
   en pocas líneas, pero ella los está cambiando todos los días.
