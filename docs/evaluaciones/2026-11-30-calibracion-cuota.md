# Calibración de la cuota de palabras ajenas con Claude Haiku 5.5 (30/11/2026)

> **Nota del 30/11, al unir `main`.** El 0,40 se probó en dev, pero no quedó aplicado. En `main`, Lucas cambió el
> control para que cuente solo palabras de contenido, y en lo superpuesto quedó su versión, con el umbral en 0,25.
> Esta medición se hizo con el control anterior: para mover el umbral hay que repetirla con el actual.

Lo pidió Jess después de la corrida de test de consultas. El control de la respuesta (`verificar_respuesta`, en
`consulta/buscador.py`) deriva una respuesta si más del 25 % de sus palabras no aparece en las fuentes ni en la
pregunta (`MAX_PALABRAS_SIN_RESPALDO = 0.25`). El código dice que ese valor se fijó "sin calibrar contra un
modelo real". Esta medición mira dónde caen las respuestas fieles y las infieles de Haiku. No cambia el umbral:
eso lo decide Jess.

## Método

- **Datos.** 4 corridas de consultas en dev (Mercedes 274, skill 0.3.0, Haiku 5.5): la del 29/11 y 3 nuevas del
  30/11 con el mismo código. Test no se usa.
- **Cuota.** Para cada respuesta que redactó el modelo, la haya mostrado o la haya frenado el control, se
  recalculó con las mismas funciones del control, a partir de la traza de MLflow (citas, fuentes y pregunta).
- **Exclusiones.**
  - La pregunta 9: sus fuentes tienen nombres, y en las trazas aparecen enmascarados, así que el recálculo no
    coincidía con lo que decidió el control.
  - La pregunta 19, que es la trampa: no tiene respuesta redactada.
  - Las marcas `[NOMBRE]` y `[DIRECCION]` que deja la capa de privacidad no se cuentan como palabras.
- **Control del recálculo.** En las 44 respuestas que quedan coincide con la decisión que tomó el control en la
  corrida.
- **Etiqueta.** Fiel o infiel, según si todo lo que afirma la respuesta está en las citas. No se mide si está
  completa. La clasificó Claude leyendo cada respuesta contra sus citas y la respuesta esperada. Las 4 infieles
  se revisaron leyendo el texto completo. Conviene que una persona las vuelva a mirar.
- **Datos.** `2026-11-30-calibracion-cuota-dev.json`: id, cuota, fiel y si la frenó el control. Sin texto.

## Resultado

44 respuestas: 40 fieles y 4 infieles.

| Umbral | Fieles frenadas (de 40) | Infieles frenadas (de 4) |
|---|---|---|
| **0,25 (actual)** | **9** | **3** |
| 0,30 | 5 | 2 |
| 0,35 | 4 | 2 |
| **0,40** | **1** | **2** |
| 0,45 a 0,55 | 1 | 2 |
| 0,60 | 0 | 1 |

- **Las infieles.**
  - 3 son de la pregunta 21: la cita viene cortada por el OCR y el modelo interpreta mal el artículo. Sus cuotas
    son 0,63, 0,56 y 0,29.
  - 1 es de la pregunta 15: dice que el orden del día tenía "cuatro puntos" y eran seis. Su cuota es 0,10, así
    que ningún umbral la frena: es un error de conteo, no de palabras ajenas.
- **Las fieles frenadas con el 0,25 actual.** Son 9 de 40 (22 %), en 7 preguntas distintas, y casi todas por
  comentarios sobre las citas o por cómo se nombra la fuente. Solo una fiel supera 0,40: la pregunta 3, con
  0,56.

## Lectura

- **Subir el umbral a 0,40** recupera 8 de las 9 respuestas fieles frenadas, y frena una infiel menos (la de
  0,29, que dice bien el 36 % anual pero agrega una condición equivocada).
- **Entre 0,40 y 0,55 no cambia nada** en estos datos. 0,40 deja más margen hacia el lado seguro.
- **La cuota no detecta errores de contenido** con palabras de la fuente, como el "cuatro puntos". Para eso
  haría falta otro tipo de control.
- **Límites de la medición.**
  - Son 11 preguntas y 4 corridas, con un solo modelo y sobre los documentos de un solo consorcio.
  - Las 4 infieles salen de 2 preguntas.
  - La etiqueta es de Claude.

  Alcanza para decir que 0,25 es demasiado estricto con Haiku. No alcanza para fijar un valor fino.
- **No se puede volver a medir en test.** El test de consultas y el del agente ya se corrieron con 0,25. Si se
  cambia el umbral, la mejora queda medida solo en dev, y el informe tiene que decirlo así.

## Propuesta, sin aplicar

Cambiar `MAX_PALABRAS_SIN_RESPALDO` de 0,25 a 0,40 en `src/consorcio/consulta/buscador.py` y sacar el
comentario "sin calibrar", con una referencia a esta medición. Hay que hacerlo con el ciclo: test que falla
primero, suite, `revisar_cambio.py`, y comparar en dev las consultas y el agente. Lo decide Jess.
