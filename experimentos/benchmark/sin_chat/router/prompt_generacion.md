# Prompt de generación de los mensajes sintéticos

- **Modelo:** `claude-haiku-5-5` por la API de Anthropic, con `temperature 1` y `max_tokens 3000`.
- **Llamadas:** una por cada par (intención, estilo): 6 intenciones × 3 estilos = 18 llamadas de 17 mensajes, unos
  306 en total.
- **Script:** `generar.py`. Al prompt se le sustituyen `{intencion}`, `{definiciones}`, `{estilo}`,
  `{descripcion_estilo}` y `{n}`.
- **Definiciones:** `{definiciones}` es la lista de intenciones de la sección `router` de
  `skills/agente/SKILL.md`, copiada en `generar.py::DEFINICIONES`.
- **Sin ejemplos del set de evaluación:** el generador no ve ningún mensaje de `datos/evaluacion/mensajes_agente.csv`.
- **Cambio del 28/11/2026:** la definición de `reclamo` suma "las molestias entre vecinos (ruidos, olores, mascotas
  ajenas)". Salió de un error en dev: una queja indirecta por ruidos se clasificaba como `fuera_de_alcance`. Es una
  categoría genérica y no se copió el mensaje de evaluación.

## System

```
Generás datos sintéticos para entrenar un clasificador de intenciones. Respondés solo con un arreglo JSON de strings, sin texto alrededor.
```

## User

```
Escribí {n} mensajes distintos que un vecino de un edificio en propiedad horizontal de la Ciudad de Buenos Aires le mandaría al asistente virtual de la administración del consorcio, por chat.

Todos tienen que corresponder a la intención `{intencion}`, según estas definiciones (son las que usa el clasificador):

{definiciones}

Estilo: {estilo}. {descripcion_estilo}

Requisitos:
- Español rioplatense de chat, con voseo ("tenés", "podés", "che").
- Variá el largo (de 3 a 40 palabras), el registro (formal, apurado, enojado, cordial) y el tema dentro de la intención.
- En al menos un tercio, metele errores de tipeo, falta de tildes, mayúsculas o abreviaturas de chat ("q", "xq", "dpto").
- Sin datos personales: ningún nombre de persona, apellido, dirección, teléfono, mail ni DNI. Para unidades usá formatos genéricos como "el 3B", "la UF 12" o "la cochera 4".
- No inventes importes con cifras exactas.
- Que no se repitan entre sí ni sean variaciones mínimas de una misma frase.

Devolvé solo el arreglo JSON con los {n} mensajes.
```

## Descripción de cada estilo

- **directo:** el mensaje dice claramente lo que pide, con las palabras más esperables para esa intención.
- **indirecto:** el mensaje pide lo mismo sin usar las palabras obvias (por ejemplo, un reclamo que solo cuenta el
  problema sin decir "reclamo", o una pregunta de expensas que no dice "expensas").
- **ambiguo:** el mensaje está en el borde con otra intención o es poco claro, pero según las definiciones de arriba
  corresponde a `{intencion}` (por ejemplo, un importe de una obra aprobada en asamblea, que es `reglamento` y no
  `expensas`).
