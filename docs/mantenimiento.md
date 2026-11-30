# Mantenimiento preventivo

Este es el diseño del módulo de mantenimiento preventivo, y todas las partes de la construcción lo siguen. Si
algo de este documento choca con `CLAUDE.md`, mandan las reglas de `CLAUDE.md`.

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
| Administración | `membresias.rol = 'administracion'` | Carga proveedores y planes, define la agenda del encargado, aprueba el primer pedido, las fechas y los avisos, y recibe lo que se escala |
| Encargado | Rol nuevo `encargado` en `membresias` e `invitaciones` | Ve su agenda, las visitas y sus avisos. Cuenta en lenguaje natural qué pasó en cada visita. No ve el chat ni los documentos |
| Proveedor | Sin cuenta | Responde desde un link único, que la administración copia y le manda por su cuenta. En la base va solo el hash del token, como en `invitaciones`, y el link vence |
| Vecinos (`propietario`, `inquilino`) y `consejo` | Las que ya existen | Reciben los avisos que les corresponden y los marcan como leídos |

## 3. Conceptos

Acá se dice qué información guarda cada concepto. Las tablas se diseñan en la parte 1. Todo lleva
`consorcio_id`.

| Concepto | Qué guarda |
|---|---|
| **Proveedor** | Nombre, rubro, contacto, si es habitual y si está activo (para darlo de baja sin borrarlo). Historial de cumplimiento: visitas hechas, reprogramadas y en las que no se presentó |
| **Plan de mantenimiento** | Equipo o sector, tipo, frecuencia, próximo vencimiento, proveedor asignado y duración estimada. Si requiere acceso y quién lo da. Plazos de coordinación, aviso y escalado. Destinatarios del aviso: encargado, todos los vecinos, unidades funcionales afectadas, consejo. Si está activo |
| **Tarea** | Una por vencimiento de un plan. Guarda el estado, la fecha propuesta, la fecha confirmada, las respuestas del proveedor (texto e interpretación), el reporte del encargado (texto e interpretación) y el comprobante, si lo hay |
| **Agenda del encargado** | Horario semanal, ausencias (vacaciones, licencias) y visitas confirmadas. Una ausencia puede tener un reemplazo, que es solo un nombre (no un usuario) y tiene su propio horario |
| **Aviso** | Tarea de origen, tipo (`visita`, `reprogramacion`, `cancelacion` cuando se cancela una visita ya avisada, o `recordatorio_encargado`), destinatarios, texto, estado (`borrador`, `aprobado`, `publicado`) y si cada destinatario lo leyó. Los destinatarios son siempre usuarios con membresía en el consorcio |

- **Frecuencia y duración:** la frecuencia va en meses (`frecuencia_meses`: 1, 3, 6, 12) y la duración estimada en
  minutos (`duracion_minutos`).
- **Acceso:** si el plan lo requiere, `acceso_lo_da` es `encargado`, `administracion` o `unidad`. En el último
  caso, `acceso_unidad_id` dice qué unidad funcional.
- **Destinatarios del plan:** tres marcas (`avisar_encargado`, `avisar_vecinos`, `avisar_consejo`). Las unidades
  afectadas van en `planes_unidades` (plan y unidad funcional).
- **Agenda:** hay una por consorcio, sin usuario. El horario semanal es una fila por franja (día de 0 a 6, hora
  desde y hora hasta, en hora de Buenos Aires), y un día puede tener varias.
- **Reemplazo:** un nombre y una franja diaria (desde y hasta) que vale para todos los días de la ausencia. Los
  dos son opcionales.
- **Proveedor de la tarea:** se copia del plan al crearla, y se conserva aunque el plan cambie de proveedor después.
- **Fechas de la tarea:** la propuesta y la confirmada son el inicio de la visita. El fin es el inicio más la
  duración del plan.
- **Historial de la tarea:** va en `tareas_eventos`.
  - Cada evento tiene:
    - `tipo`: `pedido`, `respuesta_proveedor`, `reporte_encargado`, `cambio_estado` o `recordatorio`;
    - estado de origen y de destino;
    - `actor`: `sistema`, `administracion`, `encargado` o `proveedor`, con `usuario_id` cuando es una persona
      con cuenta;
    - el texto que escribió la persona;
    - lo que propuso el modelo y lo que quedó;
    - `motivo`, texto opcional. En un escalado es el `motivo_escalado`; en la creación de la tarea,
      `vencimiento_proximo`; en la cancelación por desactivar el plan, `plan_desactivado`. Los valores son
      constantes de `mantenimiento/tareas.py`, sin CheckConstraint.
  - El pedido al proveedor, también el de una reprogramación, es un evento `pedido`.
  - El historial del proveedor sale de los cambios de estado:
    - hecha: pasa a `realizada` por un reporte del encargado;
    - reprogramada: pasa de `confirmada` a `pendiente` y actúa el proveedor;
    - no se presentó: pasa de `confirmada` a `pendiente` y actúa el encargado.
- **Destinatarios de un aviso:** al publicarlo se crea una fila en `avisos_lecturas` por cada usuario
  destinatario, con `leido_en` vacío hasta que lo lea. Esa tabla es la lista de destinatarios.

## 4. Estados de la tarea

Estados normales: `pendiente` → `esperando_proveedor` → `fecha_propuesta` → `confirmada` → `realizada`.
`realizada` es el cierre.

Estados de excepción: `escalada` (la tiene que resolver la administración) y `cancelada`.

Los nombres son propios de la tarea. `pendiente` también existe en `solicitudes`, pero en otra tabla y con
otro significado: acá quiere decir que el pedido al proveedor espera la aprobación de la administración.

| Origen | Qué lo dispara | Destino | Quién actúa |
|---|---|---|---|
| — | La tarea diaria encuentra un plan activo dentro del plazo de coordinación y sin otra tarea abierta del mismo plan | `pendiente` | Sistema. El modelo redacta el pedido |
| `pendiente` | La administración aprueba o edita el pedido | `esperando_proveedor` | Administración. Se genera el link |
| `esperando_proveedor` | Pasan 48 h sin respuesta | `esperando_proveedor`, con un recordatorio: una alerta en el panel | Sistema. La administración puede generar un link nuevo, que anula el anterior |
| `esperando_proveedor` | Pasan otras 48 h desde el recordatorio sin respuesta | `escalada` | Sistema |
| `esperando_proveedor` | El texto libre es ambiguo ("la semana que viene") o propone un horario que no está libre o es posterior al vencimiento | `esperando_proveedor`. La página vuelve a mostrar los horarios libres con un mensaje fijo | Sistema. El mensaje no lo redacta el modelo ni lo aprueba la administración |
| `esperando_proveedor` | Elige uno de los horarios libres, o propone en el texto libre una fecha válida | `fecha_propuesta` | Proveedor. La validación es de código |
| `esperando_proveedor` | Rechaza el trabajo | `escalada` | Proveedor |
| `fecha_propuesta` | La administración aprueba la fecha | `confirmada`. El modelo redacta el aviso | Administración |
| `fecha_propuesta` | La administración no acepta la fecha | `esperando_proveedor`. La página vuelve a mostrar los horarios libres | Administración |
| `pendiente`, `esperando_proveedor`, `fecha_propuesta`, `escalada` | La administración carga a mano una fecha acordada por fuera (por teléfono) | `confirmada`, con la misma validación de horario libre | Administración |
| `pendiente`, `esperando_proveedor`, `fecha_propuesta` | Faltan 3 días para el vencimiento y no hay fecha confirmada | `escalada` | Sistema |
| `confirmada` | Le toca publicarse a un aviso y no está aprobado | `escalada`. El aviso no se publica | Sistema |
| `confirmada` | El proveedor cancela desde el link | `pendiente`, con un pedido nuevo | Proveedor. Suma una reprogramada al historial y se vuelve a avisar a quienes ya habían recibido el aviso |
| `confirmada` | El encargado reporta que el proveedor no vino | `pendiente`, con un pedido nuevo | Encargado. Suma un "no se presentó" al historial y se vuelve a avisar a quienes ya habían recibido el aviso |
| `confirmada` | El encargado no pudo dar acceso, el trabajo quedó a medias o requiere seguimiento | `escalada` | Encargado |
| `confirmada` | Pasa el día de la visita y el encargado no reportó nada | `escalada`, marcada "sin reporte" | Sistema, al día siguiente |
| `confirmada` | El encargado reporta que el trabajo se hizo | `realizada` | Encargado. Suma una visita hecha al historial |
| `escalada` | La administración decide cerrar la tarea | `realizada` | Administración |
| `escalada` | La administración retoma la coordinación | `pendiente` | Administración |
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
  - `modelo_no_disponible` (el modelo falló o el tope está excedido).
- Al escalar por `sin_reporte` queda también la marca `sin_reporte`. Una tarea `confirmada` no tiene reporte si no
  hay un evento `reporte_encargado` posterior al último cambio de estado que la pasó a `confirmada`: un reporte de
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
- recordatorio al encargado: el día anterior;
- reporte del encargado: al día siguiente;
- link del proveedor: vence con la tarea.

| Plazo | Valor inicial |
|---|---|
| Coordinación | La tarea se crea 7 días antes del vencimiento |
| Respuesta del proveedor | A las 48 h sin respuesta, una alerta en el panel. 48 h después, se escala. Si antes se cumple el plazo de escalado, se escala por ese |
| Aviso | Se publica 48 h antes de la visita, o en el momento si la visita se confirma con menos anticipación. Si no está aprobado cuando le toca, no se publica y la tarea se escala |
| Recordatorio al encargado | El día anterior a la visita. Es automático, con texto fijo y sin aprobación |
| Reporte del encargado | Si pasa el día de la visita sin reporte, al día siguiente se escala |
| Escalado | 3 días antes del vencimiento sin fecha confirmada |
| Vencimiento del link del proveedor | Hasta el vencimiento de la tarea |

- **Próximo vencimiento:** se calcula sumando la frecuencia a la fecha prevista, no a la fecha real. Así el
  calendario no se corre si una visita se atrasa. Avanza cuando la tarea se cierra o se cancela.
  - Solo avanza si el próximo vencimiento del plan sigue siendo el de la tarea: si la administración lo editó
    mientras la tarea estaba abierta, queda como está.
  - Un plan que vence el 29, 30 o 31 queda corrido al último día del mes más corto y después sigue en ese día
    (31/1 → 28/2 → 28/3).
- **Horarios libres:**
  - son los del horario semanal, sin ausencias ni visitas confirmadas, y con lugar para la duración estimada
    del trabajo;
  - en los días de una ausencia con reemplazo se ofrece el horario del reemplazo; sin reemplazo, esos días no se
    ofrecen;
  - si el acceso lo da otra persona (la administración o una unidad), no se valida contra la agenda del
    encargado.
- **Zona horaria:** las fechas se guardan en UTC. La agenda, los horarios libres y "el mismo día" de la tarea
  diaria se calculan en `America/Argentina/Buenos_Aires`.
- **Tarea diaria:** revisa todo lo anterior sin modelo.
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
| Interpreta el texto libre del proveedor: si acepta, propone otra fecha, rechaza o pregunta, y qué fecha y hora | Garantiza que nada se duplique (idempotencia) |
| Redacta los avisos | Calcula los horarios libres y los muestra como opciones en la página del proveedor, con mensajes fijos |
| Interpreta el reporte del encargado (realizada, no vino, no pudo entrar, parcial o requiere seguimiento) y extrae la observación | Valida que la fecha que extrajo el modelo, o la que cargó la administración, cae en un horario libre y es anterior al vencimiento |
| | Decide los destinatarios de cada aviso y arma el recordatorio fijo al encargado |
| | Hace las transiciones de estado |
| | Calcula el próximo vencimiento |

- El modelo nunca decide destinatarios, estados ni qué fechas son válidas. Devuelve una salida estructurada,
  y el código decide qué hacer con ella.
- **Si el modelo falla o el tope de gasto está excedido:**
  - los avisos salen con una plantilla fija;
  - lo demás (el pedido, la interpretación del texto del proveedor y la del reporte) se escala a la
    administración.
- **Llamadas:**
  - todas pasan por `llm.py` (`invocar_estructurado`), llevan `max_tokens` y registran su costo en el
    `Contador`, con `consorcio_id`;
  - el costo va a `gastos_modelo`, con un nodo propio de mantenimiento, así el CRM lo suma al total. También
    va a MLflow. No se usa `llamadas_modelo`;
  - consultan `tope_excedido()` antes de llamar al modelo. El docstring de `tope.py` se actualiza al
    implementarlo;
  - quedan trazadas en MLflow como el resto del sistema.
- **Prompts:** van en un skill nuevo, `skills/mantenimiento/SKILL.md`, con `version:` en el frontmatter. No van
  en el código.

## 7. Aprobación humana

La administración aprueba tres cosas antes de que lleguen a alguien:

- el primer pedido al proveedor;
- la fecha confirmada, sea la que propuso el proveedor o la que cargó la administración a mano;
- cada aviso, antes de publicarlo.

No pasan por aprobación los mensajes fijos de la página del proveedor ni el recordatorio al encargado.

Para medir el efecto de editar se guarda lo que propuso el modelo y lo que quedó al final, como en
`solicitudes` (`titulo`/`detalle` frente a `titulo_final`/`detalle_final`):

- el texto propuesto y el final del pedido y de cada aviso;
- la fecha propuesta y la confirmada.

## 8. Pantallas

| Pantalla | Quién | Qué muestra |
|---|---|---|
| Proveedores | Administración | Alta, edición e historial de cumplimiento de cada proveedor |
| Planes | Administración | Alta, edición y desactivación de planes, con sus plazos y destinatarios |
| Tareas | Administración | Las tareas abiertas y las cerradas (las 50 de vencimiento más reciente), y el detalle de cada una con su historial. Solo lectura |
| Panel de mantenimiento | Administración | Vencimientos próximos, tareas atrasadas y lo que espera aprobación. Escalados, que se ven solo acá. Alertas de proveedor sin respuesta, con un botón para generar un link nuevo que anula el anterior. Tareas cerradas sin comprobante. Unidades afectadas sin usuario, para que la administración les avise por su cuenta. Historial |
| Agenda del encargado | Administración | Horario semanal, ausencias, reemplazos con su horario y visitas confirmadas |
| Pantalla del encargado | Encargado | Su agenda, las visitas próximas y un campo para el reporte y el comprobante |
| Link del proveedor (`/proveedor/<token>`) | Proveedor, sin login | El pedido, los horarios libres como opciones, un cuadro de texto libre y la opción de cancelar |
| Avisos | Cada usuario, encargado incluido | Sus avisos, leídos y sin leer |

- En la web, los planes se llaman "mantenimientos programados".
- Solo en la demo (`WEB_SELECTOR_USUARIOS=true`), la pantalla de tareas tiene un botón "Correr revisión": corre la
  tarea diaria del consorcio elegido en la fecha que se indique, a las 08:00 de Buenos Aires.
- `/proveedor/<token>` se suma a las excepciones de la redirección a `/entrar`.
  - El token del link es la autorización.
  - El CSRF de esa página se ata al token del link, no a la sesión.
- Todo POST lleva CSRF, la CSP sigue siendo `default-src 'self'`, los tonos van en `web.css` y los íconos en
  `_iconos.html`.

## 9. Comprobante

- **Qué es:** un PDF o una foto (JPG o PNG) del comprobante o certificado.
- **Quién lo adjunta:** el encargado o la administración.
- **No es obligatorio para cerrar la tarea.** Una tarea cerrada sin comprobante queda marcada así en el panel.
- **Dónde se guarda:** en el bucket que ya existe, con una función nueva de `almacen/crudos.py`. La función
  existente no cambia.
  - La clave es `<consorcio>/comprobantes/<sha256>.<ext>`.
  - No pasa por la ingesta de documentos: no se extrae texto ni entra en la búsqueda.
- **Sin bucket configurado:** la web dice que no se puede adjuntar, y la tarea se puede cerrar igual.

## 10. Fuera de alcance

| Qué | Por qué |
|---|---|
| Mandar los avisos y el link de verdad por mail o WhatsApp | No hay SMTP ni un número verificado, y Telegram está congelado. Los avisos funcionan dentro de la web, y la administración copia el link y se lo manda al proveedor por su cuenta |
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

- **No toca:**
  - el chat, el router ni la búsqueda, para no invalidar las evaluaciones ya corridas;
  - el agente ni su skill;
  - la tabla `solicitudes`, porque los escalados se ven solo en el panel de mantenimiento.
- **Toca:**
  - el rol nuevo `encargado`, que va último en `ROLES`, con `unidad_id` NULL en `membresias` y en
    `invitaciones`, y con su migración. Solo ve su pantalla y sus avisos;
  - la redirección a `/entrar`, que suma la excepción `/proveedor/<token>`;
  - el menú de la web;
  - el bucket, con una función nueva en `crudos.py`;
  - el docstring de `tope.py`, que suma estas llamadas.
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
   El rol `encargado` ya está en la base (0012). Al sumarlo a la web hay que actualizar estas listas de roles,
   que hoy no lo incluyen:
   - el comentario de prioridades de `identidad.py`;
   - `ORDEN_ROL` en `agente/ficha.py`;
   - el `Literal` `Rol` en `auth/rutas.py`;
   - `ROLES_INVITABLES` en `web/invitaciones.py`;
   - los rótulos de rol de las plantillas `base.html`, `consorcios.html`, `invitaciones.html`, `registro.html` y
     `revisar.html`.
9. **Panel y cierre del módulo:** panel de mantenimiento, evaluación en test, costos y documentación.
