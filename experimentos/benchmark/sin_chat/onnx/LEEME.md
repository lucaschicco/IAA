# Encoders en ONNX int8, sin torch

Los dos encoders de la vía sin chat, exportados a ONNX y cuantizados a int8 dinámico **por canal**. Corren solo con
`onnxruntime` y `tokenizers`:

- `intfloat/multilingual-e5-small`, el del router;
- `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, el reranker de citas.

## Uso

- `router_onnx.embeber(mensajes)` reemplaza a `router/comun.py::embeber`: mean pooling y L2, con el prefijo
  `query: `.
- `reranker_onnx.puntuar(pares) -> list[float]` reemplaza a `CrossEncoder.predict`.
  - Devuelve el **logit crudo**, igual que `predict` en sentence-transformers 6.2, que usa activación Identity para
    este modelo. Así `BENCH_UMBRAL` mantiene su escala.
  - Para importarlo desde `reranker.py` hay que sumar esta carpeta a `sys.path`, porque importa `sesion.py`.
- Los hilos salen de `OMP_NUM_THREADS` (4 por defecto). `ONNX_ARCHIVO=model.onnx` carga la versión fp32.

## Reproducir

```bash
# 1. Exportar y cuantizar: venv aparte con torch CPU 2.15.0, optimum-onnx==0.1.0 y onnxruntime==1.32.0
#    (optimum-onnx trae transformers 4.57, que choca con sentence-transformers 6.2)
python exportar.py                      # deja modelos/<nombre>/model.onnx y model_int8.onnx (ignorado en git)
# 2. Medir: venv sin torch con onnxruntime, tokenizers, numpy, scikit-learn, joblib, psutil y huggingface_hub
python medir.py --python-torch <python de un venv con sentence-transformers>   # resultados.json
```

- `medir.py` corre cada combinación de tarea y backend en su propio proceso, con `medir_proceso.py`. En los procesos
  ONNX hay un assert que comprueba que torch no se importó.
- Los pares del reranker los arma `pares.py` dentro del contenedor `app`. Toma las 20 primeras preguntas de dev de
  `preguntas_benchmark.csv` y usa `buscar_secciones`, `armar_contexto` y `reranker.candidatos()` sobre la base de
  trabajo, solo con lecturas.
- Esas frases son texto real de Mercedes 274: pasan por stdout, quedan en memoria y en `resultados.json` hay solo
  números.
- El router usa el mismo `router/router.joblib` sobre los dos embeddings.

## Resultados (28/11/2026, 4 hilos, CPU del host Windows)

| | Router torch | Router ONNX int8 | Reranker torch | Reranker ONNX int8 |
|---|---|---|---|---|
| Fidelidad | — | acierto 17/18 (torch 17/18); coseno mín. 0,9955 | — | Spearman medio 0,976 (mín. 0,919); top 3 idéntico 13/20, coincidencia 0,85 |
| RAM pico del proceso | 1.220 MB | **559 MB** | 1.297 MB | **692 MB** |
| Disco | 470 MB | **129 MB** | 470 MB | **129 MB** |
| Carga en frío | unos 24 s* | 1,1 s | unos 24 s* | 1,4 s |
| Latencia p50 / p95* | 23 / 32 ms por mensaje | 3,3 / 5,6 ms | 1.762 / 4.628 ms por consulta | 1.201 / 4.392 ms |

- **Reranker:** cada consulta tiene entre 19 y 203 frases (mediana 56), con batch de 32.
- **Diferencia media del logit:** 0,19, en una escala de alrededor de −10 a 10.

\* **Latencias medidas con carga de fondo:** `consorcio-ollama` estaba al 400 % de CPU durante la corrida. En una
corrida anterior, con menos carga, el router torch dio 9,7 ms y el reranker torch 821 ms de p50.
- La comparación ONNX contra torch vale dentro de una misma corrida, pero las cifras absolutas hay que repetirlas con
  la máquina quieta.
- La fidelidad y la RAM no dependen de la carga: dieron lo mismo en las dos corridas.

### Por qué int8 por canal

Se probaron cuatro variantes, con fidelidad contra torch:

| Variante | Disco | Router | Reranker: Spearman medio / top 3 idéntico | RAM pico del reranker |
|---|---|---|---|---|
| fp32 (`model.onnx`) | 449 MB | 17/18, coseno 1,0 | 1,000 / 20/20 | 1.407 MB |
| int8 por tensor (lo que hace `quantize_dynamic` por defecto) | 113 MB | 16/18, coseno mín. 0,98 | 0,864 / 5/20 | 696 MB |
| int8 por canal, solo MatMul | 388 MB | 16/18 | 0,978 / 12/20 | 1.247 MB |
| **int8 por canal, todos los operadores (el elegido)** | **113 MB** | **17/18, coseno mín. 0,9955** | **0,976 / 13/20** | **692 MB** |

- **Dónde está la pérdida:** fp32 da fidelidad perfecta, así que la exportación no pierde nada y todo viene de
  la cuantización.
- **Por qué pesa tanto el disco:** casi todo es la tabla de embeddings del vocabulario de 250 mil tokens. Si no se
  cuantiza (variante solo MatMul), el disco y la RAM vuelven a estar cerca de fp32.

### Lo que queda abierto

- **Calidad del reranker:** 13/20 de top 3 idéntico no dice si las citas son peores, solo que son otras. Lo que
  importa es el acierto de la consulta completa con `BENCH_RERANKER_ONNX=1`, contra torch, en el harness.
- **Más fidelidad:** la cuantización estática con calibración, o dejar en fp32 las capas más sensibles, podría
  subirla. No se probó.
