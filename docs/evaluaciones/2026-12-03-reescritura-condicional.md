# Reescritura condicional de la consulta (3/12/2026)

**Pregunta.** ¿Reescribir la consulta solo cuando el reranker da un top-1 bajo recupera las preguntas que hoy se
derivan por sinónimos ("¿Puedo tener un perro?" deriva y "¿Puedo tener mascotas?" responde) sin inventar
respuestas?

**Referencia.** *Better Together: Complementary Query Rewriting Under a Strong RAG Baseline*
(alphaxiv 2609.05637): reescribir siempre gana poco; reescribir solo con top-1 bajo logra la mitad de la ganancia
con el 39 % de las llamadas. El umbral es el punto medio entre el score de aciertos y el de fallos. Las variantes
que más rescatan son sinónimos y Query2Doc (pseudo-documento).

**Respuesta corta: no entra.** En test recupera 1 derivación de 11 con Haiku y ninguna con Qwen. Agrega una respuesta
inventada a una pregunta que debía derivarse. Además reescribe el 93 % de las consultas.

## Método

- **Set** (`datos/evaluacion/preguntas_sinonimos.csv`, fijado antes de calcular el umbral): 30 preguntas sobre los
  PDFs sintéticos de Las Palmeras (`datos/demo/`).
  - 22 deben responderse con sinónimos: perro/gato→mascotas, salón de fiestas→SUM, azotea→terraza, cuota→expensas,
    reforma→obras, cisterna→tanque, hall→palier, elevador→ascensor.
  - 8 deben derivarse porque no están en los documentos: cochera, mudanza, montacargas, encargado, garage, CBU,
    Airbnb, reciclables.
  - Las particiones alternan: 15 de dev y 15 de test (11 a responder y 4 a derivar).
- **Pipeline:** la app completa (`atender`) como `demo-prop-palmeras`.
  - Router: Haiku 5.5.
  - Búsqueda: tsvector (k=3).
  - Extracción: reranker ONNX con umbral −2,2.
  - Redacción: Qwen3 1.7B Q4_K_M en Ollama local con salida forzada.
  - Después corre `verificar_respuesta`.
  - Base descartable `consorcio_exp_reescritura`, nunca la base real.
- **Top-1:** el logit de la mejor frase del reranker contra la pregunta, antes de reescribir. Vale −inf si la
  búsqueda no trae secciones, y queda vacío si el router no manda la pregunta a la consulta.
- **Umbral:** se calcula en dev con el baseline. Es el punto medio entre la media del top-1 de los aciertos (3,02; n=2)
  y la de los fallos (−3,07; n=7): **−0,025**.
- **Variante:** si el top-1 queda bajo el umbral, se pide una reformulación, se busca de nuevo y se suman las
  secciones nuevas a las originales, sin repetir.
  - El reranker vuelve a puntuar contra la **pregunta original** con el mismo −2,2.
  - Sigue el flujo normal, con la misma verificación.
  - No se toca la compuerta de certeza.
  - Hay dos sub-variantes (secciones `reescribir_sinonimos` y `reescribir_pseudodoc` del skill de consulta), cada
    una con Haiku 5.5 y con Qwen3 1.7B.
- **Juez:** Haiku 5.5 compara la respuesta con la respuesta esperada del CSV (`experimentos/reescritura/correr.py`).
  - Acierto en una pregunta a responder: se respondió y el juez la da por correcta.
  - Acierto en una pregunta a derivar: no se respondió.

## Resultados (test, 15 preguntas)

| Variante | Aciertos /15 | Derivaciones recuperadas | Nuevas incorrectas | Aciertos perdidos | Debían derivar y responden /4 | % consultas que reescriben | Mediana s/turno | s de la reescritura |
|---|---|---|---|---|---|---|---|---|
| baseline | 6 | 0 | 0 | 0 | 1 | 0 % | 1.2 | 0.0 |
| haiku-sinonimos | 6 | 1 | 0 | 0 | 2 | 93 % | 3.2 | 1.1 |
| haiku-pseudodoc | 6 | 1 | 0 | 0 | 2 | 93 % | 3.4 | 1.6 |
| qwen-sinonimos | 5 | 0 | 0 | 0 | 2 | 93 % | 2.1 | 0.3 |
| qwen-pseudodoc | 6 | 0 | 0 | 0 | 1 | 93 % | 2.1 | 0.4 |

![Aciertos y respuestas indebidas por variante](2026-12-03-reescritura-condicional.png)

- **Recuperada:** s12, "¿Con cuánta anticipación aviso que voy a remodelar el baño?", con Haiku en las dos
  sub-variantes. La reescritura trae el art. 6 (obras), que la palabra "remodelar" no encontraba.
- **Inventada:** d08, "¿Qué día pasa el camión de reciclables?". La búsqueda original no trae nada (top-1 −inf).
  Con la reescritura entran secciones de expensas y se responde "el día 10 de cada mes". Pasa en 3 de 4 variantes;
  solo qwen-pseudodoc la deriva.
- **d02 (mudanza)** ya se respondía mal en el baseline: usa el horario de la terraza.
- **Las que siguen derivando aunque la reescritura sea buena:** s04 (perro suelto), s10 (recargo), s16 (asado) y s18
  (fondo de reserva). Por ejemplo, para s04 Haiku reescribe "animales domésticos… circulen sin correa". Aun así, el
  reranker puntúa las frases contra la pregunta original y ninguna supera −2,2. **El cuello de botella no es la
  búsqueda, es la compuerta del reranker**, que el experimento no podía tocar.
- **El router se lleva 3 de las 22 a responder antes de la consulta:** s09 (cuota) va a expensas, y s19 y s20
  (pintura y ascensor, del acta) van a derivar. La reescritura de la consulta no las alcanza.
- **El umbral casi no discrimina.** Con 2 aciertos en dev, el punto medio queda en −0,025, y en test reescriben 14 de
  15 consultas. No se reproduce el "39 % de las llamadas" del paper.
- **Latencia:** con Haiku suma ~2 s de mediana por turno (1,1 a 1,6 s la llamada más la segunda búsqueda y el segundo
  reranker). Con Qwen local suma ~0,9 s.

## Recomendación

**No entra.** El código queda en la rama `exp/reescritura-condicional` detrás de `CONSULTA_REESCRIBIR=false` (por
defecto).

Si se retoma:

- **Modelo:** Haiku con sinónimos, que es la única que recupera algo. Qwen 1.7B casi no cambia la pregunta: repite
  "consorcio" y "cuota de expensas".
- **No reescribir cuando la búsqueda original vuelve vacía:** es el caso de d08, el único que inventó una respuesta.
  Esta regla sale de mirar test, así que habría que medirla en un set nuevo.
- **Medir la compuerta del reranker con la consulta reescrita** (o con el máximo entre original y reescrita). Es lo
  que de verdad recuperaría s04, s10, s16 y s18. Exige reevaluar el −2,2 contra respuestas inventadas, con más
  preguntas a derivar que las 4 de este test.

## Limitaciones

- **n chico:** 15 preguntas de test y 4 a derivar. Una pregunta mueve 7 puntos.
- **No hay puntuación manual:** "correcta" la decide un juez LLM (Haiku) contra la respuesta esperada. Se revisaron
  a ojo las respuestas de la tabla de detalle, pero no hay doble anotación.
- **El router no es determinista:** reescribe la pregunta (`pregunta_reescrita`) y en dos corridas del baseline
  cambiaron varios top-1 y el resultado de s06. Cada variante se corrió una sola vez.
- **Documentos sintéticos y cortos** (4 PDFs, 1 a 2 páginas). En Mercedes 274, con un reglamento de 60 páginas, la
  búsqueda puede fallar más y la reescritura ayudar más.
- **Prompts sin las equivalencias del set:** a propósito, los prompts de reescritura no traen ejemplos de sinónimos
  del dominio. Se sacaron porque coincidían con las preguntas de test.

## Reproducir

```bash
# base descartable, semilla demo e ingesta de datos/demo/*.pdf (Haiku) con consorcio demo-palmeras;
# variables de la POC (router Haiku, CONSULTA_EXTRAER=reranker, redactar Qwen en Ollama local)
python experimentos/reescritura/correr.py experimentos/reescritura/resultados/baseline.json
python experimentos/reescritura/correr.py experimentos/reescritura/resultados/haiku-sinonimos.json \
  --particion test --umbral -0.025 --modo sinonimos --proveedor anthropic --modelo claude-haiku-5-5
# idem pseudodoc, y con --proveedor ollama --modelo hf.co/unsloth/Qwen3-1.7B-GGUF:Q4_K_M
python experimentos/reescritura/analizar.py   # umbral, tabla, resumen.json y el gráfico
```
