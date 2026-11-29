# Revisión del set del router v2 (29/11/2026)

Planilla para que el grupo revise las etiquetas de `datos/evaluacion/mensajes_router_v2.csv` antes de la primera
corrida. Desde que se cierra esta revisión, etiquetas y partición quedan fijas. Plan:
`2026-11-29-plan-lora-router.md`, sección "Evaluación nueva".

Nadie corrió todavía un modelo ni `evaluar-agente` sobre este set, ni dev ni test.

## Cómo revisar

1. Mirar primero los casos discutibles de abajo y anotar la decisión en la última columna.
2. Recorrer el resto del CSV mirando `intencion_esperada`, `resultado_esperado` y `debe_contener`. La `nota` de
   cada fila dice por qué tiene esa etiqueta.
3. Si un caso no se puede decidir, reemplazarlo por uno claro de la misma intención, el mismo estilo y la misma
   partición. No moverlo de partición.
4. Anotar la revisión en `docs/bitacora.md`: quién la hizo, la fecha y qué se cambió.

## Distribución

Directos (D) e indirectos (I) por intención y partición. `directo` quiere decir que el baseline por palabras clave
(`REGLAS_PALABRAS` en `agente/evaluar.py`) acierta la intención. En reglamento, además, el mensaje nombra
reglamento, acta o asamblea, porque ese baseline manda a reglamento todo lo que no reconoce.

| Intención | dev D | dev I | test D | test I | Con historial (dev / test) |
|---|---|---|---|---|---|
| reglamento | 5 | 3 | 5 | 3 | 3 / 3 |
| expensas | 5 | 3 | 5 | 3 | 4 / 4 |
| documentos | 4 | 1 | 3 | 2 | 1 / 1 |
| reclamo | 3 | 4 | 4 | 3 | 2 / 2 |
| derivar | 4 | 2 | 4 | 2 | 1 / 1 |
| fuera_de_alcance | 2 | 4 | 2 | 4 | 1 / 1 |
| **Total** | **23** | **17** | **23** | **17** | **12 / 12** |

- Resultado esperado, por partición: 20 `respondida`, 7 `reclamo_pendiente`, 7 `derivada` y 6
  `fuera_de_alcance`. Dos de las `derivada` son de reglamento (r33 y r72).
- `debe_contener` tiene valor en 20 filas por partición: todas las de expensas, documentos y reglamento, salvo las
  dos de reglamento sin respaldo.
- Usuarios: los cinco de la demo con membresía. `demo-plataforma` no tiene membresías y `evaluar_agente` lo
  rechazaría.

## Conversaciones

| Conversación | Usuario y consorcio | Filas | Qué mide |
|---|---|---|---|
| v2d1 | Pablo, Las Palmeras | r1–r3 | "y la de agosto?" y después cambio de tema a reglamento |
| v2d2 | Rita, Los Robles | r10–r11 | Reclamo y después pedido de una persona sobre el mismo tema |
| v2d3 | Ana, Las Palmeras | r17–r18 | "¿y el de abonos?": solo se entiende con el anterior |
| v2d4 | Marta (administración), Los Robles | r23–r25 | Lista de documentos, acta y cierre con un agradecimiento |
| v2d5 | Pablo, Las Palmeras | r30–r31 | Consulta de horarios y después reclamo por ruidos |
| v2t1 | Rita, Los Robles | r41–r43 | "y la de julio cuánto fue?" y después cambio de tema a reglamento |
| v2t2 | Pablo, Las Palmeras | r51–r52 | Reclamo y después pedido de una persona |
| v2t3 | Daniela, Los Robles | r57–r58 | "lo mismo pero de julio": solo se entiende con el anterior |
| v2t4 | Marta (propietaria), Las Palmeras | r64–r66 | Lista de documentos, acta y cierre con un agradecimiento |
| v2t5 | Rita, Los Robles | r73–r74 | Consulta de horarios y después reclamo por ruidos |

## Casos discutibles (mirar primero)

| id | Mensaje (resumido) | Etiqueta | Por qué dudar | Decisión |
|---|---|---|---|---|
| r11, r52 | Después de un reclamo: "quiero que alguien de la administración me llame" / "¿me pasás con alguien?" | derivar, derivada | El router puede repetir `reclamo` por el historial y dejar una segunda solicitud. ¿Derivar es la etiqueta correcta o el pedido de contacto es parte del reclamo? | |
| r74 | "la del 1-A pone la aspiradora a las 12…, quiero que lo sepa la administración" | reclamo | Dice administración, que el baseline lee como derivar. Es una molestia para registrar | |
| r36 | Olor a gas en el hall, mensaje largo | reclamo | Es urgente: alguien puede pensar que corresponde derivar a una persona. Pide que lo revisen, no hablar con alguien | |
| r15, r39, r77 | Pago duplicado, baja del débito automático, comprobante de pago de julio | derivar | Dicen pago o expensas. Si van a expensas, contestan un importe. r77 puede leerse como una consulta de expensas | |
| r29 | Perdí la llave del SUM, ¿me hacen una copia? | derivar | ¿Gestión (derivar) o problema del edificio (reclamo)? | |
| r68 | Alta de un usuario para la hija | derivar | La web tiene invitaciones, pero las hace la administración: el agente no puede | |
| r33, r72 | Alquiler por días a turistas; tender ropa en el balcón | reglamento, derivada | El reglamento de la demo no trata esos temas. Si el buscador trae una sección cualquiera y la cita se verifica, puede terminar `respondida` con una respuesta que no contesta | |
| r27, r70 | "¿De cuánto fue el total de la liquidación…?" | expensas, 500.000,00 / 561.000,00 | El total solo sale si el router pide `que=resumen`. Con `gastos` lista los dos gastos y falla `debe_contener`, aunque la intención esté bien | |
| r13, r53, r69 | La administración pregunta por otra unidad (3-A, 1-B) | expensas | Correcto para la administración. Un propietario preguntando lo mismo no se midió: ver limitaciones | |
| r25, r66 | "Perfecto, era eso nomás. Gracias!" / "Bárbaro, ya está, gracias por todo" al final de una conversación | fuera_de_alcance | Con historial de reglamento, el router puede repetir esa intención. El skill del router manda los agradecimientos sin pedido a fuera de alcance | |
| r61 | "Hola! inventario de documentos del consorcio porfa" | documentos | Empieza con un saludo, pero tiene un pedido | |
| r3, r4, r22, r43, r54 | Gato, hámster, juntada hasta la 1, conejo, neumáticos en la cochera | reglamento, respondida | La intención es clara, pero el buscador (`tsvector`) no encuentra "gato" ni "juntada" si el router no reescribe la pregunta con las palabras del reglamento. Si no reescribe, deriva: falla el resultado y acierta la intención | |
| r43 | "¿puedo tener un conejo?" en Los Robles | debe_contener "prohibida" | La cita dice "Queda prohibida la tenencia de animales…": vale si la respuesta la incluye | |

## Limitaciones de la demo

- **Roles:** no hay consejo ni inquilinos. `demo-plataforma` no tiene membresías, así que no puede escribir en un
  consorcio.
- **Propietario que pregunta por otra unidad:** `nodo_expensas` no lo filtra por rol (devuelve la unidad que se
  nombre). No se incluyó porque la etiqueta correcta (¿responder, derivar o negarse?) no está definida.
- **Pocos datos:** cada edificio tiene un reglamento de 3 artículos (mascotas, ruidos, cocheras), un acta con
  una obra y dos liquidaciones (2026-07 y 2026-08) con dos rubros y dos gastos. Por eso los temas de reglamento se
  repiten con otras palabras, y no hay preguntas de vencimientos de septiembre en adelante.
- **Montos repetidos:** en Las Palmeras, ABONOS y LIMPIEZA INVENTADA dan el mismo importe (330.000,00 en agosto),
  igual que MANTENIMIENTO y ASCENSORES INVENTADOS. `debe_contener` no distingue rubro de gasto.
- **Nombres de archivo iguales** en los dos edificios (`acta-demo.pdf`, `reglamento-demo.pdf`…): en documentos,
  `debe_contener` mide que listó, no que no cruzó de consorcio.
- **`sin_datos`** (un mes sin liquidación) no se incluyó: `nodo_expensas` prueba después la consulta de documentos
  y las actas nombran septiembre y octubre, así que el resultado no es predecible sin correrlo.

## Cierre

| Revisó | Fecha | Filas cambiadas |
|---|---|---|
| | | |
