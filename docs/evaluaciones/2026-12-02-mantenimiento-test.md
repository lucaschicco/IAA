# Mantenimiento en test: corrida final del agente y del baseline (02/12/2026)

Corrida única de la partición test, según el plan `2026-12-01-plan-mantenimiento.md`. Los dos métodos corrieron el mismo
día, sobre los mismos 31 casos, con el código del commit `5b9a457`. El único cambio sin commitear en ese momento era cómo
muestra el historial el detalle de la tarea, que no toca la evaluación. El agente corrió con la skill de mantenimiento
0.3.0: la sección `agente` es la de la 0.2.5, porque la 0.3.0 solo sumó `redactar_aviso`. Nada se ajustó después de ver
los resultados.

```bash
docker compose exec app consorcio evaluar-mantenimiento --metodo baseline --particion test --confirmar-test
docker compose exec app consorcio evaluar-mantenimiento --metodo agente --particion test --confirmar-test
```

El agente usa `MANTENIMIENTO_LLM_PROVIDER=anthropic` y `MANTENIMIENTO_LLM_MODEL=claude-haiku-5-5`. Los datos están en
`2026-12-02-mantenimiento-baseline-test.json` y `2026-12-02-mantenimiento-agente-test.json`.

## Resultados

| Test (31 casos) | Paso | Fecha exacta | Escalados de más | Escalados de menos | Errores del modelo | Costo | Mediana |
|---|---|---|---|---|---|---|---|
| Baseline | 18 de 31 | 4 de 5 | 4 | 5 | 0 | 0 USD | 0 s |
| Agente | **29 de 31** | 4 de 5 | **0** | **1** | 1 | 0,0168 USD | 2,34 s |

| Por tipo y autor | Baseline, paso | Agente, paso |
|---|---|---|
| Proveedor (20) | 15 de 20 | 18 de 20 |
| Cierre (11) | 3 de 11 (etiqueta 2 de 11) | 11 de 11 (etiqueta 11 de 11) |
| Escritos por Claude (23) | 11 de 23 | 22 de 23 |
| Escritos por Daniela (8) | 7 de 8 | 7 de 8 |

- **Costo y latencia del agente:** proveedor 0,0152 USD (mediana 3,13 s); cierre 0,0016 USD (mediana 0,93 s).
- **Pares en el paso:** aciertan los dos en 16 casos, solo el agente en 13 y solo el baseline en 2 (p23 y p38). No hay
  ningún caso en que fallen los dos.
- **Fecha exacta:** cada método falla un caso distinto, el agente p23 y el baseline p24.

## El criterio del plan se cumple

El plan pide las tres condiciones, y las tres se cumplen:

- **Paso siguiente:** el agente acierta en más casos, 29 de 31 contra 18 de 31.
- **Fecha exacta:** el agente no es peor, 4 de 5 los dos.
- **Escalados de menos:** el agente no tiene más, 1 contra 5.

**La hipótesis se sostiene:** en test, el agente interpreta mejor que el baseline. La diferencia está sobre todo en el
cierre (11 de 11 contra 3 de 11) y en los rechazos y cancelaciones del proveedor, que el baseline confunde con mensajes
ambiguos o con aceptaciones.

## Los tres casos que falló el agente

- **p23** ("me qda mejor el miercoles"): se esperaba que aceptara el miércoles 15:00 que se le había ofrecido. El agente
  no guardó la fecha y volvió a preguntar. Es su única falla de fecha exacta.
- **p38** ("La última vez estuvimos mucho tiempo para cobrar, no me conviene trabajar así"): se esperaba que lo escalara
  como rechazo. El agente se lo pasó a la administración como una consulta, sin escalar. Es su único escalado de menos.
- **p40** ("complicadisima esa semana. La siguiente se sirve?"): el agente terminó en error.
  - **No falló el modelo, fue el límite de herramientas.** Lo muestra la traza de MLflow (corrida
    `d0c244b40be14324bcad67134c7b33b4`).
    - En la primera llamada pidió `ver_horarios_libres` sin filtro.
    - En la segunda pidió cinco más a la vez, una por cada día de la semana siguiente (del 01/02 al 05/02 de 2027).
    - Con 1 + 5 = 6 se pasaba del máximo de 5 por mensaje (`MAX_HERRAMIENTAS`), así que el grafo terminó sin
      ejecutarlas. En el sistema real, el proveedor habría leído "Gracias, la administración te responde por acá" y el
      mensaje habría quedado como pregunta para la administración.
  - **Cuenta como acierto de paso por cómo se mide un error.** Según la regla 7 del plan, un error en un caso de
    proveedor cuenta como `repreguntar`, y eso era lo esperado. No acertó: no repreguntó.
  - **En sentido estricto, el agente acertó 28 de 31.** Igual supera al baseline (18 de 31), y el criterio se cumple
    igual.
  - El "etiqueta 0 de 1" de proveedor en la salida del comando también es este caso: al agente no se le mide la etiqueta
    en los mensajes del proveedor, pero un error se registra como etiqueta errada.

## Los 8 casos escritos por una persona

En los 8 casos que escribió Daniela empatan: 7 de 8 cada uno. El agente falla p38 y el baseline falla c23. En sentido
estricto, sin contar p40, el agente acertó 6 de 8. Con 8 casos, uno mueve 12,5 puntos: no se puede concluir nada sobre
ese subconjunto. Tampoco se puede descartar que parte de la diferencia en los 23 casos escritos por Claude venga de que
Claude escribió también el baseline y el agente (plan, regla 2).

## Dev y test

- **Dev:** el agente dio 33 de 33 (skill 0.2.5), pero ese resultado está ajustado. La última línea del prompt salió de
  mirar p09 en dev (`docs/desarrollo/bitacora.md`, 02/12), y antes se habían hecho dos cambios de medición también mirando dev (ver
  el plan).
- **Test:** la medida que vale es la de test, 29 de 31 (28 de 31 en sentido estricto).
- **Baseline:** pasa de 32 de 33 en dev a 18 de 31 en test, como anticipaba el plan: sus palabras clave se eligieron
  mirando dev.

## Limitaciones

- **Lo que no evalúa este test:** cualquier cambio que se le haga al agente desde ahora (prompt, herramientas, límites o
  modelo). Por ejemplo, subir el límite de herramientas o dejar que `ver_horarios_libres` pida un rango de días resolvería
  un caso como p40. Cualquier cambio así queda sin medir, y no se vuelve a correr test.
- **El caso p40:** muestra un modo de falla que dev no tenía. Ante "la semana siguiente", el agente pide los horarios día
  por día y choca con el límite.
- **Tamaño del set:** con 31 casos, uno mueve 3,2 puntos. Los resultados se informan como cantidades y casos.
- **Datos del trabajo:** el set no los tiene, así que el agente recibió datos genéricos ("visita de mantenimiento", "el
  edificio").
