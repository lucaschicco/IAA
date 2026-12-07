# Diagnóstico del agente en dev, corrida del 2026-11-29

Generado por `consorcio diagnosticar-agente` (sin modelo), router `modelo`, modelo `gemini-3.5-flash-lite`. Spec: `2026-11-29-spec-ciclo-dev.md`. Fallan 1 de 18 mensajes.

| Categoría | Filas | Qué significa |
|---|---|---|
| `busqueda` | 2 | la búsqueda no trajo secciones relacionadas |

## Fila 2: `busqueda`

- Mensaje: ¿Puedo tener un perro en mi departamento?
- Esperado: `reglamento`. Obtenido: intención `reglamento`, resultado `derivada`, sin el dato esperado
- Router: intencion `reglamento`, pregunta_reescrita `¿Puedo tener un perro en mi departamento?`
- Motivo de la consulta: la búsqueda no encontró secciones relacionadas
- Respuesta: No encuentro respaldo suficiente en los documentos del consorcio para responder con seguridad. Derivo la consulta a la administración.
- Traza: `tr-711c914dccd72b040d350a690547460a`

## Propuestas, sin aplicar

Primera vuelta real de `/ciclo-dev diagnosticar` (29/11, `gemini-3.5-flash-lite`, `PAUSA=12`, una sola corrida
de dev). Falla 1 de 18 mensajes, con categoría y evidencia en la traza. No hay filas `sin_clasificar`.

### 1. Fila 2: la búsqueda no relaciona el término del vecino con el del reglamento

- **Causa.** El router acertó: `intencion=reglamento` y `pregunta_reescrita` igual al mensaje, sin período ni
  unidad. La falla está después. En la consulta, el paso `buscar` (`tsvector` en español, sin modelo) devolvió
  `resultados: []`, así que `hay_resultados` fue a `derivar` con el motivo "la búsqueda no encontró secciones
  relacionadas". La consulta no hizo ninguna llamada al modelo (`costo.llamadas = 0`). El reglamento de Los
  Robles habla de "animales" y el mensaje dice "perro": por palabras no hay coincidencia. Es la falla ya
  anotada en la bitácora (02/11 y 21/11) y en `docs/desarrollo/TODO.md` §1.2.
- **Cambio propuesto: ninguno en este ciclo.** La causa es de vocabulario de la búsqueda y está fuera del
  alcance del ciclo. Le corresponde la tarea P1 "Sinónimos o embeddings" del TODO (lista de sinónimos del
  dominio, pesos por título o embeddings con pgvector), que antes hay que medir contra el baseline con
  `make evaluar-consultas`, no con los 18 mensajes del agente.
- **Riesgo de sobreajuste.** Alto en los parches posibles: agregar "perro" o "mascota" al prompt del router,
  o pedirle que reescriba la pregunta con "animales", solo arreglaría este mensaje. **No recomendada.** Una
  instrucción general en el router para reescribir con vocabulario de reglamento cambiaría lo que ve la
  consulta en todas las filas de `reglamento` y `documentos`, y además afectaría el control de palabras
  ajenas, que descuenta las de la pregunta. Si se quiere probar, que la decida Jess y se mida primero con
  `evaluar-consultas`.
- **Choca con una regla con historia:** no.

### Nota: la fila 4 acertó sin ningún cambio

La fila 4 ("¿Cuánto salió el service del ascensor en julio?") fallaba en la corrida anterior del mismo día
(`intencion=reglamento`, por la regla 0.1.2 del router). En esta corrida fue a `expensas` y respondió con el
dato. El skill, el código y el modelo no cambiaron, y los tokens de entrada son los mismos (754): es
variación del modelo, no una corrección. La ambigüedad entre "cuánto salió" un gasto mensual y una obra
sigue abierta en el TODO. Cambiar la regla 0.1.2 lo decide Jess. Por eso la verificación de la spec
("la fila 4 sale con causa `intencion`") no se pudo hacer con esta corrida. Una sola corrida por ciclo no
alcanza para ver filas inestables: conviene tenerlo en cuenta al comparar en `aplicar`, donde una fila así
podría dar un falso "empeora".
