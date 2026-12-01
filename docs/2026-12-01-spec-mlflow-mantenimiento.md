# Spec: MLflow en el mantenimiento preventivo (01/12/2026)

El diseño del módulo (`docs/mantenimiento.md`, §6) dice que las llamadas al modelo "quedan trazadas en MLflow
como el resto del sistema" y que su costo "también va a MLflow". Esta spec dice cómo, para lo que ya está
construido (la revisión diaria) y para lo que viene (las partes 6 a 8, que llaman al modelo). Se aprueba antes
del código; los casos de la sección "Casos" son la definición de terminado.

Va en la rama `mlflow/mantenimiento`, que sale de `feat/mantenimiento-preventivo`. Llega a esa rama con un pull
request, cuando Dani lo acepte. Los cambios son chicos y en pocos archivos, para no chocar con lo que ella sigue
construyendo.

## Qué ya da MLflow en el resto del sistema

- **Un run por proceso** (ingesta, consulta, turno del chat, evaluación), con etiquetas (canal, consorcio,
  modelo, versión del skill) y métricas (tokens, costo, segundos, resultado). Sirve para comparar corridas y
  ver la evolución en el tiempo.
- **Una traza por proceso que llama al modelo**: cada paso con su entrada, su salida y su demora, armada por el
  autolog de LangChain. Sirve para diagnosticar: el 29/11, la traza mostró que el router inventaba el año.
- **Datos personales tapados** en cada span, antes de que salga hacia MLflow (`observabilidad._tapar_span`).
- **MLflow caído no frena nada**: el proceso sigue sin trazas.

## A. La revisión diaria (ya construida, sin modelo)

`revisar(ahora)` corre dentro de `trazar_corrida("mantenimiento-revision", etiquetas)`:

- **Etiquetas del run:** `fecha` (la de `ahora`, en Buenos Aires), `simulada` (si vino `--fecha` o el botón de
  la demo) y `origen` (`cli` o `web-demo`).
- **Métricas del run:**
  - `tareas_creadas`, `recordatorios`, `planes_salteados`, `tareas_salteadas`, `consorcios`,
    `consorcios_con_error`, `segundos`;
  - `escalados` (el total) y `escalados_<motivo>` para cada motivo de la lista cerrada de `tareas.py`, en 0 si
    no hubo. Así se puede graficar cada motivo en el tiempo sin huecos.
- **Una traza con un span por consorcio** (`mlflow.start_span`, porque acá no hay LangChain): entrada
  `consorcio` y `fecha`; salida, los conteos de ese consorcio. Si un consorcio falla, su span queda con estado
  de error y el tipo de la excepción. Así se ve qué consorcio falló y cuánto tardó cada uno.
- **El botón "Correr revisión" de la demo** (`revisar_consorcio` desde la web) usa el mismo run, con
  `origen=web-demo` y un solo consorcio.
- **Solo conteos e ids, nunca texto:** no se registran nombres de equipos, de proveedores ni textos de las
  tareas. La lista de planes y tareas salteados sigue yendo al log y al resumen de la CLI, no a MLflow.

## B. Las llamadas al modelo (partes 6 a 8, todavía no construidas)

Para que cada llamada nueva quede trazada sin repetir código, se agrega
`mantenimiento/trazas.py` con un contexto:

```python
with trazar_paso("respuesta-proveedor", consorcio_id=cid, tarea_id=tarea.id, origen="web") as (traza, contador):
    salida = invocar_estructurado(contador, "mantenimiento_respuesta", sistema, usuario, Esquema)
# al salir del contexto, las métricas del contador (llamadas, tokens, costo, segundos) van al run solas
```

- **Pasos:** `pedido`, `respuesta-proveedor`, `aviso` y `reporte-visita`, los cuatro de §6 del diseño. El run se
  llama `mantenimiento-<paso>`.
- **Etiquetas:** `consorcio`, `tarea_id`, `paso`, `origen`. Nunca el nombre del proveedor ni su contacto.
- **Contador:** con `consorcio_id`; el nodo es `mantenimiento_<paso>`, así el costo llega a `gastos_modelo` con
  un nodo propio, como pide §6.
- **Métricas del run:** al salir del contexto, `contador.resumen()` (llamadas, tokens, costo y segundos), como
  en la ingesta.
- **La traza** la arma el autolog de LangChain, como en el resto: el prompt, la salida estructurada y la demora,
  con los datos tapados.
- **Si MLflow no está**, el contexto entrega una traza inactiva y un contador igual: la llamada sigue.

Esta parte deja listo el contexto y sus tests. Las llamadas las escribe Dani al construir las partes 6 a 8.

## C. Dos arreglos que hacen falta para A y B

1. **`_skill_de`** (`observabilidad.py`) devuelve `ingesta` para cualquier nombre desconocido: un run de
   mantenimiento quedaría etiquetado con la versión del skill de ingesta. Pasa a devolver `mantenimiento` para
   los nombres que empiezan así.
2. **`version_skill`** (`ingesta/skill.py`) lanza una excepción si el skill no existe, y `skills/mantenimiento/`
   todavía no existe. Dentro de `trazar_corrida`, esa excepción se toma como "MLflow no disponible" y apaga las
   trazas un rato para todo el proceso. Pasa a devolver `sin-skill`.

## D. Privacidad: los proveedores en el tapado

Las partes 6 a 8 van a poner en las trazas el texto del proveedor y el pedido, que nombra al proveedor. El tapado
ya cubre mails, teléfonos, CUIT y DNI por su forma, pero un nombre suelto solo se tapa si está en la lista de la
base (`datos_personales.conocidos_vigentes`). Se suman a esa lista `proveedores.nombre` y `proveedores.contacto`.

## Fuera de alcance

- Las acciones de la web (aprobar un pedido, confirmar una fecha, reportar una visita) no van a MLflow: ya quedan
  en `tareas_eventos`, en Postgres. Duplicarlas no agrega nada.
- La evaluación de §11 del diseño (intención de las respuestas de los proveedores): cuando exista, usa
  `trazar_corrida("evaluacion-mantenimiento", …)` como `evaluar-agente`. No se construye ahora.
- No se toca nada del chat, el router ni la búsqueda (§12 del diseño).

## Archivos

- `src/consorcio/mantenimiento/revision_diaria.py`: el run, las métricas y los spans por consorcio.
- `src/consorcio/web/mantenimiento.py`: el botón de la demo con `origen=web-demo`.
- `src/consorcio/mantenimiento/trazas.py` (nuevo): `trazar_paso`.
- `src/consorcio/observabilidad.py`: `_skill_de`.
- `src/consorcio/ingesta/skill.py`: `version_skill` sin skill.
- `src/consorcio/datos_personales.py`: proveedores en la lista de conocidos.
- Documentación: `docs/observabilidad.md` (qué guarda MLflow de mantenimiento), `docs/mantenimiento.md` (§6),
  `src/LEEME.md` y la bitácora.

## Casos (tests con un MLflow de mentira y la base de prueba)

1. Una revisión con la demo sembrada: un run `mantenimiento-revision` con las etiquetas y las métricas de A, y
   `escalados_<motivo>` en 0 para cada motivo que no ocurrió.
2. Las métricas coinciden con el resumen que devuelve `revisar`, en un escenario con tareas creadas, un
   recordatorio y un escalado.
3. Un consorcio que falla: `consorcios_con_error` en 1, su span con estado de error y los demás consorcios
   revisados.
4. Sin MLflow configurado, o caído: `revisar` devuelve lo mismo que con MLflow, sin error.
5. Ni las etiquetas ni las métricas del run contienen el nombre de un equipo ni de un proveedor de la semilla.
6. El botón de la demo deja un run con `origen=web-demo`.
7. `trazar_paso` con una llamada de mentira al modelo: el run se llama `mantenimiento-<paso>`, lleva `consorcio`,
   `tarea_id` y `paso`, y el contador registra el nodo `mantenimiento_<paso>`. Sin MLflow, la llamada se hace
   igual.
8. `_skill_de("mantenimiento-revision") == "mantenimiento"`, y `version_skill` de un skill que no existe da
   `sin-skill` sin dejar MLflow marcado como caído.
9. El nombre y el contacto de un proveedor cargado aparecen tapados en un span.

## Verificación

- `make lint` y la suite completa.
- `make revisar-mantenimiento` (o el comando con `--fecha`) con la demo y MLflow levantado: el run en la vista
  de runs, con sus métricas, y la traza con un span por consorcio.

## Para decidir antes del código

1. ¿Se lo comento a Dani antes de empezar, o se lo presentás vos con la spec aprobada? El pull request es a su
   rama, así que tiene que estar de acuerdo.
2. ¿Hago ahora la parte B, el contexto para las llamadas futuras, o solo A, C y D, y dejamos B para cuando Dani
   construya las partes 6 a 8? Recomiendo hacerla ahora: así las llamadas nacen trazadas.
