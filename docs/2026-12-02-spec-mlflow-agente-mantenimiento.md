# Spec: la capa de MLflow en el agente de mantenimiento (02/12/2026)

El agente coordinador de mantenimiento y todo el módulo son de Dani. Esta spec agrega solo la capa de MLflow, para que
el agente quede registrado como el chat de consorcios: una traza completa por llamada al modelo, la conversación de la
tarea como sesión, métricas completas, datos tapados y la evaluación con sus métricas y la traza de cada caso.

**Alcance (decisión de Jess, 02/12):** solo MLflow. No cambia lo que hace el agente, su prompt, sus herramientas, el
set, el baseline ni cómo se mide. Las herramientas de diagnóstico y el ciclo de corrección quedan fuera.

Se aprueba antes del código; los casos son la definición de terminado. Va en `mlflow/mantenimiento`, que tiene unido
`feat/mantenimiento-preventivo` al 02/12, y llega a esa rama con un pull request.

## Qué tiene hoy y qué se suma

| | Hoy | Con esta capa |
|---|---|---|
| Mensaje del proveedor (`coordinador.atender`) | Un run `mantenimiento`, con el costo como única métrica | Run `mantenimiento-respuesta-proveedor` con `tarea_id`, la conversación de la tarea como sesión (`tarea-<id>`) y métricas completas |
| Pedido (`redactar_pedido`) | La llamada al modelo queda fuera de un run | Run `mantenimiento-pedido` |
| Aviso (`avisos.redactar`) | Igual | Run `mantenimiento-aviso` |
| Cierre (`interpretar_cierre`) | Igual | Run `mantenimiento-reporte-visita` |
| Evaluación (`evaluar-mantenimiento`) | Un run sin métricas | Las métricas del resumen en el run y `mlflow_traza_id` en cada caso |
| Proveedores en las trazas | Tapado por forma (mails, teléfonos) | También su nombre y su contacto (ya hecho) |

## Cómo

1. **`trazar_paso`** (`mantenimiento/trazas.py`, ya existe) suma tres cosas:
   - recibe un `contador` existente, porque esas funciones ya reciben el suyo;
   - abre un paso raíz con el nombre del run, así la traza se arma entera aunque la llamada esté adentro de otra
     función, y desde ahí fija la sesión cuando se la pasan (`tarea-<id>`);
   - acepta etiquetas extra (las de Dani: `mantenimiento_proveedor`, `mantenimiento_modelo`).
   - **Cambio al implementar:** el consorcio pasa a ser opcional. La evaluación arma el contexto del agente sin
     consorcio (`consorcio_id=None`), y exigirlo la habría roto. Sin consorcio, la etiqueta va vacía.
2. **Métricas del mensaje del proveedor** al salir: las del contador (`llamadas`, `tokens_entrada`, `tokens_salida`,
   `segundos_modelo`, `costo_usd`) y `herramientas`, `guardo`, `cancelo`, `escalo`, `error`. La lista de herramientas
   usadas sigue como etiqueta, como hoy.
3. **`ContextoCoordinador.tarea_id`**, opcional: `conversacion.py` lo pasa al armar el contexto; la evaluación no lo
   tiene. Es el único dato nuevo en el módulo, y solo lo lee la capa de MLflow.
4. **Evaluación:** el run registra las métricas de `resumir` (paso, fecha exacta, etiqueta, escalados de más y de menos,
   errores, costo y segundos) y cada caso suma `mlflow_traza_id`, la traza que dejó.
5. **Nada del proveedor en las etiquetas:** ids y conteos. El texto queda en la traza, tapado.

## Lo que no cambia

- Ningún resultado de la evaluación: el detalle sale igual, salvo `mlflow_traza_id`. Lo comprueba un test.
- Sin MLflow, o con MLflow caído, el agente y la evaluación funcionan igual.
- Test no se corre.

## Fuera de alcance

- Enlazar cada evento de `tareas_eventos` con su traza y colgar de la traza la aprobación de la administración: suman una
  columna y tocan la web del módulo. Quedan como sugerencia para Dani.
- Diagnóstico de fallas y ciclo de corrección sobre el agente de mantenimiento.

## Casos (`tests/test_mantenimiento_trazas.py`, MLflow de mentira)

1. Un mensaje del proveedor deja un run `mantenimiento-respuesta-proveedor` con `tarea_id`, `paso`, las etiquetas de Dani,
   la sesión `tarea-<id>` y las métricas de "Cómo" 2.
2. `redactar_pedido`, `avisos.redactar` e `interpretar_cierre` dejan cada uno su run, con el nodo de siempre en el
   contador.
3. `trazar_paso` con un contador existente usa ese, y abre el paso raíz con la sesión.
4. Sin MLflow, el agente responde lo mismo.
5. La evaluación en dev con el modelo simulado da el mismo detalle con y sin la capa, salvo `mlflow_traza_id`.
6. El run de la evaluación tiene las métricas del resumen.
7. Las etiquetas no traen el nombre ni el contacto del proveedor.

Los casos de la spec anterior (`2026-12-01-spec-mlflow-mantenimiento.md`: `trazar_paso`, `_skill_de`, `version_skill` y los
proveedores en el tapado) siguen valiendo.

## Verificación

- `ruff` y la suite completa en la rama: 15 tests de la capa en `test_mantenimiento_trazas.py`.
- Una corrida real de dev con Claude Haiku 5.5 (unos 0,02 USD): mismos números que la del 02/12, y en MLflow cada
  mensaje con su sesión, sus herramientas y su costo.

## Cambios del 03/12, después de mirar la VM

- Una corrida de mantenimiento lleva el proveedor y el modelo de mantenimiento, no los del chat
  (`observabilidad._etiquetas_modelos`).
- La sesión `tarea-<id>` se fija sola en los cuatro pasos cuando hay tarea; el aviso y el cierre reciben la tarea.
- El cierre lleva el usuario de la administración, por su número.
- Cada paso mide `segundos` y `excepcion`, además de lo del contador.

