# Plan: Qwen3 1.7B con LoRA y router híbrido (29/11/2026)

Sigue al benchmark de modelos (`2026-11-29-benchmark-modelos.md`). Allí, en test, el router quedó con Haiku: el
clasificador e5 bajó a 14 de 18 (Haiku 17) y Qwen3 1.7B forzado sin ajustar llegó a 13. Este plan se fija antes de
generar datos o entrenar.

## Pregunta

¿Puede el router dejar de depender de Haiku, en todo o en parte, sin perder calidad?

1. **LoRA:** ¿un Qwen3 1.7B ajustado con datos que etiqueta Sonnet (destilación) alcanza a Haiku?
2. **Híbrido:** ¿cuántos mensajes puede resolver el clasificador e5 solo, sin perder calidad, y cuánto Haiku se
   ahorra?

## Por qué el clasificador solo no alcanza

`SalidaRouter` no es solo la intención. También trae `pregunta_reescrita` (el mensaje resuelto con el historial),
`que`, `periodo`, `unidad` y `propia` para expensas, y `titulo` y `detalle` para los reclamos. El clasificador e5
solo da la intención. Por eso:

- e5 decide solo cuando está seguro **y** la intención no necesita esos campos;
- en el resto, el mensaje pasa a un modelo de chat (Haiku o el Qwen3 con LoRA), que devuelve el `SalidaRouter`
  entero.

Antes de correr se confirma en `agente/nodos.py` qué intenciones funcionan sin campos. Hoy `reglamento` usa
`pregunta_reescrita` y, si falta, el mensaje tal cual, así que vale solo si no hay historial.

## Qué se compara

| # | Configuración | Qué mide |
|---|---|---|
| 1 | Haiku 5.5 | La referencia: el router de hoy |
| 2 | Qwen3 1.7B forzado, sin ajustar | Cuánto aporta el LoRA |
| 3 | **Qwen3 1.7B + LoRA**, forzado | El modelo ajustado |
| 4 | Clasificador e5, **reentrenado con los datos nuevos** | Justicia: recibe los mismos datos que el LoRA |
| 5 | **Híbrido e5 → Haiku** | Cuánto Haiku se ahorra |
| 6 | **Híbrido e5 → Qwen3 + LoRA** | La versión 100 % local |

Todos corren con el banco de pruebas del benchmark (`correr.py --tarea router`), que pasa cada mensaje por
`atender` entero. Así se mide la intención y también el resultado de punta a punta (si respondió lo que debía).

## Datos

### Entrenamiento (sintético, destilado)

1. **Mensajes:** Sonnet 5.5 genera unos 2.000, repartidos entre las 6 intenciones. Incluyen:
   - estilos directos e indirectos ("¿puedo poner el lavarropas a medianoche?");
   - errores de tipeo y registro informal;
   - unos 30 % con historial de 1 a 3 mensajes, con y sin cambio de tema;
   - pedidos con unidad y período ("¿cuánto pagué en julio en el 5-D?").
2. **Etiquetas:** Sonnet 5.5, con el skill del router de producción y la entrada armada con la misma función
   (`_entrada_router`), devuelve el `SalidaRouter` completo con salida estructurada.
3. **Filtro:** se descarta lo que no valida contra `SalidaRouter`.
4. **Separación interna:** 10 % para la pérdida de validación del entrenamiento. Nunca se usa dev para entrenar.

El LoRA aprende la entrada exacta de producción (historial y mensaje dentro de sus marcas) y la salida JSON.

### Evaluación nueva (dev 40, test 40)

El test del benchmark ya se usó, y 18 casos son pocos para ajustar un umbral.

- Unos 80 mensajes nuevos sobre los consorcios de la demo, con las mismas columnas que `mensajes_agente.csv`
  (intención, resultado esperado, texto que debe contener, estilo, conversación).
- Mezcla: las 6 intenciones; unos 40 % indirectos; unos 30 % con historial, incluidos cambios de tema.
- **Contra la fuga de datos:**
  - los genera otro pedido, con otras instrucciones, separado del de entrenamiento;
  - se sacan del entrenamiento los mensajes casi iguales a alguno de evaluación (coseno de e5 ≥ 0,9, como en el
    benchmark).
- **El grupo revisa las etiquetas antes de la primera corrida.** Desde ahí quedan fijas.
- Test se corre una vez por configuración, después de fijar los finalistas en dev.

## El LoRA

- **Qué es:** en lugar de cambiar los 1.700 millones de parámetros, se entrenan dos matrices chicas por capa que se
  suman a las originales (en torno al 1 % de los parámetros). Con el modelo base cargado en 4 bits (QLoRA) entra en
  los 8 GB de la RTX 4060 Ti.
- **Modelo base:** `Qwen/Qwen3-1.7B` en Hugging Face, con el razonamiento apagado, igual que en el benchmark.
- **Entorno:** un contenedor aparte con PyTorch y CUDA (perfil `lora`), sin tocar la imagen de la app.
- **Hiperparámetros fijados antes de entrenar:** rango 16, alfa 32, dropout 0,05, sobre las proyecciones de atención
  y del MLP; tasa de aprendizaje 2e-4; 2 épocas; la pérdida solo sobre la salida. Si la pérdida de validación
  interna sube, se corta antes. No se ajustan mirando dev.
- **Exportación:** se fusiona el LoRA con el modelo, se convierte a GGUF Q4_K_M con llama.cpp y se carga en Ollama
  como una configuración más de `correr.py` (`qwen3-1.7b-lora`). Así se mide con el mismo banco de pruebas y la
  misma cuantización que el resto.

## El híbrido

- El clasificador devuelve una probabilidad por intención. Si la mayor supera un umbral τ, la intención es una de
  las que no necesitan campos y no hay historial, decide e5. Si no, decide el modelo de respaldo.
- **τ se ajusta en dev** barriendo de 0,5 a 0,95, y se elige el que maximiza el ahorro sin bajar la intención más
  de 1 mensaje contra el respaldo solo. Después queda fijo para test.
- Se simula sobre las corridas ya hechas: las salidas de e5 y del respaldo para cada mensaje se combinan sin volver a
  llamar a nadie. El resultado de punta a punta del híbrido se completa con una corrida real con τ fijo.

## Métricas

- Intención correcta, por estilo (directo, indirecto, con historial).
- Resultado de punta a punta (`acierta_resultado`) y derivaciones de más y de menos.
- Formato: JSON válido.
- Híbrido: porcentaje de mensajes que resuelve e5 solo, y costo de Haiku cada 1.000 mensajes.
- Latencia: en GPU solo como referencia; la de la VM, en CPU, en la corrida D del benchmark.
- IC 95 % por bootstrap y McNemar contra Haiku, como en el benchmark.

## Regla de decisión (fijada antes de ver resultados)

Una configuración reemplaza a Haiku en el router si en test cumple:

1. Intención correcta ≥ Haiku − 5 puntos, y McNemar sin diferencia significativa en contra.
2. Resultado de punta a punta ≥ Haiku − 5 puntos.
3. Derivaciones de menos ≤ las de Haiku.
4. Formato con fallas ≤ 2 %.
5. Latencia p95 ≤ 5 s en la VM (pendiente de la corrida D).

Entre las que cumplen, gana la que menos usa Haiku; con empate, la más chica. Los finalistas se fijan por escrito
con los resultados de dev, antes de abrir test.

## Presupuesto

| | US$ |
|---|---|
| Generar y etiquetar unos 2.000 mensajes con Sonnet (con caché de prompt) | hasta 8 |
| Generar los 80 de evaluación | menos de 1 |
| Haiku en dev y test de las configuraciones 1 y 5 | menos de 1 |
| **Total** | **hasta 10**, dentro de los US$ 30 del proyecto (van unos 5) |

El entrenamiento y las corridas locales usan la GPU de la PC y no cuestan plata.

## Orden de trabajo

1. Generar el set de evaluación nuevo → **lo revisa el grupo** (bloquea test, no bloquea lo demás).
2. Generar y etiquetar los datos de entrenamiento; filtrar los casi duplicados contra la evaluación.
3. Contenedor de entrenamiento; prueba de humo con 50 ejemplos; entrenamiento completo.
4. Exportar a GGUF, cargar en Ollama, prueba de humo con `correr.py --limite 4`.
5. Dev: las 6 configuraciones; ajustar τ; fijar finalistas por escrito.
6. Test, una vez por configuración. Informe en `2026-11-XX-lora-router.md`.

## Riesgos

- **Destilar a Sonnet copia sus errores.** Si Sonnet etiqueta mal un tipo de mensaje, el LoRA aprende ese error.
  Antes de entrenar, el grupo revisa una muestra de 30 etiquetas.
- **Sintéticos contra reales:** los mensajes generados pueden ser más prolijos que los reales. El set de evaluación
  también es generado; lo mitiga la revisión del grupo, pero no lo resuelve. Queda escrito en el informe.
- **Datos personales:** los mensajes sintéticos usan nombres, unidades y montos inventados. Nada de `datos/` entra
  al entrenamiento.
