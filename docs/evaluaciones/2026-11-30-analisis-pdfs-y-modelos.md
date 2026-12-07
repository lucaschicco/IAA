# Análisis: procesamiento de PDFs y modelos evaluados (30/11/2026)

Junta lo que hay en las ramas `exp/benchmark-modelos`, `jrk-data/poc-modelos`, `jrk-data/latencia-vm`,
`jrk-data/informe-tecnico`, `jrk-data/papers-experimentos` y `jrk-data/llamada-voz`. No agrega mediciones: cada
cifra sale del archivo citado. Hay datos que viven en una sola rama; en ese caso se nombra la rama.

## 1. Cómo se procesan los PDFs

Grafo de ingesta: `src/consorcio/ingesta/grafo.py`. Un candado por PDF y consorcio (`pg_try_advisory_lock`).

| Paso | Qué hace | ¿Usa modelo? | Código |
|---|---|---|---|
| hash | SHA-256 del archivo. Corta si es un duplicado, si está en proceso o si el período está repetido | No | `grafo.py` (`sha256_archivo`) |
| `clasificar` | Por página: ≥ 200 caracteres de capa de texto → `texto`; si no, Tesseract y su confianza (umbral 75) → `tesseract` o `vision` | No | `clasificador.py`, `config.py` (`ocr_umbral_*`) |
| `extraer_texto` | Lee la capa de texto con pdfplumber | No | `extractores.texto_capa` |
| `extraer_tesseract` | OCR local (`spa`). Si la confianza baja del umbral, escala esa página a visión | No (salvo la escalada) | `extractores.tesseract_pagina` |
| `extraer_vision` | Rasteriza a 200 dpi y pide la transcripción. 3 reintentos; si falla o entra en bucle (`texto_degenerado`), usa Tesseract | Sí (`modelo_vision`, tope 4.000 tokens) | `extractores.vision_pagina` |
| `estructurar` | `extraer_metadatos` (una llamada sobre los primeros 12.000 caracteres) y `estructurar_lotes` (una llamada por lote); `fusionar` deduplica | Sí | `estructurar.py` |
| `estructurar` (expensas) | El modelo saca el encabezado, los rubros y los gastos (una llamada). La tabla de prorrateo (141 unidades) la parsea una regex | Sí, salvo el prorrateo | `liquidacion.py` |
| `guardar_disco` → `preparar_guardado` → `persistir` | `texto.md` y `extraccion.json`, el crudo en S3 y las secciones en Postgres (`tsvector`) | No | `grafo.py` |

**Problemas conocidos:**

| Problema | Estado | Fuente |
|---|---|---|
| Bucle del modelo de visión (261.563 tokens de "l l l" en 2 páginas) | Mitigado: `max_tokens` y `texto_degenerado()` → Tesseract. Ollama ignora el tope de salida | `2026-10-26-consultas-y-expensas.md` §1.1; `2026-11-29-benchmark-modelos.md` (hallazgos) |
| Un lote o una página que fallaba tiraba el documento entero | Arreglado: el error se anota por lote y por página | `2026-10-26-consultas-y-expensas.md` §1.1 |
| Enumerados inventados, JSON con saltos de línea crudos, listas mandadas como texto | Arreglado: se mapea a `otro`, `strict=False` y `_reparar_listas_como_texto` | ídem; `2026-11-24-manzanares.md` §5 |
| El formato de la liquidación cambió 3 veces en 8 meses | Arreglado: la regex acepta de 2 a 5 pares; 1.128 de 1.128 filas | `2026-10-26-consultas-y-expensas.md` §2 |
| Actas manuscritas: apellidos mal leídos, fechas mal transcriptas | Abierto. Derivan 8 de las 12 consultas de la ronda 5 | `2026-10-24-ocr-y-extraccion.md` §2; `2026-11-24-manzanares.md` §4 |
| Gemma 4 cambió dígitos de un CUIL | Abierto: falta una métrica de números e identificadores | `2026-10-24-ocr-y-extraccion.md` §1 |
| El acta del 30/04/2026 duplica artículos del reglamento de cocheras | Abierto | `2026-10-26-consultas-y-expensas.md` §1 |
| Los gastos que extrae el modelo de cada liquidación no se validaron contra `datos/facturas/` | Abierto | `2026-10-26-consultas-y-expensas.md` §2 |
| Búsqueda `tsvector`: la sección correcta llega al top 3 en 37 de 62 preguntas | Abierto: es el techo de cualquier modelo | `2026-11-29-benchmark-modelos.md` (hallazgos) |

## 2. Modelos evaluados en la ingesta (OCR y estructuración)

Solo se compararon modelos por API. **Ningún modelo local se probó en la ingesta.**

| Prueba | Modelos | Resultado | Fuente |
|---|---|---|---|
| Transcripción del contrato Cabrera, págs. 1–3 (error de palabras) | Tesseract 5,8 %; Haiku 5.5 1,0 %; Sonnet 5.5 1,0 %; Gemini 2.5 Flash 3,5–4,6 %; Gemma 4 31B 5,3 % | Haiku iguala a Sonnet a 1/20 del costo; Tesseract es gratis y queda a 5 puntos | `2026-10-24-ocr-y-extraccion.md` §1 |
| Acta manuscrita del 25/07/2024 | Haiku, Sonnet y Gemini | Coinciden en tipo, fecha y los 6 puntos del orden del día; difieren en apellidos y unidades | ídem §2 |
| Corpus completo sin clave paga | `gpt-oss:120b` y `gemma4:31b` (Ollama cloud) | Funcionó, con los bucles y lotes descartados de la tabla anterior | `2026-10-26-consultas-y-expensas.md` §0–1 |

Decisión de entonces: Haiku 5.5 para OCR y estructuración, y Tesseract para escaneos buenos (`2026-10-24`, §5).

## 3. Modelos evaluados en la consulta y el router

Regla fijada antes de ver resultados (`2026-11-28-plan-benchmark-modelos.md`): un local reemplaza a Haiku **en test**
si pierde ≤ 5 puntos sin McNemar en contra, no deriva menos que Haiku, tiene ≤ 2 % de fallas de formato y cumple el
p95 (20 s en la consulta, 5 s en el router).

**Candidatos:** Haiku 5.5 (referencia), Qwen3 1.7B y 0.6B, LFM2 700M y 350M y Gemma 3 270M. Se probaron con el JSON
pedido por prompt y forzado. Hubo también una vía sin chat: e5-small con una regresión logística para el router y el
cross-encoder mmarco-mMiniLMv2-L12 (ONNX int8) para `extraer`.

### Consulta (`extraer` + `redactar`; 39 preguntas por partición, 8 deben derivar)

| Configuración | Dev | Test | Deriva de menos (dev · test) | JSON válido | Fuente |
|---|---|---|---|---|---|
| Haiku 5.5 | 23 | 16 | 2 · 3 | 100 % | `2026-11-29-benchmark-modelos.md` |
| Haiku 5.5 + cross-encoder | 16 | 17 | 0 · 1 | 100 % | ídem |
| **Qwen3 1.7B forzado + cross-encoder** | 19 | **15** (McNemar p = 1,0) | 0 · 2 | 100 % | ídem |
| LFM2 700M forzado + cross-encoder | 17 (CPU) / 15 (GPU) | 14 | 0 · 2 | 100 % | ídem |
| LFM2 350M forzado + cross-encoder | 16 (CPU) / 18 (GPU) | 17 | 0 · 1 | 94–96 % | ídem |
| Modelos de chat extrayendo ellos mismos | 8 a 13 | — | — | 0–100 % | ídem |

- Sin el cross-encoder, los modelos chicos quedan en 8 a 13 de 39 y tardan de 4 a 60 s. Derivar todo da 8.
- Forzar el JSON lleva la validez del 0–61 % al 94–100 %.
- Juez Sonnet 5.5 de la redacción (solo dev, **sin validar contra puntaje humano**): fidelidad a las citas 3,38 para
  Qwen contra 2,71 de Haiku; coincidencia con la referencia 2,94 contra 3,62. Está solo en la rama
  `jrk-data/informe-tecnico` (`2026-11-30-informe-tecnico-modelos.md` §4).

### Router (`SalidaRouter`)

| Configuración | Set real, dev · test (18) | Set v2, dev (40), intención / resultado | Set v2, test (40) | Deriva de menos (test v2) | Fuente |
|---|---|---|---|---|---|
| Haiku 5.5 | 17 · 17 | 38 / 34 | 39 / 36 | 0 | `2026-11-29-benchmark-modelos.md`; `2026-11-29-papers-router.md` §4e |
| e5 solo (solo intención) | 17 · 14 | 37 | 35 | — | ídem |
| e5 (τ 0,55) → Haiku | — | 38 / 33 | 38 / 35 | **1** (r49) | `2026-11-29-papers-router.md` §4e |
| e5 (τ 0,50) → Qwen3 1.7B + LoRA, imatrix + cross-encoder | — | 39 / 33 | 35 / 31 | **2** | ídem |
| Qwen3 1.7B forzado, sin ajustar | 12 · 13 | 29 / 25 | — | — | `2026-11-29-lora-router.md` |

Experimentos del router que se descartaron, todos sobre dev (`2026-11-29-papers-router.md` y `docs/desarrollo/bitacora.md`):

- DSPy con Haiku: sin diferencia fuera del ruido.
- LoRA sin calibrar: 3 bucles en `unidad`. Con imatrix, 0; con la imatrix genérica, 1.
- Capa de clasificación: 35 contra 37 de e5.
- Datos v3 con DDAIR: de 37 a 34.
- Laya ajustada: 35 contra 37 de e5.
- pplx-decider: no se corrió, por tamaño (9 GB).

### Latencia (VM simulada, POC `50f06f3`, solo dev)

En la rama `jrk-data/latencia-vm` (`2026-11-30-latencia-vm.md`).

| Perfil | Consulta p95 | Router p95 | RAM pico |
|---|---|---|---|
| 4 CPU, 8 GB | 8,2 s | 1,5 s | ~3,5 GB |
| 2 CPU, 8 GB | 10,5 s | 1,4 s | ~3,5 GB |

Los dos cumplen la regla. Los números son optimistas: el cpuset no garantiza E-cores. El router 100 % local, en CPU
con 4 hilos, da un p95 de 6,6 s en dev y 4,5 s en test (`2026-11-29-papers-router.md`).

## 4. Qué se eligió para la POC y por qué

Commit `50f06f3` (`.env.example`, `config.py`, `consulta/reranker.py`):

| Nodo | Modelo | Por qué |
|---|---|---|
| `extraer` | Cross-encoder mmarco-mMiniLMv2-L12, ONNX int8, umbral −2,2 (`CONSULTA_EXTRAER=reranker`) | Las citas son literales por construcción y habilita a los modelos chicos |
| `redactar` | Qwen3 1.7B Q4_K_M en Ollama, con salida forzada | Cumple la regla en test (15 contra 16, p = 1,0; deriva de menos 2 contra 3) y la latencia en la VM simulada |
| router | Haiku 5.5 | Ningún local cumple en test: e5 → Haiku falla el criterio 3 y el 100 % local pierde 10 puntos |
| ingesta | Sin cambios: el modelo configurado (Haiku 5.5 por defecto) más Tesseract | No se evaluaron locales |

El argumento no es el costo (Haiku cuesta US$ 0,84 cada 1.000 consultas; la VM conviene pasadas unas 87.000 por
mes, con un supuesto de US$ 0,10 la hora). Son la privacidad, poder funcionar sin conexión y no depender de un
proveedor (`2026-11-29-benchmark-modelos.md`, resumen).

**Nota:** el informe técnico de la rama `jrk-data/informe-tecnico` todavía propone el router e5 → LoRA y dice que
test está pendiente. El test del 30/11 (`papers-router.md` §4e) lo descartó: hay que actualizar el informe.

## 5. Huecos y riesgos

| Hueco o riesgo | Efecto |
|---|---|
| Dev del router se miró 5 o 6 veces | Los dos finalistas locales cayeron de dev a test (e5: 17 → 14; local: 39/33 → 35/31) |
| Sets chicos (18, 39 y 40 casos) | Solo se detectan diferencias grandes; "sin diferencia" no quiere decir "iguales" |
| La ingesta no tiene benchmark local ni métrica de números o identificadores | El texto que alimenta todo depende de un proveedor externo, y un dígito cambiado no se detecta |
| El juez Sonnet no está validado; además generó los datos del LoRA (*preference leakage*) | La calidad de la redacción es provisoria |
| La latencia viene de una VM simulada en una sola corrida, sin concurrencia | El p95 real puede ser 1,5–2 veces mayor: en 2 CPU, de 16 a 21 s, en el borde de la regla |
| El tope de salida no llega a Ollama (`max_completion_tokens`) | Un bucle de Qwen en `redactar` no se corta por tokens |
| Búsqueda `tsvector` (37/62 en el top 3; los meses no matchean "Expensas 2026-06") | Es el techo de cualquier modelo de consulta |
| El costo de la VM es un supuesto | Falta el precio real |

## 6. Próximos experimentos recomendados

1. **Búsqueda antes que modelos:** embeddings o sinónimos (e5 ya está en el repo) y normalizar meses a `AAAA-MM`.
   Medir el top 3 sobre las 62 preguntas: es lo que más techo libera.
2. **Ingesta con métrica de identificadores** (DNI, CUIT, fechas, importes) sobre el contrato Cabrera y una
   liquidación. Después, probar un modelo de visión local contra Haiku y Tesseract con esa métrica.
3. **Validar los gastos de agosto de 2026** contra `datos/facturas/` (ground truth ya disponible).
4. **Latencia en la VM real**, con concurrencia de 2 a 4 usuarios, y el costo por hora real.
5. **Validar el juez** con la planilla de 25 respuestas puntuadas a mano. Probar un juez de otra familia.
6. **Router:** juntar un set de dev nuevo (unos 100 mensajes, según `papers-router.md`) antes de volver a probar
   e5 → Haiku. Agregar una regla dura para "hablar con una persona" (el caso r49).
7. **Haiku + cross-encoder en la consulta** (17 de 39 en test, US$ 0,12 cada 1.000): quedó como hipótesis y vale
   una corrida en dev nuevo.
