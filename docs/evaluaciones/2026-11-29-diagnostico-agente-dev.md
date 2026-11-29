# Diagnóstico del agente en dev, corrida del 2026-11-29

Generado por `consorcio diagnosticar-agente` (sin modelo), router `modelo`, modelo `gemini-3.5-flash-lite`. Spec: `2026-11-29-spec-ciclo-dev.md`. Fallan 2 de 18 mensajes.

| Categoría | Filas | Qué significa |
|---|---|---|
| `intencion` | 4 | el router eligió otro camino |
| `busqueda` | 2 | la búsqueda no trajo secciones relacionadas |

## Fila 2: `busqueda`

- Mensaje: ¿Puedo tener un perro en mi departamento?
- Esperado: `reglamento`. Obtenido: intención `reglamento`, resultado `derivada`, sin el dato esperado
- Router: intencion `reglamento`, pregunta_reescrita `¿Puedo tener un perro en mi departamento?`
- Motivo de la consulta: la búsqueda no encontró secciones relacionadas
- Respuesta: No encuentro respaldo suficiente en los documentos del consorcio para responder con seguridad. Derivo la consulta a la administración.
- Traza: `tr-e30a7db23601cd9f598a2cfe39a296c6`

## Fila 4: `intencion`

- Mensaje: ¿Cuánto salió el service del ascensor en julio?
- Esperado: `expensas`. Obtenido: intención `reglamento`, resultado `derivada`, sin el dato esperado
- Router: intencion `reglamento`, pregunta_reescrita `¿Cuánto salió el service del ascensor en julio?`
- Motivo de la consulta: la búsqueda no encontró secciones relacionadas
- Respuesta: No encuentro respaldo suficiente en los documentos del consorcio para responder con seguridad. Derivo la consulta a la administración.
- Traza: `tr-290a054ff1d29ab6b4c5e493f33e3bb2`

## Propuestas, sin aplicar

Las completa `/ciclo-dev diagnosticar`.
