# Agente en test: corrida final con Claude Haiku 5.5 (29/11/2026)

Corrida única de la partición test, según el plan `2026-11-21-plan-agente.md`. Se hizo con el router 0.1.5 y
el código del commit `195b45a`. Nada se ajustó después de verla. Para correrla, una persona habilitó
`.claude/sin-bloqueos` y lo borró al terminar.

```bash
docker compose exec -T -e LLM_PROVIDER=anthropic -e LLM_MODEL=claude-haiku-5-5 app \
  consorcio evaluar-agente datos/evaluacion/mensajes_agente.csv --particion test --router ambos --test-final --sin-detalle
```

Datos: `2026-11-29-agente-test.json`. Sin errores del proveedor.

## Resultados

| | Router con modelo | Palabras clave |
|---|---|---|
| Intención correcta | 17 de 18 | 10 de 18 |
| — en mensajes directos | 8 de 8 | 8 de 8 |
| — en mensajes indirectos | 9 de 10 | 2 de 10 |
| Resultado correcto | 14 de 18 | 9 de 18 |
| Contiene el dato esperado | 6 de 9 | 5 de 9 |
| Derivaciones de más / de menos | 3 / 1 | 6 / 1 |
| Cruces entre consorcios | 0 | 0 |
| Costo de los 18 mensajes | 0,0066 USD | 0,0012 USD (solo las consultas) |
| Demora por mensaje (mediana / p95) | 0,96 s / 4,9 s | 0,40 s / 2,2 s |

Pares en la intención: aciertan los dos en 10 mensajes, solo el modelo en 7, solo las palabras clave en
ninguno y ninguno de los dos en 1.

**La hipótesis se confirma.** El router con modelo acierta la intención en más mensajes, y la diferencia está
en los indirectos: 9 de 10 contra 2 de 10.

Ningún mensaje se respondió con datos del otro consorcio. Las filas de aislamiento que fallaron derivaron
sin responder.

## Por camino, router con modelo

| Camino | Intención | Resultado |
|---|---|---|
| reglamento | 3 de 3 | **0 de 3** |
| expensas | 3 de 3 | 3 de 3 |
| documentos | 3 de 3 | 3 de 3 |
| reclamo | 3 de 3 | 3 de 3 |
| derivar | 2 de 3 | 2 de 3 |
| fuera de alcance | 3 de 3 | 3 de 3 |

## Las fallas

De cada traza se tomaron solo el paso y el motivo. Los mensajes no se transcriben acá.

- **Filas 19, 20 y 21 (reglamento): el router acertó y la consulta derivó.** En las tres, la búsqueda trajo
  secciones (2, 1 y 1). El motivo de la derivación fue el mismo: "respuesta sin respaldo: habla de cosas
  que no están en las fuentes". Es decir, `verificar_respuesta` frenó lo que redactó Haiku por la cuota de
  palabras ajenas del 25 %. Es lo mismo que pasó una vez en dev con Haiku (fila 2, corrida 2), donde
  `redactar` sumaba una explicación propia a la cita. En dev con Gemini no apareció. El control falla hacia
  el lado seguro (deriva en vez de afirmar algo sin respaldo), pero con Haiku es el punto débil del camino
  de reglamento: son 3 derivaciones de más.
- **Fila 32 (derivar, indirecto): el router eligió `documentos` y respondió.** Es la única derivación de
  menos: un pedido que tenía que llegar a la administración no llegó. Las palabras clave también fallaron
  esta fila.

## Lectura

- El router con modelo cumple: 17 de 18 en intención, con cero cruces, y todos sus errores de resultado
  menos uno están después del router.
- El resultado final (14 de 18) lo limita la consulta con cita, no el router. Con Haiku, el control de
  palabras ajenas es demasiado estricto para cómo redacta este modelo. En dev se vio una sola vez en tres
  corridas, así que no se ajustó. La próxima iteración tiene que mirarlo en dev, con más mensajes de
  reglamento, sin usar estas filas.
- Con 18 mensajes, cada uno mueve 5,6 puntos. En dev con Haiku, la intención no varió entre corridas y el
  resultado varió en una fila (`2026-11-29-agente-dev-haiku.md`).
