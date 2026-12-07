---
name: ciclo-dev
version: 0.1.0
description: Ciclo de diagnóstico y corrección del agente en la partición dev. `/ciclo-dev diagnosticar` corre dev una vez, encuentra la causa de cada falla en la traza y propone cambios sin aplicarlos. `/ciclo-dev aplicar <n>` aplica una propuesta aprobada hasta que pasen los tests y la revisión, y confirma en dev que nada empeoró. Usar solo cuando la persona lo pide por nombre.
---

# Ciclo de dev

Spec: `docs/desarrollo/2026-11-29-spec-ciclo-dev.md`. Leela antes de empezar si no la tenés en contexto.

El objetivo no es un número de aciertos: es encontrar causas y corregirlas sin sobreajustar 18 mensajes.
Nunca fuerces un mensaje puntual.

Reglas que valen en los dos modos (el hook `.claude/hooks/bloqueos.py` frena las más graves, pero no
dependas de eso):

- No corras test, ni leas `datos/evaluacion/mensajes_agente.csv` ni corridas de test. Trabajás con el
  JSON de dev y con el informe del diagnóstico.
- No toques `datos/evaluacion/`, `src/consorcio/agente/evaluar.py` (con el router de palabras, el
  baseline congelado) ni `.env`.
- No hagas push ni merge sobre `main`. No crees ni borres `.claude/sin-bloqueos`.
- Todo en español, como el resto del repo. Commits chicos, con la línea `Co-Authored-By` que indique la
  sesión.
- Si el proveedor corta por cuota (429 o límite diario): pará, no reintentes, y decilo.
- No escribas en ningún archivo lo que la persona te pase de conversaciones de terceros.

Variables de los comandos dentro del contenedor (`docker compose exec -T app ...` o `make ...`).
`PAUSA=12` es para la capa gratuita de Gemini (15 pedidos por minuto); con un proveedor pago, `PAUSA=0`.

## `/ciclo-dev diagnosticar`

1. Escribí `diagnosticar` en `.claude/ciclo-dev.modo`. Desde ahí el hook solo te deja escribir el informe.
2. `make evaluar-agente PARTICION=dev PAUSA=12`, **una sola vez**. Si falla por cuota, pará.
3. `make diagnosticar-agente`. Deja `docs/evaluaciones/<fecha>-diagnostico-agente-dev.md`, con cada falla
   clasificada.
4. Para cada falla, leé su traza completa en MLflow (el id está en el informe):

   ```bash
   docker compose exec -T app python - <<'EOF'
   import json, mlflow
   mlflow.set_tracking_uri("http://mlflow:5000")
   for s in mlflow.get_trace("<traza>").data.spans:
       print("==", s.name); print(json.dumps(s.outputs, ensure_ascii=False, default=str)[:1500])
   EOF
   ```

5. Completá la sección `## Propuestas, sin aplicar` del informe, numeradas, una por falla (o una para
   varias con la misma causa):
   - **Causa**, con la evidencia: qué paso y qué salida de la traza.
   - **Cambio propuesto**: archivo y qué cambia. Si la causa está fuera del alcance del ciclo (por
     ejemplo, la búsqueda necesita sinónimos), decilo y no propongas un parche.
   - **Riesgo de sobreajuste**: si el cambio solo sirve para ese mensaje (menciona sus palabras, su
     unidad o su mes), marcalo **no recomendada**.
   - **Choca con una regla con historia**: si toca una fila de la tabla de versiones de un skill, decilo
     y no propongas cambiarla: eso lo decide la persona.
   - `sin_clasificar`: explicá por qué no se pudo clasificar. No adivines.
6. Borrá `.claude/ciclo-dev.modo`. Commit del JSON de la corrida y del informe.
7. Pará y mostrale a la persona el resumen: categorías y propuestas, cuáles recomendás y cuáles no. No
   apliques nada.

Umbral: cada falla tiene una categoría distinta de `sin_clasificar` y la evidencia de la traza, o una
explicación de por qué no.

## `/ciclo-dev aplicar <n>`

Solo con una propuesta que la persona aprobó en esta conversación. Si no la aprobó, preguntá.

1. Escribí `aplicar` en `.claude/ciclo-dev.modo`. Anotá el commit actual: es la `<base>`. Creá la rama
   `ciclo/<fecha>-<tema>` desde la rama actual.
2. Escribí primero un test que muestre el problema y comprobá que **falla** con el código actual.
3. Escribí el cambio. Si es un prompt (`skills/*/SKILL.md`): subí `version:`, agregá su fila a la tabla de
   versiones con la falla que lo motivó y una entrada en `docs/desarrollo/bitacora.md`.
4. `ruff check src tests` y los tests de los archivos tocados. Si algo falla, corregí y repetí.
5. Con eso en verde, la suite completa (en dos mitades si hay poca memoria, ver `CLAUDE.md`).
6. `python3 scripts/revisar_cambio.py --base <base>`.
7. Los pasos 4 a 6 tienen **3 intentos**. Si al tercero no pasan: volvé a la rama de origen, borrá la
   rama del ciclo y explicá qué falló.
8. Con todo en verde: commit. La corrida nueva pisa la del mismo día, así que primero guardá la anterior:
   `git show <base>:docs/evaluaciones/<fecha>-agente-dev.json > docs/evaluaciones/<fecha>-agente-dev-antes-<tema>.json`.
   Después `make evaluar-agente PARTICION=dev PAUSA=12` y
   `make diagnosticar-agente COMPARAR=docs/evaluaciones/<fecha>-agente-dev-antes-<tema>.json`, que compara
   **fila por fila** (intención, resultado y `contiene` del router `modelo`) y sale con 1 si no pasa.
9. Si la comparación no pasa (una fila que acertaba deja de acertar, o hay una derivación de menos):
   revertí el commit del cambio, dejalo anotado en la bitácora y explicalo.
10. Borrá `.claude/ciclo-dev.modo`. Commit de la corrida y de la bitácora. Mostrale a la persona: la rama,
    los commits, la comparación fila por fila y qué queda. La unión de la rama la decide ella.

Umbral: `ruff` y la suite en verde, `revisar_cambio.py` sin objeciones y la comparación en dev con
`"pasa": true` (ninguna fila peor y cero derivaciones de menos; los cruces entre consorcios se ven en
`contiene` de las filas de aislamiento).
