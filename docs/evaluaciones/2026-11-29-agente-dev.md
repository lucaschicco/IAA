# Evaluación del agente en dev, 29/11/2026

Resultados de `evaluar-agente` en la partición dev, según el plan fijado el 21/11
(`2026-11-21-plan-agente.md`). Test todavía no se corrió. Datos crudos, en esta carpeta:

- `2026-11-29-agente-dev-skill-0.1.3.json`: primera corrida, con el prompt del router 0.1.3.
- `2026-11-29-agente-dev.json`: segunda corrida, con el arreglo del período (skill 0.1.4).

## Con qué modelo se corrió (y en qué se aparta del plan)

El plan preveía `gpt-oss:120b` por Ollama, y repetir con Haiku 5.5 si aparecía una clave paga. Dev se
corrió con **`gemini-3.5-flash-lite`**, en la capa gratuita de AI Studio. Las dos configuraciones usan
el mismo modelo, como pide la regla 3, así que la comparación entre routers vale. Lo que no se puede
decir con estos números es cuánto acierta el sistema que se entrega: en producción, el grupo usa
**Claude Haiku 5.5**. Por eso **test se corre con Haiku 5.5**.

La capa gratuita permite 15 pedidos por minuto. La segunda corrida usó `--pausa 12`: 12 segundos entre
mensajes, que no cuentan en la demora medida.

## Cómo reproducirlo

```bash
make sembrar-demo
make evaluar-agente PARTICION=dev PAUSA=12        # LLM_PROVIDER=google_genai, LLM_MODEL=gemini-3.5-flash-lite
```

Para la primera corrida: `git checkout 3e0b932` (sin `--pausa`, que todavía no existía).

## Resultados

18 mensajes: 9 directos y 9 indirectos.

| | Modelo, skill 0.1.3 | Modelo, skill 0.1.4 | Palabras clave |
|---|---|---|---|
| Intención correcta | 17 | 17 | 10 |
| Resultado correcto | 12 | **16** | 10 |
| Contiene el dato (sobre 10) | 4 | **8** | 6 |
| Indirectos: intención correcta (sobre 9) | 8 | 8 | 1 |
| Derivaciones de más | 2 | 2 | 6 |
| Derivaciones de menos | 0 | 0 | 1 |
| Cruces entre consorcios | 0 | 0 | 0 |

El router de palabras dio lo mismo en las dos corridas. La tabla muestra la segunda.

Pares de intención (los dos aciertan / solo el modelo / solo palabras / ninguno): 10 / 7 / 0 / 1. Lo
que el modelo acierta de más son los indirectos (filas 6, 8, 10, 12, 14, 15 y 18), como dice la
hipótesis. **Es dev**: la hipótesis se juzga en test.

### Lo que cambió entre las dos corridas: el año inventado

Con el skill 0.1.3, el router del modelo acertaba la intención en 4 de los 5 mensajes de expensas,
pero el resultado en ninguno. La traza de MLflow del caso 3 mostró la causa. Ante "¿Cuánto tengo que
pagar de expensas en agosto?", el router devolvía `periodo: "2024-08"`, y las liquidaciones de la demo
son de 2026. El router de palabras no completa el año y acertaba esos mismos casos.

Arreglo, en el código y en el prompt (`docs/desarrollo/bitacora.md`, 29/11):

- en el código, `agente/nodos.py` usa el período del router solo si el año aparece en lo que escribió
  el vecino; si no aparece, busca la liquidación más reciente de ese mes;
- en el prompt, el skill del agente 0.1.4 pide el período solo cuando el vecino dice el mes y el año.

Expensas pasó de 0 a 4 de 5.

### Lo que sigue fallando

| Fila | Mensaje | Qué pasa | Por qué |
|---|---|---|---|
| 2 | "¿Puedo tener un perro en mi departamento?" | Va bien a reglamento y deriva, con los dos routers | La búsqueda por palabras no une "perro" con "animales". Es de la búsqueda, no del router (TODO, sinónimos) |
| 4 | "¿Cuánto salió el service del ascensor en julio?" | Va a reglamento con los dos routers, y deriva | El modelo aplica la regla 0.1.2 del prompt: "¿Cuánto salió la obra?" va a reglamento. Separar un gasto mensual de una obra cambia el criterio del router. Queda para decidir; no se ajusta solo para que acierte esta fila |

Las dos derivaciones de más del router del modelo son justamente estas dos filas: deberían
responderse y terminan en la bandeja.

## Costo y demora

Router del modelo, segunda corrida, por mensaje:

| | Mediana | p95 |
|---|---|---|
| Segundos, el mensaje entero | 1,19 | 5,20 |
| Segundos, solo el router (traza de MLflow) | 0,90 | 2,01 |
| Tokens | 840 | 1.909 |

Por camino, la mediana va de 1,0 a 1,2 s; reglamento tarda más (3,4 s), porque suma dos llamadas de la
consulta con cita.

Costo de los 18 mensajes: **0,0088 USD** con `gemini-3.5-flash-lite` (0,30 y 2,50 USD por millón de
tokens), unos 0,0005 USD por mensaje. Los mismos tokens, con los precios de Haiku 5.5 de `config.py`,
darían 0,0024 USD. Es una estimación: Haiku no usa los mismos tokens.

El router de palabras no llama al modelo: el costo es solo el de los 3 mensajes de reglamento, que
llaman al modelo en la consulta con cita (0,0017 USD), y la mediana es de 0,42 s.

En la primera corrida, la cuota por minuto rechazó pedidos, y los reintentos llevaron el p95 del router
de palabras a 36 s. Por eso se agregó la pausa, y la segunda corrida no tuvo ningún rechazo.

## Qué falta

- Test, una sola vez y con Claude Haiku 5.5: `make evaluar-agente PARTICION=test TEST_FINAL=1 PAUSA=…`
  (con una clave paga alcanza con `PAUSA=0`). Antes, mirar el gasto del mes por `TOPE_USD_MENSUAL`.
- Decidir la fila 4 antes de test. Si se decide no tocarla, se informa como límite conocido.
