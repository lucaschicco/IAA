# Spec: MLflow en el mantenimiento preventivo (01/12/2026)

El diseño del módulo (`docs/mantenimiento.md`, §6) dice que las llamadas al modelo "quedan trazadas en MLflow
como el resto del sistema" y que su costo "también va a MLflow". Esta spec deja eso listo para cuando el módulo
llame al modelo (partes 6 a 8: el pedido, la respuesta del proveedor, el aviso y el reporte de la visita).

Va en la rama `mlflow/mantenimiento`, que sale de `feat/mantenimiento-preventivo`, y llega a esa rama con un pull
request. Son cambios chicos, casi todos en archivos nuevos, para no chocar con lo que se sigue construyendo.

**Alcance (decisión de Jess, 01/12):** solo las llamadas al modelo. La revisión diaria no usa modelo y queda
como está: lo que hace ya se registra en `tareas_eventos`.

## Qué da MLflow en el resto del sistema

- Un run por proceso, con etiquetas (consorcio, modelo, versión del skill) y métricas (tokens, costo, segundos).
- Una traza con cada paso, su entrada, su salida y su demora, armada por el autolog de LangChain.
- Los datos personales tapados en cada paso, antes de salir hacia MLflow (`observabilidad._tapar_span`).
- Si MLflow no está, el proceso sigue sin trazas.

## A. `trazar_paso`, para cada llamada al modelo

`src/consorcio/mantenimiento/trazas.py`:

```python
with trazar_paso("respuesta-proveedor", consorcio_id=cid, tarea_id=tarea.id) as (traza, contador):
    salida = invocar_estructurado(contador, nodo("respuesta-proveedor"), sistema, usuario, Esquema)
```

- **Pasos:** `pedido`, `respuesta-proveedor`, `aviso` y `reporte-visita`, los cuatro de §6 del diseño. Otro
  nombre da `ValueError`. El run se llama `mantenimiento-<paso>`.
- **Consorcio obligatorio** (`exigir_consorcio`), como en el resto de la capa de datos.
- **Etiquetas:** `consorcio`, `tarea_id`, `paso` y `origen`. Nunca el nombre ni el contacto del proveedor.
- **Contador:** con `consorcio_id`; `nodo(paso)` da `mantenimiento_<paso>`, así el costo llega a `gastos_modelo`
  con un nodo propio, como pide §6.
- **Métricas:** al salir, `contador.resumen()` (llamadas, tokens, costo, segundos). También si la llamada falló:
  el run queda `FAILED` y lo gastado, registrado.
- **La traza** la arma el autolog de LangChain, con los datos tapados.
- **Sin MLflow**, la traza queda inactiva y la llamada se hace igual.

Las llamadas las escribe Dani al construir las partes 6 a 8; con esto, nacen trazadas.

## B. Dos arreglos que hacen falta

1. **`_skill_de`** (`observabilidad.py`) devolvía `ingesta` para cualquier nombre desconocido: un run de
   mantenimiento quedaba etiquetado con la versión del skill de ingesta. Ahora devuelve `mantenimiento`.
2. **`version_skill`** (`ingesta/skill.py`) lanzaba una excepción si el skill no existe, y
   `skills/mantenimiento/` todavía no existe. Dentro de `trazar_corrida`, esa excepción se tomaba como "MLflow no
   disponible" y apagaba las trazas un rato para todo el proceso. Ahora devuelve `sin-skill`.

## C. Los proveedores en el tapado

Las trazas de esas llamadas van a tener el texto del proveedor y el pedido, que lo nombra. El tapado ya cubre
mails, teléfonos, CUIT y DNI por su forma; un nombre suelto solo se tapa si está en la lista de la base. Se suman
`proveedores.nombre` y `proveedores.contacto` a `datos_personales.cargar_conocidos`.

## Fuera de alcance

- La revisión diaria (decisión del 01/12, arriba).
- Las acciones de la web (aprobar, confirmar, reportar): ya quedan en `tareas_eventos`.
- La evaluación de §11 del diseño: cuando exista, usa `trazar_corrida("evaluacion-mantenimiento", …)`.

## Casos (`tests/test_mantenimiento_trazas.py`)

1. Un paso con una llamada de mentira: run `mantenimiento-<paso>`, etiquetas `consorcio`, `tarea_id`, `paso` y
   `origen`, `skill_version` en `sin-skill`, nodo `mantenimiento_<paso>` y las métricas del contador.
2. Sin MLflow: traza inactiva y la llamada se hace igual.
3. Un error dentro del paso: run `FAILED`, con lo gastado registrado, y la excepción sigue.
4. Paso desconocido o consorcio vacío: `ValueError`.
5. Los cuatro pasos del diseño y sus nodos.
6. `_skill_de("mantenimiento-…") == "mantenimiento"`; `version_skill` de un skill que no existe da `sin-skill`; un
   run de mantenimiento no deja MLflow marcado como caído.
7. Las etiquetas no traen datos del proveedor.
8. El nombre y el contacto de un proveedor cargado quedan tapados.

## Verificación

- `ruff` y la suite completa en la rama: 1257 tests en verde (01/12).
- Con MLflow levantado, cuando exista la primera llamada: el run `mantenimiento-<paso>` en la vista de runs y su
  traza, con el texto del proveedor tapado.
