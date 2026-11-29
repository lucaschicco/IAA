# Plan de cierre: evaluación de consultas e informe (29/11/2026)

Aprobado por Jess el 29/11, antes de empezar. Lo ejecuta Claude en una sesión de Claude Code, de punta a punta,
y para solo en las condiciones de abajo. Rama: `cierre/2026-11-29`, que sale de `mlflow/trazas-y-evaluacion`.

## Punto de partida

- El agente ya se evaluó en dev y en test con Claude Haiku 5.5 (`2026-11-29-agente-test.md`). En test, las 3
  preguntas de reglamento derivaron porque el control de palabras ajenas frenó lo que redactó Haiku.
- Los 9 documentos de Mercedes 274 que usa `datos/evaluacion/preguntas.csv` se ingirieron con
  `gemini-3.5-flash-lite`: 89 secciones, 0,27 USD a precio de lista. La ingesta no se repite.
- Ingerir con Gemini y responder con Haiku es una decisión de diseño. El recall@3 depende del índice armado por
  Gemini, y las respuestas, de Haiku, que es el modelo de producción.

## Pasos

1. Recall@3 en dev, sin modelo: `tsvector` contra palabras clave.
2. Consultas en dev con Haiku (`--con-modelo`).
3. Diagnóstico de cada falla: búsqueda, cita, citas que no alcanzan, control o contenido. Se cuentan las
   respuestas correctas que frena el control. Informe: `2026-11-29-diagnostico-consultas-dev.md`.
4. Como máximo 2 cambios aplicados sin consultar, que cumplan todo esto:
   - son generales: no mencionan palabras, unidades ni fechas de una pregunta;
   - no tocan una regla con historia de un skill, el umbral del 25 %, el set ni el medidor;
   - tienen primero un test que falla, después lint y la suite en verde, y `scripts/revisar_cambio.py` sin
     objeciones (3 intentos);
   - la comparación en dev, de consultas y del agente, no empeora ninguna fila ni agrega derivaciones de menos.
     Si empeora, se revierte y se anota.

   Lo que no cumpla estos criterios queda como propuesta, sin aplicar.
5. Test de consultas, una sola vez, con Haiku y las versiones finales. Antes de correrlo, Claude se detiene y
   Jess crea `.claude/sin-bloqueos`, que borra al terminar.
6. Informe (§8.1, §9 y §10), TODO y bitácora. Commits chicos.

## Límites

- Haiku: como máximo 0,50 USD en todo el cierre, medidos en `gastos_modelo` (al empezar, el total de Haiku era de
  0,0636 USD). Gemini y otros proveedores no se usan.
- No se toca: `datos/evaluacion/`, `agente/evaluar.py`, `.env`, los tests existentes, el hook ni
  `.claude/sin-bloqueos`.
- No se hace push, ni merge, ni nada sobre `main`.

## Condiciones de parada

- El proveedor corta por cuota o falla la facturación.
- El gasto se acerca al tope.
- Un cambio no pasa al tercer intento.
- Aparece un problema de infraestructura que no sea trivial.
- Algo exigiría mandar datos a otro proveedor.
- Hay que modificar un test existente.

## Al final

Un resumen con la rama, los commits, los números de dev y de test, los cambios aplicados con su comparación, las
propuestas sin aplicar y el gasto total. Unir la rama y hacer el push lo decide Jess.
