# Router: tres pasos basados en papers, solo en dev (29/11/2026)

Sigue a `2026-11-29-lora-router.md`. **Todo se midió en dev; test no se corrió.** Los conteos usan las etiquetas
del set v2 después de la revisión del grupo (b6601e8: en dev solo cambia r36, de reclamo a derivar). Los JSON por
mensaje guardan la puntuación de cuando se corrieron, así que `experimentos/lora-router/papers/analizar.py` vuelve a
puntuar cada corrida contra el CSV de hoy. Referencia: Haiku 38/34 y e5 → Haiku 38/33 (intención / resultado).

- **Sets:**
  - **real** = `mensajes_agente.csv`, dev 18. Son los mensajes del benchmark.
  - **v2** = `mensajes_router_v2.csv`, dev 40. Es sintético, de otro pedido que el de entrenamiento.
- Código y forma de reproducirlo: `experimentos/lora-router/papers/LEEME.md`. Números por mensaje:
  `docs/evaluaciones/lora-router/papers/`.
- Costo: menos de US$ 0,01. No se llamó a Haiku de nuevo; todas las corridas nuevas son locales, en la GPU.

## Paso 1: formato y contenido por separado

### 1a y 1c. JSON válido contra `SalidaRouter` y contenido correcto, con y sin formato forzado

"Contenido" es la intención que escribió el modelo, aunque el JSON no valide: se lee del inicio de la respuesta. En
producción, un JSON inválido deriva, así que esa intención se pierde. Ref: arXiv 2609.23742.

| Set | Modelo | Variante | JSON válido | Intención si válido | Intención (contenido) | Intención (producción) | Resultado |
|---|---|---|---|---|---|---|---|
| real | Haiku 5.5 | tool calling | 18/18 | 17/18 | 17 | 17 | 17 |
| real | Qwen3 1.7B | prompt | 18/18 | 13/18 | 13 | 13 | 10 |
| real | Qwen3 1.7B | forzada | 17/18 | 12/17 | 12 | 12 | 11 |
| real | Qwen3 0.6B | prompt | 11/18 | 4/11 | 4 | 4 | 4 |
| real | Qwen3 0.6B | forzada | 12/18 | 6/12 | **9** | 6 | 5 |
| real | LFM2 700M | prompt | 1/18 | 1/1 | 2 | 1 | 3 |
| real | LFM2 700M | forzada | 15/18 | 7/15 | 7 | 7 | 6 |
| real | LoRA Q4_K_M | prompt | 18/18 | 15/18 | 15 | 15 | 11 |
| real | LoRA Q4_K_M | forzada | 17/18 | 15/17 | **16** | 15 | 13 |
| v2 | Haiku 5.5 | tool calling | 40/40 | 38/40 | 38 | 38 | 34 |
| v2 | Qwen3 1.7B | prompt | 37/40 | 26/37 | 26 | 26 | 18 |
| v2 | Qwen3 1.7B | forzada | 40/40 | 29/40 | 29 | 29 | 25 |
| v2 | LoRA Q4_K_M | prompt | 38/40 | 35/38 | 35 | 35 | 26 |
| v2 | LoRA Q4_K_M | forzada | 37/40 | 34/37 | **37** | 34 | 28 |

(Los modelos del benchmark en el set real son las corridas en GPU; Gemma 3 270M y LFM2 350M no llegan a 1 de 18 en
intención en ninguna variante.)

- **Forzar el formato arregla la forma, no el contenido.** LFM2 700M pasa de 1 a 15 JSON válidos y sigue en 7 de
  intención. En Qwen3 1.7B, forzar no cambia la intención en el set real y la sube 3 en v2.
- **En el LoRA, el formato se come aciertos.** Forzado, escribe la intención correcta en 37 de 40 (v2), pero 3
  respuestas no validan y en producción quedan 34. Pasa lo mismo con Qwen3 0.6B en el set real: 9 contra 6.
- **Real contra v2:** el LoRA forzado da 15/18 (83 %) en el real y 34/40 (85 %) en v2: no aparece la caída de lo
  sintético a lo real que se temía. Haiku: 94 y 95 %. Con 18 mensajes, eso es ±1 mensaje.

### 1b. El bucle en `unidad`: cuantización y gramática

`repeat_penalty` ya estaba en 1 en el Modelfile y en el modelo de Ollama (`ollama show --parameters`), y
`correr.py` pide temperatura 0. Esa hipótesis queda descartada. Ref: arXiv 2607.09791.

**Cuantización.** Es el mismo adaptador y el mismo camino (fusión → GGUF f16 con llama.cpp b12849 → `llama-quantize`).
La imatrix se calibró con 64 ejemplos de **entrenamiento** en ChatML, 191 bloques de 512 tokens. Todo forzado.

| Set | Modelo | GGUF | JSON válido | Bucles (tope de tokens) | Intención | Resultado | Deriva de más / de menos | p95 (GPU) |
|---|---|---|---|---|---|---|---|---|
| v2 | Haiku 5.5 | — | 40 | 0 | 38 | 34 | 4 / 0 | — |
| v2 | LoRA | Q4_K_M sin imatrix (el de hoy) | 37 | 3 | 34 | 28 | 10 / 0 | 14,3 s |
| v2 | LoRA | **Q4_K_M con imatrix del dominio** | **40** | **0** | **37** | **32** | 5 / 0 | 1,4 s |
| v2 | LoRA | Q8_0 | 38 | 2 | 36 | 30 | 8 / 0 | 5,5 s |
| v2 | Qwen3 1.7B base | Q4_K_M de unsloth (con imatrix) | 40 | 0 | 29 | 25 | 7 / 5 | — |
| v2 | Qwen3 1.7B base | Q4_K_M propio, sin imatrix | 38 | 0 | 28 | 26 | 8 / 4 | — |
| real | Haiku 5.5 | — | 18 | 0 | 17 | 17 | 1 / 0 | — |
| real | LoRA | Q4_K_M sin imatrix | 17 | 1 | 15 | 13 | 3 / 1 | 19,4 s |
| real | LoRA | **Q4_K_M con imatrix** | **18** | 0 | **17** | 14 | 3 / 1 | 1,2 s |
| real | LoRA | Q8_0 | 18 | 0 | 17 | 14 | 3 / 1 | 1,4 s |
| real | Qwen3 1.7B base | Q4_K_M propio | 15 | 0 | 10 | 9 | 5 / 2 | 1,1 s |

- **La imatrix arregla el bucle en dev:** 0 de 40 y 0 de 18, contra 3 y 1 sin ella. Q8_0, con más bits pero sin
  calibrar, sigue con 2. Así que no alcanza con la precisión: importa la calibración. Si importa que sea del
  dominio se verificó después (1b'): ayuda, pero con un efecto chico.
- **El mismo adaptador en Hugging Face (nf4, sin GGUF) da 40/40 JSON válidos** (paso 2b). El bucle viene de la
  cuantización GGUF sin calibrar, no del entrenamiento.
- **El efecto del LoRA, separado del de la cuantización:** el base con el mismo camino propio da 28 en v2 (el de
  unsloth, 29). Las dos cuantizaciones del base rinden casi igual. El LoRA suma de 6 a 9 mensajes de intención
  según el GGUF.
- **Con la regla del plan, en dev v2, el LoRA con imatrix cumple los criterios 1 a 4:**
  - intención 37 contra 38 (−2,5 puntos);
  - resultado 32 contra 34 (−5 puntos, justo en el límite);
  - 0 derivaciones de menos;
  - 0 % de formato con fallas.
- **En el set real, en cambio, deriva de menos 1 mensaje** (Haiku 0), igual que las otras dos cuantizaciones del
  LoRA.
- Con 40 mensajes, estas diferencias son de pocos casos. No se fija nada con esto: es la candidata para cuando el
  owner decida test.

**Gramática (`gramatica.py`).** El schema de producción ya acota `unidad` con un `pattern`, y el LoRA forzado igual
escribió "5-D-1234…".

| Schema de `unidad` | Control (pedirle que copie 44 caracteres inválidos) | r1, r2, r37 |
|---|---|---|
| `anyOf` con `pattern` (producción) | copia los 44 | bucle hasta el tope |
| `anyOf` con `pattern` + `maxLength` 12 | copia los 44 | bucle |
| `{"type": "string", "maxLength": 12}` (sin `anyOf`) | corta en 12 | corta en 12 |
| `{"type": ["string", "null"], "maxLength": 12}` | corta en 12 | corta en 12 |
| `anyOf` con `enum` de 5 unidades | elige una del enum | elige una del enum |

- **Ollama 0.40.18 no aplica `pattern` nunca, ni `maxLength` dentro de `anyOf`.** `enum` sí se aplica.
- **Acotar el largo corta el bucle, pero no salva el mensaje.** De punta a punta, con `BENCH_UNIDAD_MAX=12` en v2
  dev, desaparecen los 3 bucles y el p95 baja de 14,3 s a 7,6 s. Los 3 siguen siendo routers inválidos: "5-D-12345678"
  no pasa el `pattern` de pydantic. Intención 34, resultado 28: lo mismo que sin acotar.
- Lo que sí resolvería el formato es un `enum` con las unidades del consorcio, armado en cada pedido. No se probó de
  punta a punta: hay que tocar `src/`.

### 1b'. ¿Importa que la imatrix sea del dominio? (30/11, sexta mirada a dev)

Un paper (arXiv 2611.11079) dice que a 4 bits calibrar con texto del dominio casi no cambia nada en Qwen3-1.7B. Para
verificar lo que afirma 1b se armaron tres imatrix más para el mismo adaptador y el mismo camino
(`papers/cuantizar_calibracion.sh`):

- **Dominio, semillas 1 y 2:** otras dos muestras de 64 sintéticos de entrenamiento (`calibracion.py <salida>
  <semilla>`). Comparten 4 y 7 ejemplos con la de la semilla 0.
- **Genérica:** artículos de Wikipedia en español sin relación con consorcios (fotosíntesis, el sistema solar,
  ajedrez, etc.; `papers/generico.py`), con el mismo largo en caracteres. Son 170 bloques de 512 tokens contra
  191–194 del dominio. Se usó Wikipedia porque Project Gutenberg estaba en mantenimiento.

**Origen de la calibración:** las tres muestras del dominio salen de `entrenamiento-produccion.jsonl`, que se filtró
contra los dos sets de evaluación (coseno e5 ≥ 0,9), y ninguno de sus 64 mensajes coincide con uno de dev ni de test.

LoRA solo, forzado, en GPU, sobre dev v2. Todas las filas están puntuadas con las etiquetas de b6601e8.

| Q4_K_M del mismo adaptador | JSON válidos | Bucles en `unidad` | Intención | Resultado |
|---|---|---|---|---|
| Sin imatrix | 37/40 | 3 (r1, r2, r37) | 34 | 28 |
| Imatrix genérica (Wikipedia) | 39/40 | **1 (r1)** | 36 | 31 |
| Imatrix del dominio, semilla 0 | 40/40 | 0 | 37 | 32 |
| Imatrix del dominio, semilla 1 | 40/40 | 0 | 38 | 32 |
| Imatrix del dominio, semilla 2 | 40/40 | 0 | 37 | 32 |
| Q8_0, sin calibrar (referencia) | 38/40 | 2 (r1, r2) | 36 | 30 |

- **Calibrar es lo que más importa:** con texto genérico los bucles bajan de 3 a 1, e intención y resultado suben
  casi lo mismo que con el dominio.
- **El dominio agrega algo, pero la evidencia es débil:** las tres muestras del dominio llegan a 0 bucles, y la
  genérica deja uno (r1, el mismo que falla sin imatrix y con Q8_0). Son 1 a 2 mensajes de 40, dentro del ruido de
  este set. No contradice al paper: el efecto del dominio existe pero es chico.
- Lo que se afirma desde ahora: "calibrar la imatrix elimina casi todos los bucles; con texto del dominio, en tres
  muestras distintas, no quedó ninguno". Ya no se afirma que el dominio sea necesario.

### 1d. Clopper-Pearson del error de e5 entre los que decide (τ 0,55)

Ref: arXiv 2610.09541.

| Medición | Decididos por e5 | Errores | Error observado | IC 95 % (Clopper-Pearson, bilateral) |
|---|---|---|---|---|
| Simulación sobre las corridas (`clasificador.py hibrido`) | 14 de 40 | 1 (r20) | 7,1 % | 0,2 % – 33,9 % |
| Corrida real e5 → Haiku | 15 de 40 | 0 | 0 % | 0 % – 21,8 % |

Con 14 o 15 casos, el intervalo es compatible desde "e5 casi no se equivoca" hasta "se equivoca en uno de cada tres".

Cuántos hacen falta: e5 decide alrededor del 35 % de dev.

| Cota superior que se quiere demostrar | Si e5 no erra ninguno | Si el error real es 7,1 % |
|---|---|---|
| ≤ 10 % | 36 decididos ≈ 103 mensajes de dev | 434 decididos ≈ 1.240 de dev |
| ≤ 5 % | 72 ≈ 206 de dev | imposible: el error real ya pasa la cota |
| ≤ 2 % | 183 ≈ 523 de dev | imposible |

Para afirmar algo sobre el error de e5 hacen falta al menos unos 100 mensajes de dev nuevos, y unos 200 para la cota
del 5 %.

## Paso 2: datos v3 (DDAIR) y capa de clasificación

### 2a. Datos v3 con DDAIR (posteriores a la v2)

**La v3 es una versión nueva de los datos de entrenamiento, posterior a la v2: la v2 no se modifica.** Ref: arXiv
2601.11234.

- **Cómo se arma:** se embebe con e5 cada mensaje del entrenamiento v2 filtrado (1.263) y se calcula el centroide de
  cada intención **solo con esos mismos ejemplos**. Se saca todo ejemplo más cerca del centroide de otra intención
  que del propio.
- **Lo que no se usa:** ni dev ni test. No se regeneró nada con Sonnet: filtrar no cuesta y evita copiar otra vez sus
  errores de etiqueta.

| | Ejemplos |
|---|---|
| v2 filtrado (entrada) | 1.263 |
| Salen | 217 (17 %) |
| v3 | 1.046, entre 132 y 225 por intención |

| Par que sale (intención etiquetada → centroide más cercano) | Ejemplos |
|---|---|
| fuera de alcance → derivar | 41 |
| fuera de alcance → expensas | 23 |
| reglamento → documentos | 19 |
| reglamento → expensas | 15 |
| **reglamento ↔ fuera de alcance** | 17 (9 + 8) |
| El resto (21 pares) | 102 |

Fuera de alcance es la que más pierde: de 266 a 180. Los márgenes son chicos (mediana +0,011 de coseno), así que el
filtro corta en el borde de nubes muy pegadas.

### 2b. Generar el JSON contra la capa de clasificación

Ref: arXiv 2607.03801. Todos son QLoRA nf4 con r 16, alfa 32, lr 2e-4, 2 épocas y lote 16, sobre los datos v2. El
generativo de 1.7B es el que ya existía (no se reentrenó). Los demás son nuevos.

Cada uno se evalúa en el formato con que se entrenó, en Hugging Face, con la misma entrada de producción
(`prompts_eval.py`; el historial es el de la corrida de Haiku, igual para todos):

- **generativo:** greedy, hasta 512 tokens, validado contra `SalidaRouter`;
- **clasificador:** argmax de las 6 intenciones; la entrada es el `user` de producción, sin el system del router.

Diferencia con el generativo: la capa de clasificación con paciencia 1 cortaba en el paso 22 de 118, con 26 % de
exactitud en la validación interna (cabeza nueva, pérdida ruidosa). Corre las 2 épocas y se queda con el mejor
checkpoint por validación interna. Se decidió sin mirar dev.

| Modelo | Salida | Datos | Entrenamiento | v2 dev: JSON válido | v2 dev: intención | Real dev: intención |
|---|---|---|---|---|---|---|
| e5 v2 + regresión logística | intención | v2 | — | — | **37** | 18 |
| Qwen3 1.7B generativo (el de hoy) | `SalidaRouter` | v2 | 43 min, 3,3 GB | 40 | 35 | 17 |
| Qwen3 1.7B + capa de clasificación | intención | v2 | 10 min, 2,4 GB | — | 35 | 18 |
| Qwen3 0.6B + capa de clasificación | intención | v2 | 6 min, 1,1 GB | — | 35 | 18 |
| **Qwen3 0.6B generativo** | `SalidaRouter` | v2 | 25 min, 1,7 GB | **40** | **37** | **18** |
| Qwen3 0.6B generativo | `SalidaRouter` | **v3** | 20 min, 1,7 GB | 40 | 34 | 18 |

Errores en v2 dev:

| Modelo | Mensajes que falla |
|---|---|
| e5 | r20, r28, r36 |
| 1.7B generativo | r3, r4, r22 (reglamento → fuera de alcance), r24, r36 |
| 1.7B clasificación | r23, r28, r35, r36, r38 |
| 0.6B clasificación | r4, r25, r28, r35, r36 |
| 0.6B generativo v2 | r22, r35, r36 |
| 0.6B generativo v3 | r3, r22 (reglamento → fuera de alcance), r24, r28, r35, r36 |

- **La capa de clasificación no le gana a e5:** 35 contra 37 en v2, y empate en 18 en el real. Además da solo la
  intención, igual que e5, con 5 a 14 veces más parámetros (e5-small tiene unos 118 millones). No reemplaza a e5 ni al LoRA.
- **El generativo de 0.6B empata a e5 en intención y además da el `SalidaRouter` entero:** 40/40 JSON válidos en v2,
  18/18 en el real. En este harness (Hugging Face, nf4) le gana al 1.7B (37 contra 35).
- **El 1.7B generativo, sin GGUF, no tiene bucles:** 40/40 válidos. Confirma lo del paso 1b: el bucle es de la
  cuantización.
- **Ninguno de estos números es de punta a punta.** Son solo la intención y el JSON del router. El 0.6B no pasó por
  `atender`: falta exportarlo a GGUF (con imatrix) y correrlo con `correr.py` para tener el resultado y las
  derivaciones.
- **La v3 de DDAIR empeora:** el mismo 0.6B generativo baja de 37 a 34 en v2, y en el real queda igual (18).
  Los errores aparecen justo en el par que el filtro buscaba limpiar: r3 y r22, reglamento → fuera de alcance. La
  lectura más probable es que sacar los ejemplos del borde deja ese borde con menos datos, en vez de limpiarlo. Con
  40 mensajes, 3 de diferencia no alcanzan para afirmarlo. La v2 sigue siendo la de referencia.

## Paso 3: rescates y daños local → Haiku

Ref: arXiv 2609.07786.

- **Etiquetas por mensaje:**
  - **rescate:** el local erra y Haiku acierta;
  - **daño:** el local acierta y Haiku erra, o Haiku deriva de menos donde el local no.
- **Acierto:** resultado de punta a punta correcto y sin derivar de menos.
- **Fuentes:** las corridas de dev ya hechas: Haiku solo, y el LoRA forzado con logprobs (`BENCH_LOGPROBS=1`,
  `benchmark/gpu/senales/` y `lora-router/gpu/senales/`).

| Local | Set | Rescates | Daños | Ambos bien | Ambos mal | Total de desacuerdos |
|---|---|---|---|---|---|---|
| LoRA Q4_K_M sin imatrix | v2 | 7 | 1 | 27 | 5 | 8 |
| LoRA Q4_K_M sin imatrix | real | 5 | 1 | 12 | 0 | 6 |
| LoRA Q4_K_M con imatrix | v2 | 3 | 1 | 31 | 5 | 4 |
| LoRA Q4_K_M con imatrix | real | 4 | 1 | 13 | 0 | 5 |

**Son menos de 15 desacuerdos en todos los casos, así que no se entrenó el selector.**

- **Tamaño de dev que haría falta:** para juntar 15 desacuerdos, unos 75 mensajes con el LoRA de hoy (20 % de
  desacuerdo en v2) y unos 150 con el de imatrix (10 %). Para un selector con validación cruzada que no sea ruido,
  una regla práctica es al menos 30 rescates: entre 170 y 400 mensajes de dev.
- **Lo que muestran las señales:** la confianza del token de intención (logprob, con el top 5) separa solo una
  parte de los rescates.
  - Separa los de intención dudosa: r2 (0,55) y r25 (0,78) en v2; 2 (0,57) y 10 (0,77) en el real.
  - No separa los bucles en `unidad` (r1, r37) ni las fallas posteriores al router con la intención correcta (r12,
    r24, r32), que tienen confianza de 0,92 o más. Esos casos son la mayoría de los rescates del LoRA sin imatrix.
    Ninguna señal del token de intención los ve.

**Regla ilustrativa, no ajustada ni fijada:** a Haiku si el JSON no valida o si la confianza es menor que τ. Es
simulada sobre las mismas corridas (Haiku con su propio historial). El costo de Haiku sale de su corrida: US$ 0,000364
por mensaje en v2.

| Configuración, v2 dev | Aciertos (resultado sin derivar de menos) | Mensajes a Haiku | US$ por mensaje |
|---|---|---|---|
| Haiku solo | 34 | 40 | 0,000364 |
| e5 (τ 0,55) → Haiku, corrida real | 33 | 25 | 0,000240 |
| LoRA sin imatrix solo | 28 | 0 | 0 |
| LoRA sin imatrix + regla, τ 0 (solo JSON inválido) | 31 | 3 | 0,000027 |
| LoRA sin imatrix + regla, τ 0,95 | 32 | 14 | 0,000128 |
| LoRA con imatrix solo | 32 | 0 | 0 |
| LoRA con imatrix + regla, τ 0,95 | 31 | 10 | 0,000091 |
| e5 (τ 0,55) → LoRA con imatrix, simulado | 33 (intención 39) | 0 | 0 |

- Con el LoRA sin imatrix, reenviar a Haiku los JSON inválidos recupera 3 de 7 rescates por el 7 % del costo.
- Con imatrix ya no hay inválidos. La regla por confianza no rescata nada en v2 y paga un daño (r15).
- **e5 → LoRA con imatrix** iguala a e5 → Haiku en dev (33 de resultado, 39 de intención contra 38) sin llamar a
  Haiku. Es una simulación: combina la corrida e5 → Haiku (los 15 que decide e5) con la del LoRA. Falta la corrida
  real con `BENCH_TAU=0.55` y la configuración `qwen3-1.7b-lora-imat` (en `correr.py`, el híbrido usa el router de la
  configuración que corre).

No se usó juez: todo se puntúa contra las etiquetas del CSV.

## Paso 4: modelos de decisión (30/11, quinta mirada a dev)

**Aviso de método:** dev v2 ya se usó cinco veces para elegir. Los números de dev están sesgados a favor; test es la
única medida limpia.

### 4a. pplx-decider-flash v1.3: no se corrió

Se verificó que el acceso es público (los archivos se bajan sin token, aunque la tarjeta diga "private"), pero no se
midió, por tres motivos:

1. **Un solo caso:** en dev v2, con τ 0,50, e5 duda sin historial en un solo mensaje (r39, que e5 ya acierta).
   Ajustar la temperatura y medir la segunda opinión con un caso no mide nada.
2. **No ahorra campos:** si decide expensas, reclamo o derivar, igual hay que llamar al respaldo por los campos de
   `SalidaRouter`. Solo puede decidir reglamento, documentos y fuera de alcance, lo mismo que e5.
3. **No es desplegable:** pesa 9,08 GB en BF16. No entra en la RTX 4060 Ti de 8 GB ni en la VM objetivo (8 GB, sin
   GPU).

### 4b. Laya multilingüe ajustada como reemplazo de e5

`experimentos/lora-router/papers/laya_router.py`. `laya.train.finetune` con la configuración por defecto (4 épocas,
RLCD) sobre los mismos 1.263 sintéticos filtrados que e5 v2; la pregunta lleva las 6 intenciones con la definición del
skill, y fuera de alcance en lenguaje llano. Entrena en 259 s (GPU); en su porción de calibración interna (126,
sintéticos) acierta 0,889 (e5: validación cruzada 0,909). Predicción en CPU con 4 hilos.

| Clasificador, dev v2 | Intención sola | Híbrido → LoRA imatrix (simulado), τ por la regla | Decide solo | Error entre lo que decide (CP 95 %) | p50 / p95 en CPU | RAM |
|---|---|---|---|---|---|---|
| e5 v2 | **37** | 37 (τ 0,50) | **15** | 2/15 (1,7–40,5 %) | milisegundos (ONNX) | parte de los 1,3 GB de la app |
| Laya v2 | 35 | 38 (τ 0,50) | 12 | 1/12 (0,2–38,5 %) | 0,18 / 0,22 s | 2,6 GB |

Laya no le gana a e5: acierta menos sola, decide menos mensajes (ahorra menos respaldo), pesa más y es 100 veces más
lenta. Con 12 a 15 decididos, los intervalos de los dos se pisan casi por completo. **No pasa a test.**

### 4c. Latencia en CPU del finalista 100 % local

Ollama sin `docker-compose.gpu.yml`, limitado a 4 CPU y 8 GB (como la VM), en esta PC. e5 τ 0,50 → LoRA imatrix, con
`extraer` por cross-encoder, dev v2. Archivo: `lora-router/qwen3-1.7b-lora-imat-forzada-reranker-hibrido-router-dev.json`.

| | Valor |
|---|---|
| Calidad | 39/33, igual que en GPU; 0 inválidos, 0 derivaciones de menos |
| RAM | Ollama 3,3 GB pico de 8; la app (e5, cross-encoder ONNX y agente) 1,3 GB |
| Turno | p50 2,8 s, **p95 6,6 s**, máximo 18,3 s |
| Router (25 llamadas) | p50 2,9 s, p95 4,0 s |

- El máximo es el arranque en frío (r1, carga del modelo: 16,4 s). r3 incluye la carga del cross-encoder (3,8 s).
  Sin esos dos, el p95 queda entre 5,1 y 6,6 s: r32 tarda 5,1 s (5,0 de redactar con el LoRA) y r20 6,6 s, con
  2,5 s de router y 4 s fuera del modelo, sin explicar.
- **El criterio 5 (p95 ≤ 5 s) no se cumple, por poco.** El cuello es el prefill del system del router (unos 1.100
  tokens por llamada) y redactar en CPU. Es esta PC limitada a 4 CPU, no la VM real.

### 4d. Finalistas para test, fijados antes de abrirlo

Una corrida por finalista con `--test-final`; nada se ajusta después.

1. **100 % local:** e5 v2 (τ 0,50) → Qwen3 1.7B + LoRA Q4_K_M con imatrix (`qwen3-1.7b-lora-imat`), `extraer` por
   cross-encoder (ONNX, umbral −2,2), Ollama en CPU (4 CPU, 8 GB).
2. **e5 → Haiku:** e5 v2 (τ 0,55) → Haiku 5.5.
3. **Haiku solo**, la referencia.
4. e5 v2 solo, solo la intención (lo usan 1 y 2).

Laya y pplx-decider no van a test.

### 4e. Test (30/11), una corrida por finalista

Corrido después de fijar los finalistas (§4d, commit c07117a), con `--test-final`. Nada se ajustó después. e5 v2
solo, en test: 35/40 de intención. McNemar exacto contra Haiku sobre los mismos 40 mensajes ("pierde/gana").

| Configuración | Dev v2: intención / resultado | **Test: intención** | **Test: resultado** | Deriva de más / de menos (test) | Inválidos | Decide e5 | US$ (40 msj.) | Turno p50 / p95 (test) |
|---|---|---|---|---|---|---|---|---|
| Haiku 5.5 | 38 / 34 | **39** | **36** | 3 / 0 | 0 | — | 0,0142 | 1,2 / 3,8 s (API) |
| e5 (τ 0,55) → Haiku | 38 / 33 | 38 (1/0, p = 1,0) | 35 (2/1, p = 1,0) | 3 / **1** | 0 | 14 | 0,0105 (−26 %) | 1,1 / 2,7 s (API) |
| e5 (τ 0,50) → LoRA imatrix + cross-encoder | 39 / 33 | 35 (4/0, p = 0,12) | 31 (5/0, p = 0,06) | 4 / **2** | 0 | 15 | 0 | 2,7 / 4,5 s (CPU, 4 hilos) |

**Con la regla de decisión, en test:**

| Criterio | e5 → Haiku | 100 % local |
|---|---|---|
| 1. Intención ≥ Haiku − 5 puntos, McNemar sin diferencia en contra | sí (−2,5) | **no** (−10) |
| 2. Resultado ≥ Haiku − 5 puntos | sí (−2,5) | **no** (−12,5) |
| 3. Derivaciones de menos ≤ Haiku (0) | **no** (1: r49) | **no** (2: r43, r77) |
| 4. Formato con fallas ≤ 2 % | sí | sí |
| 5. p95 ≤ 5 s | sí (API) | sí en esta PC (4,5 s; máximo 16,8 s, arranque en frío) |

**Conclusión: ninguna configuración reemplaza a Haiku en el router.**

- **e5 → Haiku** queda a un mensaje en intención y resultado, pero falla el criterio 3. En r49 ("pasame con una
  persona real porfa") e5 decidió fuera de alcance con seguridad y nadie derivó. Es el riesgo que la regla quiere
  evitar: una persona que pide hablar con alguien y no lo consigue.
- **El 100 % local** cae de dev a test (de 39/33 a 35/31), como el e5 viejo en el benchmark. Pierde con historial y
  en derivar: r43 ("Cambiando de tema: ¿puedo tener un conejo?") → fuera de alcance; r77 (comprobante de pago) →
  expensas, que responde un importe en vez de derivar; r74 → derivar en vez de reclamo; r65 y r73 derivan.
- Las fallas que comparten las tres son de búsqueda (r44, r54 derivan) y r56, que todos mandan a reclamo.
- Dev se miró cinco veces y en las dos configuraciones con modelo local se ve la caída esperada.

## Qué queda sin hacer

- ~~Test~~: corrido el 30/11 (§4e). El router sigue con Haiku.
- Exportar el 0.6B generativo (v2) a GGUF con imatrix y correrlo de punta a punta con `correr.py`.
- ~~La corrida real (no simulada) del híbrido e5 → LoRA con imatrix en dev.~~ Hecha: 39/32 con τ 0,55 y con 0,50, contra 39/33 simulado (ver `2026-11-29-lora-router.md`).
- `enum` de unidades por consorcio en el schema del router (toca `src/`).
- Latencia en la VM (corrida D del benchmark), también para el GGUF con imatrix.
- Un dev más grande (≥ 100 mensajes) para el IC de e5 y para entrenar un selector de rescates.
