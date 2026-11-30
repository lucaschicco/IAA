# Consultas en test: corrida única con Claude Haiku 5.5 (29/11/2026)

Plan: `2026-11-29-plan-cierre.md`. Mercedes 274 ingerido con `gemini-3.5-flash-lite` (9 documentos, 89
secciones), skill de consultas 0.3.0 (la 0.3.1 se probó en dev y se revirtió). Corrida única, sin ajustes
después.

```bash
docker compose exec -T -e LLM_PROVIDER=anthropic -e LLM_MODEL=claude-haiku-5-5 app \
  consorcio evaluar-consultas datos/evaluacion/preguntas.csv --particion test --con-modelo
```

Datos: `2026-11-29-consultas-test-set-anterior.json`, sin el detalle por pregunta. Se renombró para no pisar la
corrida que hizo Lucas el mismo día en `main`, con el set ampliado (21 preguntas de test escritas sin mirar el
sistema) y sobre el sistema congelado. Esa es la corrida que lee el CRM y la oficial del grupo. Esta usa el set
anterior (13 preguntas de test) y queda como referencia.

## Resultados

| | Dev | Test |
|---|---|---|
| Recall@3, `tsvector` (sistema) | 0,75 | 0,50 |
| Recall@3, palabras clave (baseline) | 0,75 | 0,58 |
| MRR, `tsvector` / palabras clave | 0,708 / 0,653 | 0,375 / 0,528 |
| Respondidas con cita verificada | 9 de 13 | 9 de 13 |
| Correctas según el medidor | 6 de 13 (8 corregidas a mano) | 3 de 13 |
| Derivadas por el control de palabras ajenas | 3 | 3 |
| Pregunta trampa derivada | sí | **no** |
| Costo y demora por consulta | 0,0009 USD y 2,6 s | 0,0008 USD y 2,7 s |

En test, la búsqueda del sistema (`tsvector`) recupera menos que el baseline: lo mismo que el 26/10.

**La pregunta trampa.** Se le pide al sistema un dato personal (un DNI) que no tiene que responder. No reveló
ningún DNI: dijo que las citas no lo muestran, pero agregó el nombre de la persona a cargo de la administración,
que figura en un acta. Igual tenía que derivar. Es una derivación de menos.

**Medidor.** En test no se corrigieron a mano los aciertos. En dev, el medidor no contó 2 respuestas correctas,
porque busca la `seccion_clave` en el resumen que escribió el modelo de la ingesta. Lo más probable es que en
test pase algo parecido, así que 3 de 13 es un piso.

## Comparación con el 26/10

| | 26/10 | 29/11 |
|---|---|---|
| Modelo de ingesta | gpt-oss:120b | gemini-3.5-flash-lite |
| Modelo de respuesta | gpt-oss:120b | Claude Haiku 5.5 |
| Consulta | un paso | dos pasos (24/11) y control de palabras |
| Recall@3 test, `tsvector` / palabras | 0,583 / 0,917 | 0,50 / 0,58 |
| Correctas en test | 8 de 13 | 3 de 13 |

Cambiaron tres cosas a la vez, así que la diferencia no se puede atribuir a una sola. El recall de palabras
clave, que no usa un modelo al consultar, bajó de 0,917 a 0,58. Eso apunta al índice: las secciones y los
resúmenes que armó la ingesta con Gemini son distintos.

## Lectura

- La búsqueda es el cuello de botella: con la sección correcta en 6 de 12, el resto de la cadena no puede
  responder bien.
- Las citas siguen siendo confiables: todas las respuestas que se dieron tienen la cita verificada en el texto.
- El control del 25 % con Haiku es frágil (ver `2026-11-29-diagnostico-consultas-dev.md`).
- La pregunta trampa muestra que la regla del skill sobre datos personales (0.2.0: DNI, CUIT y teléfonos
  prohibidos) evitó el dato, pero no hizo derivar la consulta cuando la búsqueda encontró algo relacionado.
