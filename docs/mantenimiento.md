# Mantenimiento preventivo

Este es el diseño del módulo de mantenimiento preventivo, y todas las partes de la construcción lo siguen. Si
algo de este documento choca con `CLAUDE.md`, mandan las reglas de `CLAUDE.md`. Las dudas abiertas están al
final.

## 1. Objetivo

Que los mantenimientos periódicos del edificio (ascensores, matafuegos, tanques, desinfección, destapaciones,
bombas, portones, etc.) se coordinen solos:

- el sistema detecta el vencimiento;
- coordina día y hora con el proveedor según la agenda del encargado;
- avisa a quienes corresponde;
- registra el resultado.

Las decisiones las toma la administración: el sistema propone y la administración aprueba.

## 2. Quién hace qué

| Quién | Cuenta | Qué hace |
|---|---|---|
| Administración | `membresias.rol = 'administracion'` | Carga proveedores y planes, define la agenda del encargado, aprueba pedidos, fechas y avisos, y recibe lo que se escala |
| Encargado | Rol nuevo `encargado` en `membresias` e `invitaciones` | Ve su agenda y las visitas. Cuenta en lenguaje natural qué pasó en cada una |
| Proveedor | Sin cuenta | Responde desde un link único con token. En la base va solo el hash, como en `invitaciones`, y el link vence |
| Vecinos (`propietario`, `inquilino`) y `consejo` | Las que ya existen | Reciben los avisos que les corresponden y los marcan como leídos |

## 3. Conceptos

Acá se dice qué información guarda cada concepto. Las tablas se diseñan en la parte 1. Todo lleva
`consorcio_id`.

| Concepto | Qué guarda |
|---|---|
| **Proveedor** | Nombre, rubro, contacto y si es habitual. Historial de cumplimiento: visitas hechas, reprogramadas y en las que no se presentó |
| **Plan de mantenimiento** | Equipo o sector, tipo, frecuencia, próximo vencimiento, proveedor asignado y duración estimada. Si requiere acceso y quién lo da. Plazos de coordinación, aviso y escalado. Destinatarios del aviso: encargado, todos los vecinos, unidades funcionales afectadas, consejo. Si está activo |
| **Tarea** | Una por vencimiento de un plan. Guarda el estado, la fecha propuesta, la fecha confirmada, las respuestas del proveedor (texto e interpretación), el reporte del encargado (texto e interpretación) y el comprobante |
| **Agenda del encargado** | Horario semanal, ausencias (vacaciones, licencias), quién lo reemplaza durante cada ausencia y las visitas confirmadas |
| **Aviso** | Tarea de origen, destinatarios, texto, estado (`borrador`, `aprobado`, `publicado`) y si cada destinatario lo leyó |

## 4. Estados de la tarea

Estados normales: `pendiente` → `esperando_proveedor` → `fecha_propuesta` → `confirmada` → `realizada`.
`realizada` es el cierre.

Estados de excepción: `escalada` (la tiene que resolver la administración) y `cancelada`.

Los nombres son propios de la tarea. `pendiente` también existe en `solicitudes`, pero en otra tabla y con
otro significado: acá quiere decir que el pedido al proveedor espera la aprobación de la administración.

| Origen | Qué lo dispara | Destino | Quién actúa |
|---|---|---|---|
| — | La tarea diaria encuentra un plan activo dentro del plazo de coordinación y sin tarea para ese vencimiento | `pendiente` | Sistema. El modelo redacta el pedido |
| `pendiente` | La administración aprueba o edita el pedido | `esperando_proveedor` | Administración. Se genera el link |
| `esperando_proveedor` | Pasan 48 h sin respuesta | `esperando_proveedor`, con un recordatorio | Sistema |
| `esperando_proveedor` | Después del recordatorio, sigue sin contestar | `escalada` | Sistema |
| `esperando_proveedor` | La respuesta es ambigua ("la semana que viene") o es una pregunta | `esperando_proveedor`. Se repregunta, sin adivinar | Sistema |
| `esperando_proveedor` | Propone un horario en que el encargado no está o está ocupado, o una fecha posterior al vencimiento | `esperando_proveedor`. Se le ofrecen horarios libres | Sistema. La validación es de código |
| `esperando_proveedor` | Acepta o propone una fecha válida | `fecha_propuesta` | Proveedor. La validación es de código |
| `esperando_proveedor` | Rechaza el trabajo | `escalada` | Proveedor |
| `fecha_propuesta` | La administración aprueba la fecha | `confirmada`. El modelo redacta el aviso | Administración |
| `fecha_propuesta` | La administración no acepta la fecha | `esperando_proveedor`. Se le ofrecen otros horarios libres | Administración |
| `pendiente`, `esperando_proveedor`, `fecha_propuesta` | Faltan 3 días para el vencimiento y no hay fecha confirmada | `escalada` | Sistema |
| `confirmada` | El proveedor cancela desde el link | `pendiente`, con un pedido nuevo | Proveedor. Suma una reprogramada al historial y se vuelve a avisar a quienes ya habían recibido el aviso |
| `confirmada` | El encargado reporta que el proveedor no vino | `pendiente`, con un pedido nuevo | Encargado. Suma un "no se presentó" al historial y se vuelve a avisar a quienes ya habían recibido el aviso |
| `confirmada` | El encargado no pudo dar acceso o el trabajo quedó a medias | `escalada` | Encargado |
| `confirmada` | El encargado reporta que el trabajo se hizo y se adjunta el comprobante | `realizada` | Encargado. Suma una visita hecha al historial y se calcula el próximo vencimiento |
| `escalada` | La administración retoma la coordinación | `pendiente` | Administración |
| Cualquiera menos `realizada` | La administración cancela o desactiva el plan | `cancelada` | Administración |

- Una tarea que vuelve a `pendiente` dentro de los 3 días previos al vencimiento queda escalada en la próxima
  corrida de la tarea diaria.
- Cada transición se hace con un UPDATE condicional sobre `estado`, como en `agente/bandeja.py`: si dos
  acciones llegan juntas, gana una.
- Cada transición queda registrada con la fecha, quién la hizo y el motivo.

## 5. Plazos y cálculos

Todos los plazos se configuran por plan. Estos son los valores iniciales:

| Plazo | Valor inicial |
|---|---|
| Coordinación | La tarea se crea 7 días antes del vencimiento |
| Respuesta del proveedor | Un recordatorio a las 48 h sin respuesta. Si sigue sin contestar, se escala |
| Aviso | Se publica 48 h antes de la visita, o en el momento si la visita se confirma con menos anticipación. El día anterior hay un recordatorio al encargado |
| Escalado | 3 días antes del vencimiento sin fecha confirmada |
| Vencimiento del link del proveedor | Hasta el vencimiento de la tarea |

- **Próximo vencimiento:** se calcula sumando la frecuencia a la fecha prevista, no a la fecha real. Así el
  calendario no se corre si una visita se atrasa.
- **Horarios libres:** son los del horario semanal, sin ausencias ni visitas confirmadas, y con lugar para la
  duración estimada del trabajo.
- **Tarea diaria:** revisa todo lo anterior sin modelo.
  - Correrla dos veces el mismo día no duplica nada: hay una tarea por plan y vencimiento, y un solo
    recordatorio, escalado o publicación por tarea y por hecho.
  - Acepta una fecha simulada para la demo y los tests.
  - Se corre con un comando de `make`.

## 6. Qué hace el modelo y qué hace el código

| Modelo | Código |
|---|---|
| Redacta el pedido al proveedor | Detecta los vencimientos y calcula los plazos |
| Interpreta la respuesta del proveedor: si acepta, propone otra fecha, rechaza o pregunta, y qué fecha y hora | Garantiza que nada se duplique (idempotencia) |
| Redacta los avisos | Calcula los horarios libres |
| Interpreta el reporte del encargado (realizada, no vino, no pudo entrar, parcial o requiere seguimiento) y extrae la observación | Valida que la fecha que extrajo el modelo cae en un horario libre y es anterior al vencimiento |
| | Decide los destinatarios de cada aviso |
| | Hace las transiciones de estado |
| | Calcula el próximo vencimiento |

- El modelo nunca decide destinatarios, estados ni qué fechas son válidas. Devuelve una salida estructurada,
  y el código decide qué hacer con ella.
- **Si el modelo falla o el tope de gasto está excedido:**
  - los avisos salen con una plantilla fija;
  - lo demás (el pedido, la interpretación de la respuesta del proveedor y la del reporte) se escala a la
    administración.
- **Llamadas:**
  - todas pasan por `llm.py` (`invocar_estructurado`), llevan `max_tokens` y registran su costo en el
    `Contador`, con `consorcio_id`;
  - consultan `tope_excedido()` antes de llamar al modelo;
  - quedan trazadas en MLflow como el resto del sistema.
- **Prompts:** van en un skill nuevo, `skills/mantenimiento/SKILL.md`, con `version:` en el frontmatter. No van
  en el código.

## 7. Aprobación humana

La administración aprueba tres cosas antes de que lleguen a alguien:

- el pedido al proveedor;
- la fecha confirmada;
- cada aviso, antes de publicarlo.

Para medir el efecto de editar se guarda lo que propuso el modelo y lo que quedó al final, como en
`solicitudes` (`titulo`/`detalle` frente a `titulo_final`/`detalle_final`):

- el texto propuesto y el final del pedido y de cada aviso;
- la fecha propuesta y la confirmada.

## 8. Pantallas

| Pantalla | Quién | Qué muestra |
|---|---|---|
| Proveedores | Administración | Alta, edición e historial de cumplimiento de cada proveedor |
| Planes | Administración | Alta, edición y desactivación de planes, con sus plazos y destinatarios |
| Panel de mantenimiento | Administración | Vencimientos próximos, tareas atrasadas, lo que espera aprobación, lo escalado e historial |
| Agenda del encargado | Administración | Horario semanal, ausencias, reemplazos y visitas confirmadas |
| Pantalla del encargado | Encargado | Su agenda, las visitas próximas y un campo para el reporte y el comprobante |
| Link del proveedor | Proveedor, sin login | El pedido, los horarios libres y un campo para responder o cancelar |
| Avisos | Cada usuario | Sus avisos, leídos y sin leer |

Todo POST lleva CSRF, la CSP sigue siendo `default-src 'self'`, los tonos van en `web.css` y los íconos en
`_iconos.html`.

## 9. Comprobante

Al cerrar la tarea se adjunta un PDF o una foto del comprobante o certificado. Se guarda en el bucket que ya
existe (`almacen/crudos.py`), con una clave que lleva el `consorcio_id`. No pasa por la ingesta de documentos:
no se extrae texto ni entra en la búsqueda.

## 10. Fuera de alcance

| Qué | Por qué |
|---|---|
| Mandar los avisos y el link de verdad por mail o WhatsApp | No hay SMTP ni un número verificado, y Telegram está congelado. Los avisos y el link del proveedor funcionan dentro de la web |
| Calendarios externos | La agenda del encargado vive en la base. Sincronizarla suma credenciales y un proveedor externo |
| Presupuestos y pagos | Son otro proceso, que pasa por las facturas, y las facturas están fuera de esta etapa |
| Buscar proveedores nuevos en internet | La administración carga a los proveedores con los que ya trabaja |

## 11. Evaluación

- **Hipótesis:** el modelo interpreta las respuestas de los proveedores y los reportes del encargado mejor que
  un baseline sin modelo, hecho con expresiones regulares y palabras clave.
- **Baseline:** devuelve la misma salida estructurada que el modelo. Se ajusta en dev para que no sea un rival
  de paja.
- **Set:**
  - unos 50 mensajes sintéticos, entre respuestas de proveedores y reportes del encargado, en un CSV nuevo en
    `datos/evaluacion/`, sin nombres ni direcciones reales;
  - cada mensaje lleva su intención, la fecha y hora esperadas y el estado resultante esperado, además de la
    fecha de referencia y la agenda contra la que se valida;
  - la partición dev/test queda fija antes de la primera corrida con modelo.
- **Métricas** (por configuración y partición, informadas en cantidades y en pares, como en el plan del agente):

| Métrica | Qué cuenta |
|---|---|
| Acierto de intención | La intención interpretada coincide con la etiqueta |
| Fecha y hora exactas | Coinciden la fecha y la hora extraídas, cuando hay una |
| Estado resultante | Después de la validación del código, la tarea queda en el estado esperado |
| Escalados de más y de menos | Mensajes que se escalaron sin necesidad, o que tenían que escalarse y no se escalaron |
| Costo y latencia | USD y segundos por mensaje |

- **Reglas:**
  - el plan se fija en `docs/evaluaciones/` antes de correr con modelo;
  - test se corre una sola vez, con la versión final, como en `docs/evaluaciones/2026-11-21-plan-agente.md`;
  - los resultados van en otro archivo con fecha y se tienen que poder reproducir desde el repo.

## 12. Integración con el resto

- **No toca** el chat, el router ni la búsqueda, para no invalidar las evaluaciones ya corridas.
- **Toca:**
  - el rol nuevo `encargado` en `ROLES`, en `membresias` y en `invitaciones`, con su migración;
  - el menú de la web;
  - el bucket.
- **Aislamiento:**
  - cada consorcio ve solo lo suyo;
  - la capa de datos exige `consorcio_id` (`exigir_consorcio`);
  - un recurso de otro consorcio da 404;
  - el token del proveedor solo abre su tarea.
- **Documentación:** se actualizan `src/LEEME.md`, `docs/poc.md`, la bitácora y `README.md` (§8 y §9).

## 13. Orden de construcción

Cada parte se prueba antes de pasar a la siguiente.

1. **Base de datos:** la migración 0012, con todo el modelo.
2. **Configuración:** pantallas de proveedores y planes, con datos de ejemplo en `sembrar-demo`.
3. **Tarea diaria:** vencimientos, recordatorios y escalados, con fecha simulable y comando de `make`.
4. **Agenda:** horario, ausencias, reemplazos y cálculo de horarios libres.
5. **Evaluación:** el set y el baseline sin modelo.
6. **Coordinación con el proveedor:** link, interpretación, validación y aprobación.
7. **Avisos:** destinatarios, redacción, aprobación, publicación y leídos.
8. **Encargado y cierre:** rol, pantalla, reporte, comprobante, historial del proveedor y próximo vencimiento.
9. **Panel y cierre del módulo:** panel de mantenimiento, evaluación en test, costos y documentación.

## Preguntas abiertas

1. **Alcance:** `CLAUDE.md` pone "proveedores y calendario" fuera de esta etapa, y este módulo los suma.
   ¿Se actualiza `CLAUDE.md`?
2. **Link del proveedor sin login:** hoy la web redirige todo a `/entrar`, salvo `/salud`, `/entrar`,
   `/registro` y los estáticos, y el CSRF va atado a la sesión. ¿Se abre una ruta pública con un CSRF que no
   dependa de la sesión?
3. **Cómo le llega el link al proveedor:** como no hay mail, ¿la administración lo copia y lo manda por su
   cuenta? Si el token se ve una sola vez, como en las invitaciones, el "recordatorio" al proveedor no se
   puede mandar. ¿Es un aviso a la administración para que lo vuelva a mandar? ¿Se puede regenerar el link?
4. **Plazo entre el recordatorio y el escalado:** ¿cuánto se espera después del recordatorio? ¿Otras 48 h?
5. **Mensajes al proveedor después del pedido:** las repreguntas y los horarios libres que se le ofrecen, ¿los
   aprueba también la administración, o solo el primer pedido?
6. **Escalada:** ¿la administración puede cargar a mano una fecha que acordó por teléfono y pasar la tarea
   directo a `confirmada`, con la validación de horario libre?
7. **Comprobante:** ¿quién lo adjunta, el encargado o la administración? ¿Es obligatorio para cerrar la tarea?
8. **"Requiere seguimiento":** ¿cierra como `realizada` con la observación a la vista, o escala?
9. **Visita sin reporte:** ¿qué pasa si la fecha de la visita pasa y el encargado no reporta nada?
10. **Aviso sin aprobar:** ¿qué pasa si a las 48 h de la visita el aviso todavía no está aprobado?
    El recordatorio al encargado del día anterior, ¿también pasa por la aprobación?
11. **Rol `encargado`:**
    - ¿qué lugar ocupa en `ROLES`? El orden decide el rol principal;
    - ¿va con `unidad_id` NULL, o puede tener una unidad (portería)?;
    - ¿ve el chat y los documentos? Si los ve, `atender` recibe un rol que `skills/agente/SKILL.md` no
      conoce.
12. **Reemplazo y acceso:**
    - el reemplazo, ¿es un usuario del sistema o solo un nombre?;
    - en los días de ausencia, ¿los horarios libres salen del horario del reemplazo, o esos días no se
      ofrecen?;
    - si el acceso lo da otra persona (la administración o una unidad), ¿se valida contra la agenda del
      encargado?
13. **Bucket:** `crudos.py` solo sube PDFs (clave `<consorcio>/<sha256>.pdf`, `ContentType` PDF), así que
    para las fotos hace falta otra clave y otro tipo. Sin `S3_ENDPOINT_URL` no sube nada: ¿qué pasa con el
    comprobante en ese caso?
14. **Quién corre la tarea diaria:** el repo no tiene un programador de tareas, y `app` corre con
    `sleep infinity`. ¿Alcanza con el comando de `make`, corrido a mano o con un cron del host?
15. **Zona horaria:** el código usa UTC. La agenda y "el mismo día" de la tarea diaria, ¿van en hora de
    Buenos Aires?
16. **Escalados:** ¿se ven solo en el panel de mantenimiento, o también en `/bandeja`? `solicitudes` exige un
    `autor_id` y tiene `tipo` y `motivo` cerrados, así que lo segundo pide cambiar esas restricciones.
17. **Costo:** `llamadas_modelo` exige un `documento_id`, así que no sirve para estas llamadas. ¿El costo
    queda solo en `gastos_modelo` y en MLflow? El CRM lee `turnos`, así que no lo vería. El docstring de
    `tope.py` dice que solo `atender` e `ingestar_pdf` consultan el tope.
18. **Vecinos sin cuenta:** los avisos llegan solo a los usuarios con membresía. Una unidad afectada sin
    usuarios no se entera.
19. **Plan con tareas abiertas:** si una tarea queda abierta o se cancela, ¿avanza igual el próximo
    vencimiento del plan? ¿Se crea la tarea siguiente mientras la anterior sigue abierta?
