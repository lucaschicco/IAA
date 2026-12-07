# Spec: ciclo de diagnóstico y corrección en dev (29/11/2026)

Sube un nivel la autonomía del trabajo sobre el agente sin abrir la puerta al sobreajuste. Hoy cada paso
pasa por Jess. Con este ciclo, Claude corre la evaluación, diagnostica y aplica, y Jess aprueba dos
cosas: qué se cambia y el resultado. Esta spec se aprueba antes del código; los casos de la sección
"Casos" son la definición de terminado.

Tiene dos partes:

- **A. Diagnóstico:** corre dev una vez, encuentra la causa de cada falla en la traza y propone un
  cambio. No toca nada.
- **C. Corrección:** aplica un cambio que Jess aprobó y repite hasta que los tests pasen, con un
  máximo de intentos. Al final corre dev una vez para comprobar que nada empeoró.

(La parte B, sumar mensajes a dev, la escribe Jess a mano: si los escribiera el modelo, la evaluación
sería circular.)

## Qué no hace

- No busca un número de aciertos. No hay meta del tipo "17 de 18": un umbral así empuja a forzar los
  mensajes que faltan, que es sobreajustar.
- No cambia el prompt ni el código por su cuenta: en A solo propone; en C aplica lo aprobado.
- No corre test ni lee sus mensajes.
- No toca las etiquetas del set, el medidor (`agente/evaluar.py`) ni el router de palabras: el baseline
  queda congelado como está desde el 23/11.
- No hace push ni merge.

## A. Diagnóstico

### A1. `consorcio diagnosticar-agente` (código, sin modelo)

```
consorcio diagnosticar-agente [docs/evaluaciones/<fecha>-agente-dev.json] [--router modelo|palabras]
make diagnosticar-agente [ARCHIVO=...] [ROUTER=modelo]
```

- Por defecto toma la corrida de dev más reciente de `docs/evaluaciones/` y el router `modelo`.
- No acepta corridas de test: si el JSON dice `"particion": "test"`, corta y lo dice.
- Para cada fila que falla (intención, resultado o `contiene` en false), junta:
  - de la traza de MLflow (`mlflow_traza_id`), la salida del paso `router`: intención, período,
    unidad, `que`, `texto`;
  - de Postgres, por `turno_id`, el `error` del turno y, si pasó por una consulta, el `motivo` de la
    tabla `consultas`.
- Le asigna **una categoría, por reglas, en este orden** (la primera que se cumple):

| Categoría | Regla |
|---|---|
| `proveedor` | el turno tiene `error` (cuota, 429, caída) |
| `sin_traza` | no hay traza, o la traza no tiene el paso `router` |
| `intencion` | la intención no es la esperada |
| `dato_no_dicho` | el router devolvió un período cuyo año, o una unidad, que no aparecen en el mensaje ni antes en la conversación |
| `expensas_sin_datos` | expensas, intención correcta, resultado `sin_datos` |
| `busqueda` | la consulta derivó porque no encontró secciones |
| `cita` | la consulta derivó porque ninguna cita se verificó |
| `citas_no_alcanzan` | la consulta derivó porque el modelo dijo que las citas no alcanzan |
| `control` | la consulta derivó por el control de números o de palabras |
| `contenido` | intención y resultado correctos, pero la respuesta no contiene el dato |
| `sin_clasificar` | ninguna de las anteriores |

  Los textos exactos de cada `motivo` se toman del código al implementar. Si uno no se puede
  distinguir, la fila cae en `sin_clasificar`: no se adivina.
- Escribe `docs/evaluaciones/<fecha>-diagnostico-agente-dev.md`: un resumen por categoría y, para cada
  fila, el mensaje, lo esperado, lo obtenido, la salida del router y el motivo. Son datos de la demo,
  sin datos personales.
- Imprime el resumen en JSON por stdout.

### A2. Propuestas (Claude, en la sesión)

La skill `/ciclo-dev diagnosticar` (ver "Dónde vive el ciclo"):

1. Corre `make evaluar-agente PARTICION=dev PAUSA=12`, **una sola vez**.
2. Corre `make diagnosticar-agente`.
3. Para cada falla, lee la traza completa y agrega al informe, en una sección "Propuestas, sin aplicar":
   - la causa, con la evidencia de la traza (qué paso, qué salida);
   - el cambio propuesto: archivo y qué cambia;
   - **el riesgo de sobreajuste**: si el cambio solo sirve para ese mensaje (menciona sus palabras,
     su unidad, su mes), se dice, y la propuesta pasa a "no recomendada";
   - si choca con una regla con historia del prompt (la tabla de versiones de
     `skills/agente/SKILL.md`), lo dice y no propone cambiarla: eso lo decide Jess.
4. Se detiene. No edita nada fuera del informe.

**Umbral de A:** cada falla termina con una categoría que no es `sin_clasificar` y con la evidencia de la
traza, o con una explicación de por qué no se pudo clasificar. No depende de cuántas fallas haya.

## C. Corrección

La skill `/ciclo-dev aplicar <número de propuesta>`, sobre una propuesta que Jess aprobó:

1. Crea una rama `ciclo/<fecha>-<tema>` desde la rama actual.
2. Escribe primero un test que falle con el comportamiento actual, y comprueba que falla.
3. Escribe el cambio.
4. Corre `ruff` y los tests de los archivos tocados; si algo falla, corrige y vuelve a correr.
5. Con eso en verde, corre la suite completa.
6. Corre `scripts/revisar_cambio.py` (abajo).
7. Si todo pasa: commit, y una corrida de dev para confirmar (`PAUSA=12`).
8. Compara esa corrida con la anterior, **fila por fila**.

**Umbral de C**, todo a la vez:

- `ruff` sin errores y la suite completa en verde;
- `revisar_cambio.py` sin objeciones;
- en la corrida de confirmación: ninguna fila que acertaba deja de acertar (intención, resultado o
  `contiene`), cero derivaciones de menos y cero cruces entre consorcios.

**Cuándo para:**

- se cumple el umbral: deja el informe y espera la revisión de Jess;
- 3 intentos de los pasos 4 a 6 sin pasar: revierte la rama y explica qué falló;
- la corrida de confirmación empeora una fila: revierte el commit y lo informa;
- el proveedor corta por cuota: para sin reintentar y lo informa.

Un ciclo corre dev como mucho dos veces: una en A y otra en C. Con la capa gratuita de Gemini son unos
100 a 150 pedidos.

### `scripts/revisar_cambio.py` (código, sin modelo)

Revisa el diff de la rama contra su base y falla, con el motivo, si:

- se modificó o borró una línea de un test existente (agregar tests sí se puede). Si un cambio
  necesita tocar un test viejo, como pasó el 29/11 con seis tests del período, el ciclo para y lo
  pregunta;
- se tocó `datos/evaluacion/`, `src/consorcio/agente/evaluar.py` o `router_palabras`;
- se borró o se cambió una fila de la tabla de versiones de un skill;
- un archivo de `skills/` contiene el texto de un mensaje de dev, entero o 5 palabras seguidas;
- cambió un `SKILL.md` sin subir su `version:`, o sin una entrada nueva en `docs/desarrollo/bitacora.md`.

## Bloqueos (hooks de Claude Code)

Por hook, no por instrucción. Un hook `PreToolUse` frena:

- todo comando con `--test-final`, `TEST_FINAL` o `--particion test`;
- leer `datos/evaluacion/mensajes_agente.csv` o un JSON de una corrida de test. El ciclo trabaja con
  el JSON de dev y el informe de A, que solo tienen dev;
- editar `datos/evaluacion/`, `src/consorcio/agente/evaluar.py` y `.env`;
- `git push`, `git merge` y `git rebase` sobre `main`;
- en `/ciclo-dev diagnosticar`, editar cualquier archivo que no sea el informe.

## Dónde vive el ciclo

- `src/consorcio/agente/diagnostico.py` y el comando `diagnosticar-agente` en `cli.py`, más el
  objetivo en el `Makefile`.
- `scripts/revisar_cambio.py`.
- `.claude/skills/ciclo-dev/SKILL.md`: los pasos de A2 y C. Lleva `version:` como los otros skills.
- `.claude/hooks/bloqueos.py`, registrado en `.claude/settings.local.json`, que no se commitea: así el
  ciclo no les impone los hooks a los demás integrantes. Si el grupo lo quiere para todos, se pasa a
  `.claude/settings.json`.

## Casos (tests con el modelo de mentira y la base de prueba)

`diagnosticar-agente`:

1. Una corrida con una fila de cada categoría (detalle armado a mano, trazas y turnos de mentira): cada
   fila queda con su categoría.
2. El período inventado del 29/11 (`2024-08` ante "agosto"): `dato_no_dicho`. El año dicho en un mensaje
   anterior de la conversación no cuenta como inventado.
3. Una fila sin traza: `sin_traza`, y el comando no falla.
4. Un JSON de test: corta sin escribir nada.
5. MLflow apagado: todas las filas quedan en `sin_traza` y el informe lo dice arriba.
6. El informe no repite filas que aciertan.

`revisar_cambio.py`, sobre repos de git armados en `tmp_path`:

7. Agregar un test: pasa. Cambiar una línea de un test existente: falla.
8. Tocar `datos/evaluacion/` o `agente/evaluar.py`: falla.
9. Copiar al skill 5 palabras seguidas de un mensaje de dev: falla. 4 palabras: pasa.
10. Cambiar un `SKILL.md` sin subir `version:`: falla. Con la versión subida y una entrada en la
    bitácora: pasa.
11. Borrar una fila de la tabla de versiones: falla.

Hook de bloqueos, con una tabla de comandos y rutas de entrada y la decisión esperada:

12. Los bloqueos de la sección anterior, cada uno con un caso que frena y otro parecido que pasa (por
    ejemplo, `make evaluar-agente PARTICION=dev` pasa; con `TEST_FINAL=1` frena).

## Verificación

- `make lint` y la suite completa en el Codespace.
- Una vuelta real de A con `gemini-3.5-flash-lite` sobre la corrida del 29/11: las filas 2 y 4 tienen
  que salir con su causa (2: búsqueda, "perro" no encuentra "animales"; 4: intención, por la regla
  0.1.2), y la 4 sin una propuesta que cambie la regla.
- Una vuelta real de C con un cambio chico aprobado, para ver el ciclo completo, incluida la reversión
  si algo falla.

## Decisiones (Jess, 29/11, al aprobar la spec)

1. Los hooks son solo locales: se registran en `.claude/settings.local.json` de quien los quiera y no se
   les imponen a los demás integrantes.
2. El ciclo corre dentro de una sesión de Claude Code, con la skill, no con `claude -p` sin sesión.
3. C se aplica tanto a cambios de código como a cambios del prompt, siempre aprobados y con
   `revisar_cambio.py` en verde.

## Cambios al implementar

- **`.claude/sin-bloqueos`.** Con los bloqueos siempre prendidos, Claude tampoco podría ayudar con la
  corrida final en test ni con un cambio aprobado al medidor, como la pausa del 29/11. Si existe ese
  archivo, los bloqueos del ciclo se apagan. El push y el merge sobre `main` siguen bloqueados. El archivo
  lo crea o lo borra una persona desde su terminal, y el hook no deja que Claude lo toque.
- **`diagnosticar-agente --comparar ANTERIOR`.** `evaluar-agente` guarda una sola corrida por día, así que
  la de confirmación pisa la anterior, y la comparación fila por fila es parte del umbral: la hace el
  código, no el modelo. La skill guarda antes la corrida anterior con `git show <base>:...`. El comando
  sale con 1 si una fila empeora o si hay una derivación de menos.
- **Los cruces entre consorcios** no tienen una columna propia en la corrida. Se ven en `contiene` de
  las filas de aislamiento, así que entran en la comparación fila por fila.
- **El hook es una barrera contra errores, no un sandbox:** revisa el texto de cada comando, y un comando
  armado para esquivarlo podría pasar. Un `Grep` sobre la raíz o sobre `datos/` también se frena, porque
  leería el set completo, salvo que `glob` o `type` lo acoten a otros archivos.
