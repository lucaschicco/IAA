# Router sin chat: e5-small y una regresión logística

Clasifica la intención del mensaje entre las 6 de `SalidaRouter` sin generar texto. Los datos de cada camino
(período, unidad) quedan para reglas, como en el baseline por palabras clave de `evaluar-agente`.

## Cómo se reproduce

```bash
python generar.py      # unos 305 sintéticos con claude-haiku-5-5 (clave del .env); costó US$ 0,02
python entrenar.py     # filtro contra el set de evaluación, CV 5-fold, router.joblib
python evaluar.py dev  # resultados-dev.json; test solo al final: python evaluar.py test --test-final
```

- **Dependencias:** las de `experimentos/benchmark/requirements.txt`, con torch CPU. Se probó con Python 3.12 en
  Windows, en un venv fuera del repo.
- **Ignorados en git:** `router.joblib` y `datos_sinteticos_crudos.csv` (están en el `.gitignore` de la carpeta).
- **Código:** `comun.py` tiene lo que comparten `entrenar.py` y `evaluar.py`.

## Datos

- **Prompt:** `prompt_generacion.md`, 6 intenciones × 3 estilos (directo, indirecto, ambiguo) × 17 mensajes.
  - El generador no ve el set de evaluación.
  - Se pidieron errores de tipeo y voseo, y ningún dato personal.
  - Revisé el CSV en busca de nombres, mails, teléfonos y direcciones: no hay.
- **Filtro de fuga:** se quitaron los sintéticos con coseno e5 mayor que 0,9 contra cualquier mensaje de dev o
  test de `mensajes_agente.csv`. Se fueron 46 de 305, y quedaron 259 en `datos_sinteticos.csv`, de 37 a 48 por
  intención. El detalle está en `entrenamiento.json`.
- **El umbral es conservador:** e5 da cosenos altos aun entre frases distintas (mediana 0,87). Arriba de 0,94 son
  casi duplicados reales (*"quiero hablar con alguien de la administración"*). Cerca de 0,90 ya son paráfrasis
  lejanas. Se dejó así porque prefiere perder datos antes que filtrar el set de evaluación.

## Resultados en dev (18 mensajes)

| Métrica | Valor |
|---|---|
| CV 5-fold sobre los sintéticos | 0,931 (con C = 10, elegido entre 0,3 y 100) |
| Acierto de intención | **17/18** (directo 9/9, indirecto 8/9) |
| Latencia por mensaje, con el modelo cargado (4 hilos) | p50 9,8 ms, p95 18,7 ms (90 mediciones) |
| RAM del proceso | 1.217 MB pico; unos 265 MB antes de cargar el modelo, con torch ya importado |
| Disco | encoder 470 MB (caché de HF) y clasificador 0,01 MB |
| Carga en frío | unos 8 s |

`resultados-dev.json` es la corrida con 4 hilos (`OMP_NUM_THREADS=4`, como la VM del plan) y trae la matriz de
confusión.

Error que queda:
- **id 14, "¿Y en julio?"** (expensas → fuera_de_alcance): solo se entiende con el mensaje anterior, y el
  clasificador no ve el historial. Queda como límite conocido, igual que en el router por palabras clave del
  baseline, y no se le agregan reglas de continuación.

### Historial de cambios

- **28/11/2026, primera versión:**
  - **Datos:** 305 sintéticos; 259 después del filtro.
  - **Resultado:** 16/18 (indirecto 7/9). Errores: id 14 e id 18, una queja indirecta por música fuerte que dio
    `fuera_de_alcance`.
  - **Por qué falló el 18:** su sintético más parecido (0,948) lo había sacado el filtro de fuga.
- **28/11/2026, cambio por el error en dev del id 18:**
  - **Qué cambió:** la definición de `reclamo` del generador suma "molestias entre vecinos (ruidos, olores, mascotas
    ajenas)", como categoría genérica y sin copiar el mensaje de evaluación (ver `prompt_generacion.md`).
  - **Datos:** se regeneró todo (306; 260 después del filtro; US$ 0,02).
  - **Resultado:** 17/18; el 18 pasa.
  - **Ojo:** al regenerar todo con temperatura 1, parte del cambio puede venir de la variación de la generación y
    no solo de la definición. Test sigue sin correrse.

La RAM está dominada por torch, no por el modelo. Para bajarla, el paso siguiente es exportar e5-small a ONNX y
correrlo con onnxruntime, sin torch. No se probó.
