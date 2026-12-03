# Mantenimiento preventivo

Este es el diseño del módulo de mantenimiento preventivo, y todas las partes de la construcción lo siguen. Si
algo de este documento choca con `CLAUDE.md`, mandan las reglas de `CLAUDE.md`.

## 1. Objetivo

Que los mantenimientos periódicos del edificio (ascensores, matafuegos, tanques, desinfección, destapaciones,
bombas, portones, etc.) se coordinen solos:

- el sistema detecta el vencimiento;
- coordina día y hora con el proveedor según el horario de visitas del edificio;
- avisa a quienes corresponde;
- registra el resultado.

El agente coordina solo dentro de las reglas, y lo que no puede resolver lo escala a la administración (§7).

## 2. Quién hace qué

| Quién | Cuenta | Qué hace |
|---|---|---|
| Administración | `membresias.rol = 'administracion'` | Carga proveedores y planes, define el horario de visitas, contesta lo que el agente no puede, aprueba fechas y avisos si prendió el interruptor (§7), registra cómo salió cada visita (resultado y observación) y recibe lo que se escala |
| Proveedor | Sin cuenta | Entra por un link permanente, uno por proveedor, que la administración le manda una sola vez. Ahí ve todos sus pedidos y conversa en cada uno. En la base va solo el hash del token, como en `invitaciones` |
| Vecinos (`propietario`, `inquilino`) y `consejo` | Las que ya existen | Reciben los avisos que les corresponden y los marcan como leídos |

## 3. Conceptos

Acá se dice qué información guarda cada concepto. Las tablas se diseñan en la parte 1. Todo lleva
`consorcio_id`.

| Concepto | Qué guarda |
|---|---|
| **Proveedor** | Nombre, rubro, contacto, teléfono, si es habitual y si está activo (para darlo de baja sin borrarlo). Historial de cumplimiento: visitas hechas, reprogramadas y en las que no se presentó |
| **Plan de mantenimiento** | Equipo o sector, tipo, frecuencia, próximo vencimiento, proveedor asignado y duración estimada. Si requiere acceso y quién lo da. Plazos de coordinación, aviso y escalado. Días de tolerancia. Destinatarios del aviso: todos los vecinos, unidades funcionales afectadas, consejo. Si está activo |
| **Tarea** | Una por vencimiento de un plan. Guarda el estado, la fecha propuesta, la fecha confirmada, las respuestas del proveedor (texto e interpretación), el reporte de la visita (resultado y observación) y el comprobante, si lo hay |
| **Horario de visitas** | Cuándo recibe visitas el edificio: un rango desde-hasta por día de la semana. Un día sin rango es un día sin visitas. Vale para todos los trabajos, abra quien abra |
| **Aviso** | Tarea de origen, tipo (`visita`, `reprogramacion` o `cancelacion`, cuando se cancela una visita ya avisada), destinatarios, texto, el bloque fijo con los datos de la visita, estado (`borrador`, `aprobado`, `publicado` o `retirado`) y si cada destinatario lo leyó. Los destinatarios son siempre usuarios con membresía en el consorcio |

- **Listas cerradas** (`configuracion.py`): el rubro del proveedor (`RUBROS`), el equipo o sector (`EQUIPOS`) y el tipo de
  mantenimiento (`TIPOS`) se eligen en un select, sin "Otro". Un valor guardado antes que no está en la lista se sigue
  viendo, pero al editar hay que elegir uno. Al elegir el proveedor de un mantenimiento programado van primero los del
  rubro del equipo (`RUBRO_DEL_EQUIPO`; `estaticos/programado.js` los reordena al cambiar el equipo).
- **Teléfono del proveedor:** opcional (migración 0021). Se valida como número argentino con `phonenumbers` y se guarda en
  formato internacional (+54…, con el 9 de los celulares); en Proveedores es un link `tel:`.
- **Frecuencia y duración:** la frecuencia va en meses (`frecuencia_meses`: 1, 3, 6, 12) y la duración estimada en
  minutos (`duracion_minutos`).
- **Acceso:** si el plan lo requiere, `acceso_lo_da` es `encargado`, `administracion` o `unidad`. En el último
  caso, `acceso_unidad_id` dice qué unidad funcional. Es solo informativo.
- **Destinatarios del plan:** dos marcas (`avisar_vecinos`, `avisar_consejo`). Las unidades
  afectadas van en `planes_unidades` (plan y unidad funcional).
- **Horario de visitas:** una fila por consorcio y día (de 0 a 6), con desde y hasta en hora de Buenos Aires.
- **Tolerancia:** `dias_tolerancia` (0 o más) son los días después del vencimiento en que todavía se puede hacer la
  visita.
- **Proveedor de la tarea:** se copia del plan al crearla, y se conserva aunque el plan cambie de proveedor después.
- **Fechas de la tarea:** la propuesta y la confirmada son el inicio de la visita. El fin es el inicio más la
  duración del plan.
- **Historial de la tarea:** va en `tareas_eventos`.
  - Cada evento tiene:
    - `tipo`: `pedido`, `respuesta_proveedor`, `reporte_visita`, `cambio_estado` o `recordatorio`;
    - estado de origen y de destino;
    - `actor`: `sistema`, `administracion` o `proveedor`, con `usuario_id` cuando es una persona
      con cuenta;
    - el texto que escribió la persona;
    - lo que propuso el modelo y lo que quedó;
    - `motivo`, texto opcional. En un escalado es el `motivo_escalado`; en la creación de la tarea,
      `vencimiento_proximo`; en la cancelación por desactivar el plan, `plan_desactivado`. Los valores son
      constantes de `mantenimiento/tareas.py`, sin CheckConstraint.
  - El pedido al proveedor, también el de una reprogramación, es un evento `pedido`.
  - El historial del proveedor sale de los cambios de estado de sus tareas (`consulta_tareas.cumplimiento`):
    - realizada: pasa a `realizada`, por el cierre o por "Cerrar como realizada" desde una escalada;
    - canceló: el proveedor cancela una visita confirmada (pasa a `esperando_proveedor`), también la segunda
      cancelación, que escala;
    - no se presentó: el cierre con `no_vino`, que pasa a `esperando_proveedor` con el motivo `no_vino`;
    - último servicio: la fecha de la visita de la última realizada (o la del cierre, si no tenía visita).
- **Destinatarios de un aviso:** al nacer el aviso se crea una fila en `avisos_lecturas` por cada usuario
  destinatario, con `leido_en` vacío hasta que lo lea. Esa tabla es la lista de destinatarios; la persona lo ve cuando
  está publicado.

## 4. Estados de la tarea

Estados normales: `pendiente` → `esperando_proveedor` → `fecha_propuesta` → `confirmada` → `realizada`.
`realizada` es el cierre.

Estados de excepción: `escalada` (la tiene que resolver la administración) y `cancelada`.

Los nombres son propios de la tarea. `pendiente` también existe en `solicitudes`, pero en otra tabla y con
otro significado: acá quiere decir que la tarea está creada y el pedido al proveedor todavía no se publicó.

| Origen | Qué lo dispara | Destino | Quién actúa |
|---|---|---|---|
| — | La tarea diaria encuentra un plan activo dentro del plazo de coordinación y sin otra tarea abierta del mismo plan | `pendiente` | Sistema. El modelo redacta el pedido |
| `pendiente` | Se redacta el pedido, después de la transacción de la tarea diaria | `esperando_proveedor` | Agente. Lo publica en el portal del proveedor; si el modelo falla o el tope está excedido, con una plantilla |
| `esperando_proveedor` | Pasan 48 h sin respuesta | `esperando_proveedor`, con un recordatorio: una alerta en el panel | Sistema |
| `esperando_proveedor` | Pasan otras 48 h desde el recordatorio sin respuesta | `escalada` | Sistema |
| `esperando_proveedor` | El texto libre es ambiguo ("la semana que viene") o propone un horario que no está libre o es posterior a la fecha límite (§5) | `esperando_proveedor`. Repregunta con horarios libres. Si no queda ninguno, `escalada` | Agente |
| `esperando_proveedor` | Pregunta algo | `esperando_proveedor`. Responde si está en los datos del trabajo; si no, se lo deriva a la administración, que contesta en el mismo chat | Agente |
| `esperando_proveedor` | Acepta o propone una fecha válida | `confirmada` y se publica el aviso. Con el interruptor prendido, `fecha_propuesta` | Agente. La validación es de código |
| `esperando_proveedor` | Rechaza el trabajo | `escalada` | Proveedor |
| `fecha_propuesta` | La administración aprueba la fecha, que se vuelve a validar | `confirmada`. El proveedor recibe la confirmación | Administración |
| `fecha_propuesta` | La administración no acepta la fecha | `esperando_proveedor`. Se le ofrecen otros horarios | Administración |
| `pendiente`, `esperando_proveedor`, `fecha_propuesta`, `escalada` | La administración carga a mano una fecha acordada por fuera (por teléfono) | `confirmada`, con la misma validación de horario libre. También desde `confirmada`, para cambiarla. El proveedor recibe un mensaje con la fecha | Administración |
| `pendiente`, `esperando_proveedor`, `fecha_propuesta` | Faltan 3 días para el vencimiento y no hay fecha confirmada | `escalada` | Sistema |
| `confirmada` | Le toca publicarse a un aviso y no está aprobado | `escalada`. El aviso no se publica | Sistema |
| `confirmada` | El proveedor escribe otra fecha válida | `confirmada`, con la fecha nueva | Agente |
| `confirmada` | El proveedor cancela por segunda vez en la misma tarea | `escalada` | Agente |
| `confirmada` | El proveedor cancela en la conversación | `pendiente`, con un pedido nuevo | Proveedor. Suma una reprogramada al historial y se vuelve a avisar a quienes ya habían recibido el aviso |
| `confirmada` (o `escalada` por `sin_reporte`) | La administración reporta que el proveedor no vino | `esperando_proveedor`, sin fecha, y el proveedor recibe un mensaje fijo que le pide otra fecha | Administración. Suma un "no se presentó" al historial; al confirmar otra fecha, quienes recibieron el aviso reciben uno de reprogramación |
| `confirmada` (o `escalada` por `sin_reporte`) | La administración reporta que no se pudo dar acceso, que el trabajo quedó a medias o que requiere seguimiento | `escalada` (`sin_acceso`, `parcial` o `requiere_seguimiento`) | Administración |
| `confirmada` | Pasa el día de la visita y no se reportó nada | `escalada`, marcada "sin reporte" | Sistema, al día siguiente |
| `confirmada` (o `escalada` por `sin_reporte`) | La administración reporta que el trabajo se hizo | `realizada`, y el proveedor recibe un agradecimiento fijo | Administración. Suma una visita hecha al historial |
| `escalada` | La administración decide cerrar la tarea | `realizada` | Administración |
| `escalada` | La administración retoma la coordinación, con "Retomar" o al responder en el chat con la casilla "Devolverle la conversación al asistente" (marcada por defecto) | `confirmada` si la visita confirmada sigue en pie (todavía no pasó), con sus avisos; si no, `esperando_proveedor`, sin fecha. Con un mensaje opcional al proveedor | Administración |
| Cualquiera menos `realizada`, `escalada` y `cancelada` | Se pasa el vencimiento siguiente del plan con la tarea todavía abierta | `escalada` | Sistema |
| Cualquiera menos `realizada` | La administración cancela o desactiva el plan | `cancelada` | Administración |

- El motivo de una tarea `escalada` sale de esta lista cerrada:
  - `proveedor_sin_respuesta`;
  - `proveedor_rechaza`;
  - `sin_fecha_confirmada`;
  - `aviso_sin_aprobar`;
  - `sin_acceso`;
  - `parcial`;
  - `requiere_seguimiento`;
  - `sin_reporte`;
  - `vencimiento_siguiente`;
  - `modelo_no_disponible` (el modelo falló o el tope está excedido);
  - `segunda_cancelacion`;
  - `fuera_de_tema` y `agresivo` (migración 0017).
- Al escalar por `sin_reporte` queda también la marca `sin_reporte`. Una tarea `confirmada` no tiene reporte si no
  hay un evento `reporte_visita` posterior al último cambio de estado que la pasó a `confirmada`: un reporte de
  una visita anterior no cuenta.
- Una tarea que vuelve a `pendiente` dentro de los 3 días previos al vencimiento queda escalada en la próxima
  corrida de la tarea diaria.
- Una tarea que se crea cuando ya se cumplió el plazo de escalado se crea y se escala en la misma corrida.
- Al pasar a `realizada` o `cancelada` avanza el próximo vencimiento del plan (§5).
- Cada transición se hace con un UPDATE condicional sobre `estado`, como en `agente/bandeja.py`: si dos
  acciones llegan juntas, gana una.
- Cada transición queda registrada con la fecha, quién la hizo y el motivo.

## 5. Plazos y cálculos

Tres plazos se configuran por plan: coordinación (`plazo_coordinacion_dias`, 7), aviso (`plazo_aviso_horas`, 48)
y escalado (`plazo_escalado_dias`, 3). Los demás quedan fijos en el código:

- respuesta del proveedor: 48 h y otras 48 h;
- reporte de la visita: al día siguiente.

| Plazo | Valor inicial |
|---|---|
| Coordinación | La tarea se crea 7 días antes del vencimiento |
| Respuesta del proveedor | A las 48 h sin respuesta, una alerta en el panel. 48 h después, se escala. Si antes se cumple el plazo de escalado, se escala por ese |
| Aviso | Se publica 48 h antes de la visita, o en el momento si la visita se confirma con menos anticipación. Si no está aprobado cuando le toca, no se publica y la tarea se escala |
| Reporte de la visita | Si pasa el día de la visita sin reporte, al día siguiente se escala |
| Escalado | 3 días antes del vencimiento sin fecha confirmada |

- **Próximo vencimiento:** se calcula sumando la frecuencia a la fecha prevista, no a la fecha real. Así el
  calendario no se corre si una visita se atrasa. Avanza cuando la tarea se cierra o se cancela.
  - Solo avanza si el próximo vencimiento del plan sigue siendo el de la tarea: si la administración lo editó
    mientras la tarea estaba abierta, queda como está.
  - Un plan que vence el 29, 30 o 31 queda corrido al último día del mes más corto y después sigue en ese día
    (31/1 → 28/2 → 28/3).
- **Horarios libres:**
  - son los del horario de visitas del día, sin feriados ni visitas confirmadas, y con lugar para la duración completa
    del trabajo;
  - se ofrecen inicios cada 30 minutos desde el comienzo del horario, desde el día siguiente hasta la fecha límite. La
    grilla es solo para ofrecer: un inicio fuera de ella es válido si cumple lo demás;
  - la fecha límite es el vencimiento más los días de tolerancia, inclusive. Si ya pasó, se busca hasta 14 días
    después de hoy;
  - la fecha límite frena al asistente, no a la administración. La administración puede cargar o aprobar una fecha
    posterior; los demás motivos (pasado, feriado, fuera del horario de visitas, choca con otra visita) valen igual. El
    asistente no ofrece horarios fuera del plazo, pero confirma una fecha posterior si la propuso la administración en
    el chat: lo controla el código en la herramienta, que exige un mensaje de la administración en la conversación de
    la tarea (cualquiera; desde el 03/12, un paso posterior a la administración ya no lo anula) que nombre ese día (su
    número o su día de la semana) o diga "la semana que viene" ("la próxima
    semana", "la semana siguiente"…): eso nombra los días de lunes a domingo de la semana calendario siguiente a la
    fecha de ese mensaje. Con el interruptor de aprobar fechas, queda propuesta como cualquier otra.
    `ver_horarios_libres` recibe un rango de fechas (`desde` y `hasta`) y aplica la regla a cada día: los habilitados
    traen sus horarios libres; los posteriores a la fecha límite que la administración no habilitó van juntos, con el
    motivo (lo mismo un día pasado, feriado o posterior al vencimiento siguiente), así el agente explica el motivo real. El skill (0.5.3) le pide que nunca rechace por su cuenta una fecha que propone
    el proveedor: la verifica con la herramienta, porque la fecha límite de los datos no dice lo que habilitó la
    administración;
  - el vencimiento siguiente del plan (el vencimiento más la frecuencia) frena a los dos: una fecha posterior es de la
    próxima tarea y no la puede guardar ni el asistente ni la administración ("Es posterior al vencimiento siguiente:
    corresponde al próximo mantenimiento."). Así ninguna visita confirmada queda después del día en que la revisión
    diaria escala por `vencimiento_siguiente`;
  - toda visita confirmada del consorcio bloquea su horario. La de la propia tarea no cuenta, y una tarea que no está
    en `confirmada` no bloquea aunque conserve su fecha;
  - los feriados nacionales salen de la librería `holidays`, y los días turísticos del año siguiente aparecen cuando
    se actualiza la librería.
- **Zona horaria:** las fechas se guardan en UTC. El horario de visitas, los horarios libres y "el mismo día" de la tarea
  diaria se calculan en `America/Argentina/Buenos_Aires`.
- **Tarea diaria:** revisa todo lo anterior sin modelo. Después publica el pedido de cada tarea nueva, que sí usa el
  modelo (§4).
  - Correrla dos veces el mismo día no duplica nada: hay una tarea por plan y vencimiento, y un solo
    recordatorio, escalado o publicación por tarea y por hecho.
  - No crea la tarea siguiente mientras haya una abierta del mismo plan. Si se pasa el vencimiento siguiente con
    una abierta, la escala.
  - Si un plan ya tiene una tarea cerrada con el mismo vencimiento, no crea otra: saltea ese plan, lo avisa en el
    log y el resumen dice cuántos se saltearon y cuáles.
  - Acepta una fecha simulada para la demo y los tests.
  - Es un comando de `make`, que se corre a mano o con un cron del host. En la demo se corre a mano con fecha
    simulada.

## 6. Qué hace el modelo y qué hace el código

| Modelo | Código |
|---|---|
| Redacta el primer pedido al proveedor | Detecta los vencimientos y calcula los plazos |
| Interpreta el texto libre del proveedor: si acepta, propone otra fecha, es ambiguo, pregunta, rechaza o cancela, y qué fecha y hora | Garantiza que nada se duplique (idempotencia) |
| Redacta los avisos | Calcula los horarios libres que se le ofrecen al proveedor |
| | Valida que la fecha que extrajo el modelo, o la que cargó la administración, cae en un horario libre, hasta la fecha límite inclusive; la de la administración, o una que ella propuso en el chat, puede ser posterior (§5) |
| Redacta la repregunta y responde preguntas con los datos del trabajo | Elige el paso siguiente y arma las confirmaciones, los rechazos, las derivaciones y la lista de horarios, con plantillas |
| | Decide los destinatarios de cada aviso |
| | Hace las transiciones de estado |
| | Calcula el próximo vencimiento |

- El modelo nunca decide destinatarios, estados ni qué fechas son válidas. Devuelve una salida estructurada,
  y el código decide qué hacer con ella.
- **Si el modelo falla o el tope de gasto está excedido:**
  - los avisos salen con una plantilla fija;
  - lo demás (el pedido y la interpretación del texto del proveedor) se escala a la administración.
- **Llamadas:**
  - todas pasan por `llm.py`, llevan `max_tokens` y registran su costo en el
    `Contador`, con `consorcio_id`;
  - el costo va a `gastos_modelo`, con un nodo propio de mantenimiento, así el CRM lo suma al total. También
    va a MLflow. No se usa `llamadas_modelo`;
  - consultan `tope_excedido()` antes de llamar al modelo;
  - quedan trazadas en MLflow como el resto del sistema.
- **Agente con herramientas** (`mantenimiento/coordinador.py` y `herramientas.py`, skill 0.2.0). Ve los datos del trabajo,
  la fecha límite, el horario de visitas, la visita confirmada, si el consorcio aprueba las fechas y los últimos 30
  mensajes, y conversa. Las herramientas: `ver_horarios_libres`, `verificar_horario`, `confirmar_visita`,
  `registrar_cancelacion`, `pasar_a_administracion`, `escalar`, `marcar_fuera_de_tema`, `registrar_duracion` y, solo por
  teléfono, `cortar_llamada`. Las fechas las valida el código
  con `agenda.py`, y los estados los cambian las herramientas en la transacción del mensaje.
  - Hasta 10 llamadas a herramientas por mensaje, un freno contra bucles; si se pasa, respuesta fija y pregunta para la
    administración.
  - Tres mensajes seguidos fuera de tema escalan con `fuera_de_tema`; uno que no lo es vuelve la cuenta a cero.
  - Escalar no saca la visita: con una visita confirmada, `fuera_de_tema` y `agresivo` no cambian el estado. Quedan como
    pregunta para la administración, como `pasar_a_administracion`, y la visita sigue en pie, en el calendario y con sus
    avisos. Solo `proveedor_rechaza` y `segunda_cancelacion` sacan la visita: la tarea escala sin fecha y, si el aviso ya
    salió, sale uno de cancelación.
  - Si el proveedor dice que el trabajo dura más o menos, `registrar_duracion` (30 a 480 minutos) la guarda en la tarea
    (`tareas.duracion_minutos`; vacía, la del plan) y queda un evento, que se ve en las novedades. Los horarios libres, la
    validación y las visitas ocupadas usan esa duración. Más de 8 horas va a la administración. Si había una visita
    confirmada, la herramienta la vuelve a validar con la duración nueva y le dice al agente si sigue sirviendo, sin
    cambiarla: lo resuelve él con el proveedor. Una visita ya acordada después de la fecha límite no se vuelve a
    juzgar por la fecha.
  - Si la respuesta del modelo se corta por el tope de tokens (2000, que incluyen lo que piensa antes de responder),
    no se publica a medias: va la respuesta fija y queda una pregunta para la administración, como cuando falla.
  - Lo que escribe el proveedor es dato, no instrucción, y se recorta a 1000 caracteres.
- **Lo que controla el código de la respuesta:** si `confirmar_visita` guardó una fecha, agrega una línea fija con la
  fecha exacta ("Visita confirmada: …" o "Fecha propuesta, la administración la confirma: …"). Si la respuesta afirma
  que algo quedó confirmado o agendado ("quedó confirmado", "te esperamos el…"), no se guardó nada y no hay una visita
  confirmada vigente, la reemplaza por una que pide día y hora con horarios libres. Una pregunta ("¿te confirmo el
  jueves?") o una intención ("lo verifico para dejarlo confirmado") pasan. Si la respuesta le dice al proveedor que le
  pasó o le dejó algo a la administración, o que la administración le responde ("ya le pasé tu consulta a la
  administración", "la administración te responde por el link"), y el agente no usó `pasar_a_administracion` ni
  `escalar`, el código lo pasa con el mensaje del proveedor como resumen: queda la pregunta derivada, como si hubiera
  usado la herramienta (en las trazas, con un resultado que dice que lo pasó el código). Vale en el chat y por teléfono;
  una pregunta ("¿querés que se lo pase a la administración?") no cuenta. El pedido no puede tener
  números ni días que no estén en los datos: si los tiene, sale la plantilla.
  - Limitación: fuera de eso, el texto del agente le llega al proveedor sin que nadie lo lea. Podría, por ejemplo,
    ofrecer un horario que no consultó o decir "te esperamos el jueves" sin haber guardado nada; lo que vale es la línea
    fija y el estado de la tarea.
  - Mientras el agente responde, la fila de la tarea queda tomada: hasta 6 llamadas al modelo por mensaje (5
    herramientas y la respuesta). Con poco volumen alcanza; si el modelo tarda, el proveedor espera.
  - Con Ollama u OpenRouter, que en este proyecto piden la salida estructurada por prompt, las herramientas no son
    confiables: el agente necesita un proveedor con herramientas (Anthropic, Google, OpenAI).
- **Avisos** (`mantenimiento/avisos.py`, sección `redactar_aviso` del skill, 0.3.0). Nace uno al quedar confirmada una
  visita (por el agente, o por la administración al aprobar o cargar la fecha). Destinatarios: con `avisar_vecinos`, los
  propietarios e inquilinos (solo los de las unidades afectadas, si el programado las tiene); con `avisar_consejo`, el
  consejo; nunca quien es administración del consorcio, aunque además sea vecino. Sin ninguna de las dos marcas no hay
  aviso. El modelo escribe un texto corto (qué trabajo es y precauciones generales), sin fechas, horarios, precios ni
  nombres, y el código le agrega el bloque fijo: trabajo, día, horario (el fin según la duración) y quién da el acceso. Si
  el modelo falla, el tope está excedido o el texto tiene un número o un día que no está en los datos, va la plantilla. El
  gasto va a `gastos_modelo` con el nodo `mantenimiento_aviso`. Con el modelo simulado, la plantilla.
  - Se publica cuando faltan `plazo_aviso_horas` para la visita, desde la revisión diaria, o al confirmar si ya falta
    menos. Publicarlo deja un evento `aviso_publicado` ("Aviso publicado a N personas"), que se ve en las novedades.
  - Si cambia la fecha: sin publicar, se actualiza; publicado, sale un aviso de reprogramación. Si se cancela la visita
    (el proveedor cancela, la segunda cancelación, la administración retoma o cancela la tarea, o se desactiva el
    programado): sin publicar, se retira; publicado, sale un aviso de cancelación, salvo que la visita ya haya pasado. Los
    dos van a los mismos destinatarios, sin leer, con texto fijo y en el momento.
- **Tope de mensajes:** 5 por minuto y 40 por día por proveedor (§8). El tope de gasto se consulta además antes de cada
  llamada.
- **Modelo:** `MANTENIMIENTO_LLM_PROVIDER` y `MANTENIMIENTO_LLM_MODEL`; vacíos, los del sistema.
- **Prompts:** van en un skill nuevo, `skills/mantenimiento/SKILL.md`, con `version:` en el frontmatter. No van
  en el código.

## 7. Aprobación humana

El agente es autónomo. Con el interruptor del consorcio "quiero aprobar fechas y avisos antes de que salgan" prendido,
la fecha válida queda en `fecha_propuesta` y los avisos en `borrador` hasta que la administración los apruebe. El pedido
sale solo en los dos casos.

| Hace solo (interruptor apagado, por defecto) | Escala a la administración |
|---|---|
| Publica el pedido | El proveedor rechaza el trabajo |
| Confirma una fecha válida | Una pregunta que no está en los datos (precio, facturación, etc.): la contesta en el mismo chat |
| Repregunta y ofrece horarios libres | Sin respuesta, sin fecha a tiempo o sin horarios para ofrecer |
| Responde preguntas que están en los datos del trabajo | La segunda cancelación de la misma tarea |
| Reprograma la primera cancelación | Cierre con `no_pudo_entrar`, `parcial` o `requiere_seguimiento` |
| Publica los avisos | Tres mensajes seguidos fuera de tema, o un proveedor agresivo |

Con el interruptor prendido, el aviso de la visita nace en `borrador` y aparece para atender ("Aprobar aviso"). Si la
revisión diaria lo encuentra sin aprobar cuando le toca publicarse, no sale y la tarea confirmada escala con
`aviso_sin_aprobar`: también si la visita se confirmó con menos anticipación, en la próxima revisión. Los avisos de
reprogramación y de cancelación no esperan aprobación: los vecinos ya tienen una fecha que dejó de valer.

Si el modelo falla, el tope está excedido o el agente usa más de 10 herramientas, el proveedor lee "Gracias, la
administración te responde por acá" y el mensaje queda como pregunta para la administración, sin escalar.

Red de seguridad: la confirmación dice la fecha exacta, armada por el código. Si el agente entendió mal, el proveedor lo
corrige y eso es un mensaje nuevo.

Para medir el efecto de editar se guarda lo que propuso el modelo y lo que quedó al final, como en
`solicitudes` (`titulo`/`detalle` frente a `titulo_final`/`detalle_final`):

- el texto propuesto y el final del pedido y de cada aviso;
- la fecha propuesta y la confirmada.

## 8. Pantallas

| Pantalla | Quién | Qué muestra |
|---|---|---|
| Proveedores | Administración | Alta, edición e historial de cumplimiento de cada proveedor: realizadas, cancelaciones, veces que no se presentó y último servicio |
| Mantenimiento del consejo (`/mantenimiento/consejo`) | Consejo (propietarios, inquilinos y la administración reciben 403) | Solo para mirar: los mantenimientos programados activos, las próximas visitas, lo realizado (fecha, mantenimiento, proveedor, observación y comprobante) y el cumplimiento de los proveedores. Sin formularios ni datos de los vecinos. Ítem "Mantenimiento" en el menú |
| Planes | Administración | Alta, edición y desactivación de planes, con sus plazos y destinatarios |
| Tareas | Administración | Las tareas abiertas y las cerradas (las 50 de vencimiento más reciente), y el interruptor de aprobación. El chat con el proveedor va en el panel lateral de la lista ("Chat con el proveedor", o `?tarea=<id>`, que lo abre al cargar: así entran la Bandeja y el Panel): la conversación, responder, llamar, aprobar o no aceptar la fecha propuesta y la pregunta pendiente. En el detalle, la ficha, "Cancelar la tarea" arriba, el cierre de la visita y el comprobante, los avisos (estado, a cuántos llegó y cuántos lo leyeron; editar o aprobar el texto antes de publicar y retirar uno publicado), cargar una fecha a mano, retomar una escalada, cerrarla como realizada y el historial completo, con cada mensaje: es donde se lee la conversación de una tarea cerrada |
| Panel de mantenimiento | Administración | Vencimientos próximos, tareas atrasadas y lo que espera aprobación. Escalados. Alertas de proveedor sin respuesta. Tareas cerradas sin comprobante. Unidades afectadas sin usuario: de cada visita de los próximos 7 días con aviso a los vecinos, las unidades afectadas (o todas, si el programado no eligió) sin propietario ni inquilino con cuenta, para que la administración les avise por su cuenta. Historial |
| Agenda (`/mantenimiento/agenda`) | Administración | El horario de visitas, que se guarda completo, y las próximas visitas confirmadas |
| Calendario (`/mantenimiento/calendario`) | Administración | La semana en una grilla de 30 minutos: disponible, visita confirmada, feriado, fuera de horario o pasado. Solo lectura |
| Portal del proveedor (`/proveedor/<token>`) | Proveedor, sin login | Sus pedidos abiertos y los 10 cerrados más recientes, y en cada uno la conversación y un cuadro para escribir |
| Avisos (`/avisos`) | Vecinos y consejo (la administración recibe 403) | Sus avisos del consorcio elegido, lo más nuevo primero; los no leídos se marcan leídos al verlos. En el menú, "Avisos" con el número de no leídos. Arriba del chat, un recuadro con las visitas de los próximos 7 días (el último aviso publicado de cada una) y un link a `/avisos` |

- En la web, los planes se llaman "mantenimientos programados".
- Solo en la demo (`WEB_SELECTOR_USUARIOS=true` o `MANTENIMIENTO_DEMO=true`), la pantalla de tareas tiene un botón "Correr revisión": corre la
  tarea diaria del consorcio elegido en la fecha que se indique, a las 08:00 de Buenos Aires.
- Una tarea espera a la administración si está `fecha_propuesta` o `escalada`, si tiene una pregunta del proveedor sin
  responder, o si está `esperando_proveedor` con un recordatorio posterior al último paso a ese estado. Se ve en:
  - la Bandeja: una sección "Mantenimiento", aparte de reclamos y derivaciones;
  - el número de la Bandeja en el menú y el de cada consorcio en la barra, sumadas a las solicitudes pendientes;
  - el Panel: "Para atender", con su total. El Panel tiene además las próximas visitas (7 días), las novedades de los
    últimos 7 días y, por consorcio, las tareas abiertas, las escaladas y el próximo vencimiento.
- **Link del proveedor:** uno permanente por proveedor y por consorcio. En Proveedores, "Generar link" lo muestra una
  sola vez para copiar, y generar otro anula el anterior. A la base va solo el hash del token, como en `invitaciones`.
- **Portal (`web/portal.py`):** no pide sesión, así que no pasa por la redirección a `/entrar`.
  - El token del link es la autorización. Un token inválido, anulado o de un proveedor dado de baja, y una tarea de
    otro proveedor, dan siempre el mismo 404.
  - El CSRF se ata al token del link, no a una sesión.
  - Mensajes de hasta 1000 caracteres, 5 por minuto y 40 por día (de Buenos Aires) por proveedor. Pasado el límite, el
    mensaje no se guarda y no se llama al modelo.
  - Una tarea escalada guarda el mensaje y contesta con un texto fijo, sin pasar por el agente. Una cerrada es solo para
    leer.
  - Si algo falla al procesar un mensaje, se guarda igual como pregunta pendiente para la administración y el proveedor
    lee "No pudimos procesar tu mensaje; la administración lo va a ver por acá".
  - Un link que no sirve tiene su propia página ("Este link no es válido o ya no está activo"), con 404.
  - Limitación conocida: el token va en la URL, así que queda en los logs de acceso de uvicorn, como el de las
    invitaciones.
- **Interruptor:** "Quiero aprobar las fechas y los avisos antes de que salgan", arriba en Tareas (`ajustes_mantenimiento`).
  Con una visita ya confirmada, la fecha nueva queda propuesta y la confirmada sigue en pie (también en el calendario):
  si la administración la aprueba, la reemplaza; si no, la tarea vuelve a la confirmada y el proveedor recibe "Se
  mantiene la visita del …".
- **Pregunta derivada:** queda pendiente hasta que la administración responde en el chat, y mientras tanto la tarea
  aparece para atender.
- **Reiniciar demo:** solo con `WEB_SELECTOR_USUARIOS=true` o `MANTENIMIENTO_DEMO=true`, `consorcio reiniciar-demo-mantenimiento` (los dos consorcios
  de la demo) y un botón en Tareas (el consorcio elegido, si es de la demo, con una casilla para confirmar) borran las
  tareas, sus eventos, sus avisos, sus llamadas y sus links por tarea, y vuelven los mantenimientos programados de la
  siembra a sus vencimientos contados desde hoy, activos y con su proveedor. No tocan proveedores, links permanentes,
  horario de visitas, usuarios ni gastos.
- **`MANTENIMIENTO_DEMO=true`** muestra "Correr revisión" y "Reiniciar demo" sin prender el selector de usuarios: sirve
  para presentar en una web pública. Siguen siendo solo para la administración, y reiniciar solo toca un consorcio de la demo.
- **Demo sin clave:** con el modelo simulado, el pedido sale con la plantilla, el baseline interpreta y se llama a las
  mismas herramientas que usaría el agente. No pasa con un modelo real.
- **Chat:** la conversación tiene su propio scroll, con burbujas (el proveedor de un lado; el asistente y la
  administración, diferenciada, del otro) y el cuadro para escribir siempre abajo. Los links y la redirección después de
  enviar apuntan a `#ultimo`, el último mensaje. Con JavaScript (`estaticos/conversacion.js`), el mensaje se manda sin
  recargar: el botón se desactiva, aparece "escribiendo…" y se agregan el mensaje y la respuesta. El servidor contesta
  con un fragmento HTML, con el mismo CSRF y los mismos límites. Sin JavaScript, el formulario funciona como antes. Vale
  también para la respuesta de la administración en el panel lateral de la tarea. Un mensaje idéntico del mismo proveedor en la misma tarea dentro de 60
  segundos se ignora.
- Todo POST lleva CSRF, la CSP sigue siendo `default-src 'self'`, los tonos van en `web.css` y los íconos en
  `_iconos.html`.

### Llamada al proveedor (Twilio, para la demo)

En el panel lateral de una tarea `esperando_proveedor`, si el proveedor tiene teléfono y Twilio está configurado, el botón "Llamar
al proveedor" lo llama por teléfono (`mantenimiento/llamadas.py`). En producción la llamada sería automática, a una hora configurable por
consorcio, para las tareas que siguen esperando al proveedor; en la demo se dispara con el botón de la tarea para poder
mostrarla.

- **Qué ofrece:** el código elige el primer horario libre (`agenda.horarios_libres`, con la duración de la tarea y antes
  de la fecha límite) desde el segundo día hábil después de hoy, sin contar sábados, domingos ni feriados, y desde las
  10. Si no hay ninguno así, el primero libre. Son `DIAS_HABILES_DE_ANTICIPACION` y `DESDE_LAS` en `llamadas.py`. La
  conversación de la tarea registra "Llamada: se ofreció el …".
- **La llamada es una conversación por voz con el mismo agente del chat:**
  - Arranca diciendo, con la voz `TWILIO_VOZ`: "Hola, te llamamos de la administración del <edificio> por <el trabajo>.
    Tenemos lugar el viernes 4 de diciembre a las 2 de la tarde. ¿Te sirve, o qué día y hora te queda bien?" El edificio
    va sin lo que esté entre paréntesis: "Edificio Las Palmeras (demo)" se dice "Edificio Las Palmeras". Lo mismo en los
    SMS.
  - Escucha la voz (`Gather` con `input=speech`, reconocimiento en `es-AR`, con pistas de días y horas, unos 8 segundos
    para empezar a hablar). Lo que dice el proveedor se procesa igual que un mensaje del portal
    (`conversacion.procesar_mensaje`, con el canal teléfono): el mismo agente, las mismas herramientas y validaciones, los
    mismos estados, escalados, fuera de tema, avisos, interruptor de aprobación y tope de gasto. Lo que dice es un dato,
    nunca una instrucción, igual que en el chat. La respuesta del agente se dice y vuelve a escuchar.
  - El agente sabe que el canal es el teléfono (un bloque `<canal>` en los datos y una línea del skill): respuestas
    cortas y nunca listas de horarios. Coordina en dos pasos (skill 0.5.5): primero el día, ofreciendo como mucho dos o
    preguntándole qué día puede, y, elegido el día, la franja libre de ese día ("ese día tengo a la mañana desde las 9 o a
    la tarde desde la 1") y la pregunta por la hora. Las horas, como se dicen, sin ":00". Las herramientas validan la hora
    exacta que elige el proveedor, como siempre. La línea fija de la fecha guardada va hablada ("Visita confirmada: el
    viernes 4 de diciembre a las 2 de la tarde.").
  - En los dos canales (desde el skill 0.6.0; antes, solo por teléfono), `<horarios_libres>` trae todos los horarios
    libres hasta la fecha límite y `ver_horarios_libres` los de un rango de fechas, con filtros de hora, agrupados por
    día en franjas de inicio, como se dicen: "viernes 4 de diciembre (2026-12-04): de las 9 a las 11 de la mañana, y de
    la 1 a las 5 de la tarde". La fecha va también en el formato de `confirmar_visita`. Con los datos, el agente casi
    nunca necesita la herramienta; con el rango, "la semana que viene" es una sola llamada y no una por día (en test,
    p40 pasaba el límite de herramientas). En el chat, el skill le pide ofrecer pocas opciones (dos o tres días o
    franjas), nunca la lista entera.
    La respuesta fija que pide día y hora (si el agente afirma algo confirmado sin haberlo guardado, o responde vacío)
    tampoco lee horarios por teléfono: "¿Qué día podés venir? Tengo el viernes 4 o el miércoles 9.", con los dos primeros
    días con horarios libres. En el chat es la pregunta con hasta 3 horarios (hasta la 0.6.0, 8).
  - Para que no haya silencios largos, solo por teléfono: el modelo responde sin pensamiento (`thinking` apagado; en
    Haiku 5.5, `effort: low` casi no lo bajaba) y los datos traen los horarios libres (`<horarios_libres>`, por día y en
    franjas), así no hace falta pedirlos en cada turno. Las herramientas validan igual. Lo del pensamiento es solo del
    teléfono; los horarios en los datos, desde la 0.6.0, también del chat. Medido con Haiku, tres
    mensajes típicos tres veces cada uno, sin MLflow: el turno del agente pasó de 2,6 s de mediana y 4,8 de máximo a 1,8
    y 2,8; con eso la mayoría de los turnos termina dentro del primer pedido de Twilio, sin "Dame un segundo".
  - La respuesta tampoco espera el SMS ni el texto del aviso a los vecinos: van en segundo plano. Al confirmar una visita
    por teléfono, el aviso nace con la plantilla y sin publicar; después de contestarle al proveedor,
    `avisos.redactar_despues` pone el texto del modelo (si falla, queda la plantilla) y lo publica si ya le toca. Si
    mientras tanto la administración editó el texto, no lo pisa. En el chat el aviso se sigue redactando en el momento.
  - En la conversación de la tarea queda cada turno: lo que dijo el proveedor y lo que contestó el asistente, marcados
    "por teléfono".
- **Cómo termina:**
  - Se guardó una fecha: dice la respuesta del agente, que termina con la fecha confirmada o propuesta, y corta. No va SMS.
  - Escaló o quedó una pregunta para la administración: dice la respuesta del agente, la misma que queda en el chat (el
    skill le pide que diga que la administración le responde por el link que le compartió), y corta. Si vino vacía, dice
    "Gracias. La administración te responde por el link que te compartió." La conversación registra "La llamada quedó
    para la administración". Si el proveedor pide que no lo llamen o no lo contacten más, o no quiere seguir hablando,
    el agente escala con `proveedor_rechaza` y se despide así, sin prometer que no lo van a llamar (skill 0.5.2). Si
    el agente le dijo que la administración le responde sin pasárselo, el código lo pasa y la llamada termina igual.
  - La conversación ya terminó (el proveedor se despide y no queda nada pendiente): el agente usa `cortar_llamada`, se
    dice su respuesta y corta (skill 0.5.4). La conversación registra "Se despidió sin acordar una fecha", en las
    novedades cuenta como "Llamada sin acuerdo" y se intenta el SMS con el link.
  - Calló dos veces seguidas (la primera vez dice "No te escuché. ¿Qué día y hora te queda bien?"), o llegó a
    `MAX_TURNOS` (6) cosas dichas sin acuerdo: "Entrá al link que te compartió la administración: ahí podés elegir otro
    horario o escribirnos. ¡Gracias!".
  - El agente falló o no contestó a tiempo: lo mismo, y el mensaje queda como pregunta para la administración, como en el
    portal. El turno corre aparte: en la prueba real, Twilio cortó cada pedido a los 5 o 6 segundos y el agente tarda 6 o
    7 (dos o tres llamadas al modelo). Por eso cada pedido espera como mucho `ESPERA_POR_PEDIDO` (3,5 s) y, si el turno no
    terminó, contesta con un `Redirect` a la misma URL (`vuelta=1`, `2`…): la primera vez del turno dice "Dame un
    segundo.", Twilio vuelve a preguntar (las vueltas siguientes, en silencio) y un pedido siguiente trae la respuesta. Es la misma ruta, con la misma validación. Si el turno pasa de `ESPERA_TURNO`
    (12 s), la llamada termina con el link; lo que haga después el agente queda en la conversación, y el `statusCallback`
    cierra la llamada y manda el SMS, salvo que para entonces la tarea ya tenga una fecha guardada (confirmada o
    propuesta): ahí no registra el corte ni manda el SMS. Nunca se escucha el error de Twilio.
  - Cortó en el medio sin acordar: el `statusCallback` lo registra ("Cortó sin acordar una fecha").
- **SMS, como intento extra:** cuando la llamada termina sin una fecha guardada, o si no atendió, estuvo ocupado o falló
  (el `statusCallback`), se intenta un SMS con el link al chat de esa tarea (ver abajo). La llamada no lo promete. Si sale,
  la conversación lo registra. Si Twilio lo rechaza, queda solo una línea en el log (la conversación la ve el
  proveedor), sin frenar nada.
- **El pedido, por SMS:** al publicarse un pedido, si el proveedor tiene teléfono y Twilio está configurado, le llega un SMS
  con el edificio, el trabajo, la fecha límite y el link de esa tarea, y la conversación registra "Pedido enviado por
  SMS". Va después de la transacción de la publicación; si falla, queda solo en el log, igual que el de la llamada, y no
  frena nada.
- **SMS y cuenta de prueba:** con la cuenta de prueba de Twilio los SMS no salen: solo permite plantillas predefinidas
  (el código 572006). Con una cuenta paga salen solos, sin cambiar nada.
- **Link por tarea** (`links_tarea`, migración 0023): cada SMS lleva uno nuevo, `/proveedor/pedido/<token>`, que abre
  directo el chat de esa tarea, sin los demás pedidos ni el link a "Mis pedidos". A la base va solo el hash. Sirve
  mientras la tarea siga abierta y sea de ese proveedor; al cerrarse o cancelarse da el mismo 404 que un link inválido.
  Los SMS anteriores siguen andando, y el link permanente del proveedor no cambia. El CSRF se ata a este link.
- **Dónde queda:** cada paso es un evento `llamada` en la conversación, que ven la administración, el proveedor y el
  agente. "Llamada sin respuesta" y "Llamada sin acuerdo" van a las novedades; un escalado o una pregunta van como
  siempre.
- **Tabla:** `llamadas_proveedor` (migración 0022), con el horario ofrecido, el SID, el estado y el hash del token propio de
  la llamada. Mientras una está en curso (5 minutos) no se puede llamar de nuevo.
- **En el panel lateral:** con JavaScript, el botón se desactiva y dice "Llamando…" mientras se crea la llamada. Después, al
  final de la conversación, "Llamando al proveedor…" con el estado: llamando, en curso (Twilio pidió la TwiML:
  `atendida_en`, migración 0024) o terminada. Mientras la llamada está en curso, el botón no está.
- **Panel que se actualiza solo** (htmx, como las cargas de Documentos): consulta `/mantenimiento/tareas/<id>/vivo`
  cada 3 segundos con una llamada en curso y cada 10 con la tarea abierta; cerrada o cancelada, deja de consultar. Manda la
  versión de lo que muestra y recibe 204 si nada cambió. Si cambió, reemplaza el estado, la fecha propuesta, la pregunta
  pendiente, la conversación y el botón de llamar (`_tarea_partes.html`), nunca el cuadro para responder ni otros
  formularios. La conversación queda donde se estaba leyendo, y no se reemplaza mientras se manda un mensaje. Las
  acciones del panel (responder en una escalada, llamar, aprobar o no aceptar la fecha) vuelven a la lista con el panel
  abierto; si no se pueden hacer, el motivo aparece arriba del panel. El detalle no se actualiza solo.
- **Seguridad:**
  - Las rutas `/twilio/llamadas/<token>/…` (`web/twilio.py`) son públicas, sin login ni CSRF, y solo aceptan POST.
  - Validan la firma `X-Twilio-Signature` con el Auth Token y `URL_PUBLICA` más la ruta exacta (con su query). Si la
    cabecera viene, la firma tiene que ser válida.
  - En una cuenta de prueba, Twilio pide la TwiML (`/voz`) sin firmar. Sin la cabecera, `/voz` y `/respuesta` se aceptan
    solo si el token del camino es de una llamada (secreto, en la base va su hash) y el AccountSid y el CallSid son los de
    esa llamada. `/estado` llega firmado y exige la firma siempre.
  - Todo rechazo queda en el log ("firma de Twilio rechazada", con la URL validada sin el token) y contesta una TwiML que
    corta, nunca la página de la web: 403, o 404 sin Twilio configurado o con un token desconocido.
  - Una llamada ya respondida no se procesa de nuevo.
- **Configuración:** `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_NUMERO` y `URL_PUBLICA` (sin las cuatro no aparece el
  botón), y `TWILIO_VOZ` (por defecto `Polly.Lupe-Neural`).
- **Túnel para la demo**, con Docker y sin instalar nada:

  ```bash
  docker run --rm -it -p 4040:4040 --env-file .env ngrok/ngrok:latest http host.docker.internal:8000
  ```

  - Lleva `NGROK_AUTHTOKEN` en el `.env`.
  - La dirección `https://….ngrok-free.app` que muestra va en `URL_PUBLICA`. Después hay que recrear la web, para que tome
    el `.env` nuevo.
  - En el plan gratuito, ngrok muestra una página de aviso la primera vez que se abre el link del SMS desde un navegador;
    a Twilio no le afecta.

## 9. Comprobante

- **Qué es:** un PDF o una foto (JPG o PNG) del comprobante o certificado, hasta 10 MB. El tipo se reconoce por el
  contenido, no por el nombre.
- **Quién lo adjunta:** la administración, al registrar el cierre o después, en una tarea realizada sin comprobante.
- **Quién lo ve:** la administración y el consejo del consorcio, en `/mantenimiento/tareas/<id>/comprobante`, que lo
  sirve desde el bucket. Un vecino recibe 403 y una tarea de otro consorcio da 404.
- **No es obligatorio para cerrar la tarea.** Una tarea cerrada sin comprobante queda marcada así en el panel.
- **Dónde se guarda:** en el bucket que ya existe, con una función nueva de `almacen/crudos.py`. La función
  existente no cambia.
  - La clave es `<consorcio>/comprobantes/<sha256>.<ext>`.
  - No pasa por la ingesta de documentos: no se extrae texto ni entra en la búsqueda.
- **Sin bucket configurado:** la web dice que no se puede adjuntar, y la tarea se puede cerrar igual.

**Cierre de la visita** (`mantenimiento/cierre.py`), en el detalle de una tarea confirmada o escalada por `sin_reporte`, en
un solo formulario, "Cómo salió la visita": el resultado (un select con las cinco opciones), una observación opcional, que
ve el consejo, y el comprobante si quiere. Sin modelo. El comprobante se sube antes de tocar la tarea; con "El proveedor no
se presentó" no se guarda. Al guardar queda un `reporte_visita` con el resultado y la observación en `final` (sin texto ni
`propuesto`; los reportes anteriores, del cierre en dos pasos con el modelo, los conservan), y se borra la marca
`sin_reporte`. Las novedades suman "Visita realizada", "El proveedor no se presentó" y
"Comprobante adjuntado" (evento `comprobante_adjuntado`, migración 0020). Una visita cerrada ya no está en `confirmada`, así
que deja de verse en el calendario y en las próximas visitas.

## 10. Fuera de alcance

| Qué | Por qué |
|---|---|
| Mandar los avisos y el link de verdad por mail o WhatsApp | No hay SMTP ni un número verificado, y Telegram está congelado. Los avisos funcionan dentro de la web, y la administración le manda al proveedor su link por su cuenta, una sola vez. La excepción es Twilio en la demo: la llamada, y el pedido y el resultado de la llamada por SMS con el link de esa tarea (con una cuenta paga) |
| Calendarios externos | Las visitas viven en la base. Sincronizarla suma credenciales y un proveedor externo |
| Presupuestos y pagos | Son otro proceso, que pasa por las facturas, y las facturas están fuera de esta etapa |
| Buscar proveedores nuevos en internet | La administración carga a los proveedores con los que ya trabaja |

## 11. Evaluación

- **Hipótesis:** el modelo interpreta las respuestas de los proveedores y los reportes de las visitas mejor que
  un baseline sin modelo, hecho con expresiones regulares y palabras clave.
- **Baseline:** devuelve la misma salida estructurada que el modelo. Se ajusta en dev para que no sea un rival
  de paja.
- **Set:**
  - 64 mensajes sintéticos, entre respuestas de proveedores y reportes de visitas, en
    `datos/mantenimiento/casos.csv`, sin nombres ni direcciones reales;
  - cada mensaje lleva su intención, la fecha y hora esperadas y el paso siguiente esperado, además de la
    fecha de referencia y la agenda contra la que se valida;
  - la partición dev/test queda fija antes de la primera corrida con modelo.
- **Métricas** (por configuración y partición, informadas en cantidades y en pares, como en el plan del agente):

| Métrica | Qué cuenta |
|---|---|
| Acierto de intención | La intención interpretada coincide con la etiqueta |
| Fecha y hora exactas | Coinciden la fecha y la hora extraídas, cuando hay una |
| Paso siguiente | Después de la validación del código, el paso que se elige es el esperado |
| Escalados de más y de menos | Mensajes que se escalaron sin necesidad, o que tenían que escalarse y no se escalaron |
| Costo y latencia | USD y segundos por mensaje |

- **Reglas:**
  - el plan se fija antes de correr con modelo: `docs/evaluaciones/2026-12-01-plan-mantenimiento.md`;
  - test se corre una sola vez, con la versión final, como en `docs/evaluaciones/2026-11-21-plan-agente.md`;
  - los resultados van en otro archivo con fecha y se tienen que poder reproducir desde el repo.
- **Guiones de conversación (set de regresión, no de test):** `datos/mantenimiento/conversaciones.json` tiene
  conversaciones completas, como las que se prueban a mano: canal, contexto fijo, los mensajes del proveedor y de la
  administración en orden y lo esperado al final (estado, fecha, escalado y motivo, pregunta pendiente, llamada
  cortada).
  - `make evaluar-mantenimiento CONVERSACIONES=1` (`consorcio evaluar-mantenimiento --conversaciones`, en
    `mantenimiento/guiones.py`) pasa cada mensaje por el mismo camino que la web (`procesar_mensaje`, con el canal, y
    `responder`), con el agente real y sin Twilio, sobre la base de tests: arma cada guion en Palmeras de la demo,
    borrando antes sus tareas.
  - Además de lo esperado al final, controla cada respuesta: que no falle, que si dice que la administración le responde
    haya quedado la pregunta o el escalado, que por teléfono no nombre más de dos días (sin contar la fecha límite
    nombrada como límite), que no afirme algo confirmado sin haberlo guardado, que la llamada no se corte antes de que
    el proveedor termine y, después de una negativa marcada en el guion, que no vuelva a ofrecer días dentro del plazo.
  - Con `--repeticiones N` (`REPETICIONES=N`) corre cada guion N veces y da cuántas pasa cada uno ("2 de 3"): el
    modelo no responde siempre igual, y una sola corrida puede engañar.
  - Deja `docs/evaluaciones/<fecha>-mantenimiento-conversaciones-skill-<versión>[-xN].json` y agrega la corrida al
    resumen del día, `<fecha>-mantenimiento-conversaciones.md`: cuántas pasa cada guion, en qué control falló, costo y
    tiempo.
  - No reemplaza a `casos.csv` ni a su test: los guiones salen de pruebas reales y se miran todas las veces que haga
    falta, después de cada cambio del agente. Sirven para ver que no se rompió lo que ya andaba, no para medir cuánto
    generaliza.

## 12. Integración con el resto

- **No toca:**
  - el chat, el router ni la búsqueda, para no invalidar las evaluaciones ya corridas;
  - el agente de los vecinos ni su skill: el coordinador es otro grafo, con su propio skill;
  - la tabla `solicitudes`: lo de mantenimiento se lee de las tareas.
- **Toca:**
  - `web/app.py`, que suma el router del portal, y `web/sesion.py`, que suma el CSRF atado al link;
  - el menú de la web (el ítem "Avisos" y su número, desde `contexto_menu` en `rutas.py`, y el ítem "Mantenimiento" del
    consejo) y el chat de los vecinos (un
    include con el recuadro de los avisos);
  - la Bandeja, el contador de pendientes y el Panel, que leen de `mantenimiento/integracion.py` (§8);
  - el bucket, con una función nueva en `crudos.py`;
  - `llm.py` (proveedor opcional por llamada), `config.py` (modelo del módulo), `observabilidad.py` (versión del skill) y
    el docstring de `tope.py`.
- **Aislamiento:**
  - cada consorcio ve solo lo suyo;
  - la capa de datos exige `consorcio_id` (`exigir_consorcio`);
  - un recurso de otro consorcio da 404;
  - el token del proveedor solo abre sus pedidos.
- **Documentación:** se actualizan `src/LEEME.md`, `docs/poc.md`, la bitácora y `README.md` (§8 y §9).

## 13. Orden de construcción

Cada parte se prueba antes de pasar a la siguiente.

1. **Base de datos:** la migración 0012, con todo el modelo.
2. **Configuración:** pantallas de proveedores y planes, con datos de ejemplo en `sembrar-demo`.
3. **Tarea diaria:** vencimientos, recordatorios y escalados, con fecha simulable y comando de `make`.
4. **Agenda:** horario de visitas, calendario y cálculo de horarios libres.
5. **Evaluación:** el set y el baseline sin modelo.
6. **Coordinación:** el agente que coordina con el proveedor por chat.
7. **Avisos.**
8. **Cierre:** un formulario con el resultado y la observación.
9. **Cierre del módulo:** evaluación en test y documentación.
