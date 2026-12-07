# Estimación del costo de operar el sistema (02/12/2026)

Cuánto costaría tener un consorcio funcionando un mes, partiendo de lo que ya se midió. Los costos medidos están en
`docs/resultados.md` (§2) y en `docs/evaluaciones/`; acá se los combina con **supuestos de uso**, que están marcados como tales. La
única forma de saber el uso real es medirlo con un consorcio en marcha: la tabla `turnos`, `gastos_modelo` y el CRM ya lo
registran.

Consorcio de referencia: **Mercedes 274**, con 142 unidades.

## Resumen

| Por consorcio y por mes | Bajo | Medio | Alto |
|---|---|---|---|
| Modelo (agente, ingesta y mantenimiento), con Haiku 5.5 | 0,07 USD | **0,21 USD** | 0,58 USD |
| Twilio, solo SMS (opcional) | 0,10 USD | 0,31 USD | 0,62 USD |
| Twilio, SMS y llamada (opcional) | 0,81 USD | 2,43 USD | 4,85 USD |

Costos fijos, en total y no por consorcio:

| Por mes, para toda la plataforma | USD |
|---|---|
| Servidor (VM de 2 vCPU y 4 GB) | 5 a 8 |
| Respaldos automáticos de la VM (20 % del precio de la VM) | 1 a 1,60 |
| Dominio propio (opcional; hoy se usa `sslip.io`, que es gratis) | menos de 1 |
| Número de Twilio (solo si se usan SMS o llamadas) | 1,15 |
| **Fijo sin Twilio** | **6,50 a 10,60; se toma 8,80** |

**Costo total por mes**, en el escenario medio:

| Consorcios | Total sin Twilio | Por consorcio | Total con SMS de Twilio | Por consorcio |
|---|---|---|---|---|
| 1 | 9,01 USD | 9,01 USD | 10,47 USD | 10,47 USD |
| 10 | 10,90 USD | 1,09 USD | 15,15 USD | 1,52 USD |
| 50 | 19,30 USD | 0,39 USD | 35,95 USD | 0,72 USD |

Total sin Twilio = 8,80 + consorcios × 0,21. Con SMS se suman 1,15 del número y 0,31 por consorcio. No se midió si una
sola VM de 4 GB aguanta 50 consorcios: la fila de 50 supone que sí.

- **El modelo es lo más barato.** En el escenario medio, un consorcio gasta unos 20 centavos de dólar por mes en llamadas
  al modelo.
- **Lo que más pesa es fijo:** el servidor y sus respaldos. Con un solo consorcio, son casi todo el costo; con 50, el
  costo por consorcio baja a unos 40 centavos.
- **Si se usan las llamadas de Twilio, pasan a ser el gasto variable más grande**, más de 10 veces el del modelo.
- **Puesta en marcha:** ingestar los 16 documentos que hoy tiene Mercedes 274 cuesta unos **0,41 USD, una sola vez**.

## 1. Costos medidos

Todo con precios de lista. Precios de los modelos en `src/consorcio/config.py` (`PRECIOS_USD_POR_MILLON`).

| Qué | Modelo | Costo medido | Fuente |
|---|---|---|---|
| Mensaje al agente (router y respuesta) | Claude Haiku 5.5 | 0,00037 USD por mensaje (0,0066 USD los 18 de test) | resultados §2, `2026-11-29-agente-test.md` |
| Consulta con cita (dos llamadas) | Claude Haiku 5.5 | 0,0008 a 0,0009 USD | resultados §2 |
| Ingesta de un PDF con texto | gemini-3.5-flash-lite | 0,0013 a 0,0037 USD por página; la liquidación de 16 páginas, 0,02 USD | resultados §2 |
| Ingesta de un PDF escaneado (visión) | gemini-3.5-flash-lite | 0,0025 a 0,0058 USD por página; el reglamento de 60 páginas, 0,17 USD | resultados §2 |
| Mensaje de un proveedor (mantenimiento) | Claude Haiku 5.5 | 0,00076 USD (0,0152 USD los 20 de test) | `2026-12-02-mantenimiento-test.md` |
| Cierre de una visita (mantenimiento) | Claude Haiku 5.5 | 0,00015 USD (0,0016 USD los 11 de test) | `2026-12-02-mantenimiento-test.md` |

Precios externos, consultados el 02/12/2026:

| Qué | Precio de lista | Fuente |
|---|---|---|
| SMS saliente a la Argentina (Twilio) | 0,1034 USD por segmento | [twilio.com/en-us/sms/pricing/ar](https://www.twilio.com/en-us/sms/pricing/ar) |
| Llamada saliente a un celular de la Argentina (Twilio) | 0,3528 USD por minuto | [twilio.com/en-us/voice/pricing/ar](https://www.twilio.com/en-us/voice/pricing/ar) |
| VM de 2 vCPU y 4 GB (Hetzner CX23 o similar) | unos 5 a 8 USD por mes, según el plan | [betterstack.com, reseña de Hetzner 2026](https://betterstack.com/community/guides/web-servers/hetzner-cloud-review/) |
| Respaldos automáticos de la VM (Hetzner, 7 copias diarias) | 20 % del precio de la VM | [docs.hetzner.com, preguntas de facturación](https://docs.hetzner.com/cloud/billing/faq/) |
| Número local de EE. UU. (Twilio) | 1,15 USD por mes | [twilio.com/en-us/phone-numbers](https://twilio.com/en-us/phone-numbers) |
| Dominio `.com.ar` (NIC Argentina) | AR$ 8.500 por año (precio de 2025; no se encontró el de 2026) | [tiendanube.com, guía de NIC](https://www.tiendanube.com/blog/como-registrar-dominio-com-ar-en-nic/) |

## 2. Supuestos de uso

**No están medidos.** Son órdenes de magnitud para ver qué partida pesa más.

| Por consorcio y por mes | Bajo | Medio | Alto |
|---|---|---|---|
| Mensajes de vecinos al agente | 50 | 150 | 500 |
| Documentos nuevos (liquidación, actas, convocatorias) | 1 | 3 | 5 |
| Tareas de mantenimiento | 1 | 3 | 6 |

- **Mensajes:** el escenario medio es un vecino de cada 10 escribiendo unas 10 veces por mes.
- **Documentos:** como mínimo, la liquidación mensual. Se cuenta cada documento como una liquidación con texto
  (0,02 USD); un escaneado largo cuesta más (el reglamento, 0,17 USD).
- **Tareas:** los 4 mantenimientos programados de la demo (ascensor mensual, matafuegos anual, desinfección trimestral,
  tanque semestral) dan unas 19 tareas por año, entre 1 y 2 por mes. El medio supone más equipos.
- **Por tarea:** 6 mensajes del proveedor y un cierre, unos 0,0047 USD de modelo. Si se usa Twilio, un SMS con el
  pedido y una llamada de 2 minutos a un celular, unos 0,81 USD.

## 3. Cálculo

Costo de modelo = mensajes × 0,0009 + documentos × 0,02 + tareas × 0,0047. Para los mensajes se toma el costo de la
consulta con cita, que es el camino más caro; el promedio medido por mensaje es menor (0,00037 USD).

| | Bajo | Medio | Alto |
|---|---|---|---|
| Agente | 0,045 | 0,135 | 0,450 |
| Ingesta | 0,020 | 0,060 | 0,100 |
| Mantenimiento | 0,005 | 0,014 | 0,028 |
| **Modelo, total (USD)** | **0,07** | **0,21** | **0,58** |
| Twilio, solo SMS (USD) | 0,10 | 0,31 | 0,62 |
| Twilio, SMS y llamada (USD) | 0,81 | 2,43 | 4,85 |

**Tope de gasto.** El tope mensual configurado (`TOPE_USD_MENSUAL=20`) es global y cubre solo el modelo. Alcanza para
unos 95 consorcios en el escenario medio, o 34 en el alto. Twilio y el servidor se pagan aparte.

## 4. Qué cambia la cuenta

- **El modelo.** Todo está calculado con Haiku 5.5. Sonnet 5.5 cuesta 20 veces más por token, tanto de entrada como de
  salida: el escenario medio pasaría de 0,21 a unos 4,20 USD por consorcio y por mes. Sigue siendo poco al lado del
  servidor, pero entran 20 veces menos consorcios en el tope.
- **La ingesta se midió con gemini-3.5-flash-lite**, a precio de la capa paga. Con la capa gratuita, Google
  probablemente no la cobra. Con Haiku 5.5 debería salir más barata (0,10 y 0,50 USD por millón de tokens, contra 0,30 y
  2,50), pero no se midió.
- **Los escaneados.** Un consorcio que sube muchos PDFs escaneados paga más de ingesta: en general, una página leída con
  visión cuesta más que una con texto.
- **Twilio es opcional.** Sin llamadas ni SMS, el mantenimiento sigue funcionando por el chat del proveedor, y su costo
  es solo el del modelo. Si se usa, conviene empezar por el SMS: es unas 7 veces más barato que una llamada de 2 minutos.
  Además, el número de Twilio cuesta 1,15 USD por mes, se use o no.
- **El servidor no crece con el uso de un consorcio**, sino con la cantidad de consorcios y la memoria que pidan
  Postgres, SeaweedFS y MLflow. Una VM de 4 GB alcanza para la demo; no se midió con cuántos consorcios se satura.

## 5. Qué no está incluido

- **Un respaldo fuera de Hetzner.** Los respaldos de la tabla son del disco de la VM, que incluye la base y los PDFs, pero
  quedan en el mismo proveedor. Una copia en otro lado (por ejemplo, un `pg_dump` diario a otro bucket) costaría
  centavos por mes con estos volúmenes, pero no se consultó.
- **Avisos a vecinos redactados por el agente** (mantenimiento): no tienen costo medido. Son una llamada corta por
  aviso, del orden del cierre de una visita.
- **Modelos locales:** no se compararon en costo. Ahorrarían el gasto del modelo, que ya es la partida más chica, pero
  pedirían una VM con más memoria o con GPU, que es la partida más grande.
- **El tiempo de la administración:** no hay datos de cuánto tarda hoy en responder una consulta, así que no se puede
  calcular el ahorro (`docs/resultados.md` §2).
- **Impuestos y tipo de cambio:** todos los precios son en dólares, sin IVA.
