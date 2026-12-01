# Agente en dev con Claude Haiku 5.5: variación entre corridas (29/11/2026)

Antes de la corrida única de test, que se hace con Haiku 5.5 (el modelo de producción), se corrió dev tres
veces con el mismo código y el mismo skill (router 0.1.5). El objetivo era doble:

- ver qué filas cambian de una corrida a otra, para darle margen al número de test;
- ver si el prompt, ajustado con `gemini-3.5-flash-lite`, se comporta igual con Haiku.

No se cambió nada entre corridas ni después de verlas.

## Cómo se reproduce

```bash
docker compose exec -T -e LLM_PROVIDER=anthropic -e LLM_MODEL=claude-haiku-5-5 app \
  consorcio evaluar-agente datos/evaluacion/mensajes_agente.csv --particion dev --router ambos --sin-detalle
```

Cada corrida pisa `2026-11-29-agente-dev.json`, así que se copió a `2026-11-29-agente-dev-haiku-<n>.json`.
Sin pausa: Haiku no tiene el límite de 15 pedidos por minuto de la capa gratuita de Gemini.

## Resultados, router `modelo`

| Corrida | Intención | Resultado | `contiene` | Derivaciones de más | De menos | USD | Segundos (mediana / p95) |
|---|---|---|---|---|---|---|---|
| 1 | 18/18 | 18/18 | 10/10 | 0 | 0 | 0,0066 | 1,01 / 5,32 |
| 2 | 18/18 | 17/18 | 9/10 | 1 | 0 | 0,0066 | 1,04 / 5,40 |
| 3 | 18/18 | 18/18 | 10/10 | 0 | 0 | 0,0066 | 1,04 / 4,66 |

El router de palabras (baseline congelado) da 10/18 en intención y en resultado en las tres.

La intención no varió en ninguna fila. La única fila inestable es la 2 ("perro"), que acertó en 2 de 3.

## La fila 2

- **Por qué encuentra la sección.** En las tres corridas, el router reescribió la pregunta agregando "según
  el reglamento del consorcio". "Reglamento" aparece en el texto de la sección de la demo, y la búsqueda la
  trae con puntaje 0,1. "Perro" sigue sin encontrar "animales". Es una coincidencia de la demo, no una
  solución: con un reglamento real de muchas secciones, la misma palabra traería cualquiera. Además, la
  reescritura agrega palabras que el vecino no dijo, algo que el prompt del router pide evitar.
- **Por qué derivó en la corrida 2.** `extraer` y `verificar` dejaron la cita correcta, pero `redactar` agregó
  una explicación propia ("El texto no menciona perros en particular, pero la prohibición general alcanza a
  cualquier animal…"). `verificar_respuesta` la frenó por la cuota de palabras ajenas: "respuesta sin respaldo:
  habla de cosas que no están en las fuentes". Es el control funcionando como fue diseñado. Prefiere derivar
  antes que responder con palabras que no están en la fuente, aunque acá la inferencia era razonable.

No se propone ningún cambio por esta fila. Ajustar la cuota o el prompt de `redactar` mirando un solo mensaje
sería sobreajustar. La causa de fondo es la búsqueda: TODO §1.2, sinónimos o embeddings.

## Qué significa para test

Con Haiku, el router acierta la intención en las 18 filas de dev las tres veces. La variación está en la
cadena de la consulta, no en el router: aparece en una fila, que depende de una coincidencia de palabras.
Si en test una fila de reglamento deriva por el control de palabras, puede ser esta misma variación y no un
error del router.
