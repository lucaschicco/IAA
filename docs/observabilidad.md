# Observabilidad: qué guarda MLflow y quién lo ve

Punto 5 del status del equipo: "qué se guarda y cómo se accede (p. ej. traza completa de la conversación
del usuario)". Este documento describe lo que hay, verificado en el código y en la documentación de
MLflow, la decisión de privacidad que tomó el grupo el 27/11 y lo que esa decisión no cubre.

## Qué se guarda

MLflow es opcional: sin `MLFLOW_TRACKING_URI`, o con el servidor caído, el sistema anda igual y no
guarda nada (`src/consorcio/observabilidad.py`). La versión está fija en la 3.18, en el servidor
(`ghcr.io/mlflow/mlflow:v3.18.0` en `docker-compose.yml`) y en la librería que corre dentro de la app
(`mlflow-skinny>=3.18,<3.19` en `pyproject.toml`): los arreglos de las trazas del 17/11 y del 18/11
dependen de cómo se comporta esa versión, y `test_mlflow_tiene_version_fija` falla si una de las dos
cambia sola. Con MLflow prendido, cada corrida deja dos cosas en el experimento `consorcio-ingesta`:

- **Un run** (pestaña "Model training"): etiquetas y números, sin texto libre.
- **Una traza** (pestaña "Traces", hecha por `mlflow.langchain.autolog()`): un árbol de spans, uno por
  nodo de LangGraph y uno por llamada al modelo. Cada span guarda **sus entradas y sus salidas
  completas**.

| Corrida | Run: etiquetas y métricas | Traza: texto que queda guardado |
|---|---|---|
| Turno del chat (`agente`) | canal, origen, consorcio, rol, proveedor, modelo, versión del skill. Las métricas del turno no van acá: están en la tabla `turnos` de Postgres | El mensaje del vecino; la identidad (número de usuario, consorcio, rol, unidades); los últimos 6 mensajes de la conversación (memoria del router); el prompt y la salida del router (en un reclamo, título y detalle); la respuesta |
| Consulta de reglamento (`consulta`, anidada en el turno) | método de búsqueda, k, origen, consorcio; secciones encontradas, si se verificó la cita o se derivó, tokens, costo y segundos | La pregunta; **el texto de las páginas recuperadas de los documentos**; la respuesta y la cita |
| Llamadas al modelo del mantenimiento (`mantenimiento-<paso>`: `pedido`, `respuesta-proveedor`, `aviso`, `reporte-visita`) | consorcio, tarea, paso, origen, modelo del mantenimiento; llamadas, tokens, costo y segundos. En `respuesta-proveedor`, además, las herramientas usadas y si guardó, canceló, escaló o falló. Nunca el nombre ni el contacto del proveedor | Un paso raíz con el nombre del run y adentro el grafo del agente o la llamada al modelo, con sus herramientas, argumentos y resultados. La conversación de la tarea es la sesión (`tarea-<id>`). El texto del proveedor va tapado: su nombre y su contacto están en la lista de conocidos |
| Evaluación del mantenimiento (`evaluacion-mantenimiento`) | método, partición, modelo; aciertos de paso, fecha exacta y etiqueta, escalados de más y de menos, errores, costo y segundos | Una traza por caso que llama al modelo; su id queda en `mlflow_traza_id` de cada caso del JSON |
| Ingesta de un PDF (`ingesta`) | método (texto, Tesseract o visión), tipo de documento, páginas, tokens, costo, segundos, cuántas entidades se extrajeron | **El texto de cada página** y lo que extrajo el modelo. Además el run sube como archivos `texto.md` y `extraccion.json`, con las personas, DNI, CUIT y teléfonos que tenga el documento |

**Desde el 28/11, todo ese texto se guarda tapado** (opción B, ver "Decisión del grupo"): mails, CUIT,
teléfonos, DNI, direcciones y nombres quedan como `[MAIL]`, `[CUIT]`, `[TELEFONO]`, `[DNI]`, `[DIRECCION]`
y `[NOMBRE]`, y la identidad del turno como `[identidad]`. Lo hace `_tapar_span` (`observabilidad.py`)
antes de que cada span salga hacia MLflow, así que el dato original nunca llega al servidor. Los archivos
`texto.md` y `extraccion.json` del run de ingesta siguen completos, como decidió el grupo. Las trazas
guardadas antes de ese cambio quedan como estaban hasta borrarlas (ver "Borrar las trazas viejas").

Desde el 18/11, la traza de cada turno guarda también de qué conversación es (la "sesión" de MLflow) y
el número interno del usuario, nunca su nombre ni su mail. Con eso MLflow junta todos los mensajes de una
charla.

**Dónde queda:** en la carpeta `mlflow/` de la máquina que corre `docker compose` (`mlflow.db` y
`mlartifacts/`). Está en `.gitignore`, así que nunca se sube al repo, pero cada integrante que ingestó
documentos reales con MLflow prendido tiene una copia de esos textos en su máquina.

## Cómo se accede

1. Abrir `http://localhost:5000`. En un Codespace, desde la pestaña **Puertos**, puerto 5000. Hace falta
   un `docker-compose.override.yml` local que sume `*.app.github.dev` a `MLFLOW_SERVER_ALLOWED_HOSTS` y
   `https://*.app.github.dev` a los orígenes CORS.
2. **Experiments → consorcio-ingesta → Traces**. La columna **Session** muestra la conversación de cada
   traza. Filtrar o agrupar por sesión muestra la conversación completa, un mensaje por traza.
3. Desde un turno: `turnos.mlflow_traza_id` es el **Trace ID** de su traza. Verificado el 18/11 con dos
   mensajes de la web: cada fila de `turnos` coincide con la traza de ese mensaje.
4. Desde Python, dentro del contenedor (`docker compose exec -T app python -`):

   ```python
   import mlflow
   from consorcio.config import config
   exp = mlflow.get_experiment_by_name(config.mlflow_experiment)
   trazas = mlflow.search_traces(locations=[exp.experiment_id], include_spans=False, return_type="list")
   for t in sorted(trazas, key=lambda t: t.info.request_time, reverse=True)[:3]:
       md = t.info.trace_metadata
       print(t.info.trace_id, md.get("mlflow.trace.session"), md.get("mlflow.trace.user"))
   ```

## El problema: quién lo puede ver

- **Sin login.** El servidor MLflow de `docker-compose.yml` no pide usuario ni contraseña. Hasta el
  20/11 el puerto estaba publicado en todas las interfaces (`"5000:5000"`), así que en una notebook
  conectada a una red compartida cualquiera de esa red podía abrirlo. Ahora se publica solo en
  `127.0.0.1`, como SeaweedFS, que también corre sin autenticación, y solo se abre desde la propia
  máquina (o desde la pestaña Puertos del Codespace, que es privada).
- **Cruza consorcios.** MLflow no sabe de consorcios: quien entra ve las trazas de todos.
- **Contradice el CRM.** El CRM cruza consorcios y por eso muestra solo agregados: `turnos` no guarda
  texto y `crm.py` no importa `Mensaje`. MLflow guarda justamente ese texto, y más: las páginas de los
  documentos, que en la base real tienen datos personales de Mercedes 274.

Con los datos de `sembrar-demo` no hay nada sensible. El problema aparece con datos reales.

## Opciones

Verificado en la documentación de MLflow:

- **Tapar datos:** se registra una función con `mlflow.tracing.configure(span_processors=[...])`. MLflow
  la aplica a cada span, también a los del autolog de LangChain, y puede reescribir sus entradas y
  salidas (`span.set_inputs`, `span.set_outputs`). Corre del lado de la aplicación, antes de mandar el
  span al servidor, así que el dato tapado nunca llega a MLflow
  ([Redacting Sensitive Data from Traces](https://mlflow.org/docs/latest/genai/tracing/observe-with-traces/masking/)).
- **Login:** `mlflow server --app-name basic-auth` pide usuario y contraseña. La contraseña del
  administrador se fija con `MLFLOW_AUTH_ADMIN_PASSWORD`, porque no hay una por defecto, y el servidor
  necesita `MLFLOW_FLASK_SERVER_SECRET_KEY`. El permiso por defecto de cada usuario es `READ` sobre todo,
  y se cambia en el archivo de configuración. La aplicación se identifica con
  `MLFLOW_TRACKING_USERNAME` y `MLFLOW_TRACKING_PASSWORD`
  ([Authentication with Username and Password](https://mlflow.org/docs/latest/self-hosting/security/basic-http-auth/)).

| | Qué queda en la traza | A favor | En contra |
|---|---|---|---|
| **A. Todo, con acceso cerrado** | Todo, como hoy. MLflow solo en `127.0.0.1` y, si alguna vez se publica, con `basic-auth` | Depurar es fácil: se ve el prompt exacto de cada paso | Las conversaciones y los documentos quedan en un segundo lugar, sin separación por consorcio. Borrar los datos de un vecino obliga a buscar sus trazas a mano |
| **B. Texto con datos tapados** (recomendada) | El mensaje y la respuesta, con DNI, CUIT, teléfonos y mails reemplazados, y sin la identidad completa. Más el acceso cerrado de A | Se puede seguir una conversación y ver por qué el router eligió un camino, sin datos personales | Una regla automática no detecta todo, por ejemplo los nombres en un acta. Hay que probar que también tapa las salidas y el resumen de la traza |
| **C. Sin texto** | Solo la estructura: pasos, tiempos, tokens, etiquetas y sesión. El texto se lee en la web, que ya respeta el login y el consorcio | Sigue la misma regla que el CRM. No hay riesgo de datos personales | No se puede depurar un prompt desde MLflow: hay que cruzar con Postgres |

En las tres, MLflow se publica solo en `127.0.0.1:5000`, como SeaweedFS. Ese cambio no dependía de la
decisión y ya está hecho (20/11).

## Decisión del grupo (27/11)

1. Trazas: **opción B**, el texto con los datos personales tapados. Jess sumó que también se tapen los
   nombres y las direcciones.
2. Quién entra a MLflow: no se define en este trabajo. MLflow sigue publicado solo en `127.0.0.1`.
3. Ingesta: `texto.md` y `extraccion.json` se siguen subiendo completos al run.
4. Las trazas viejas con datos reales se borran, con un comando que corre cada integrante en su máquina.

El cómo está en `docs/desarrollo/2026-11-27-spec-privacidad-trazas.md`, aprobada antes del código, y quedó hecho
el 28/11:

- `src/consorcio/datos_personales.py` tapa por patrón y con los nombres y direcciones que ya están en
  Postgres (`cargar_conocidos`: personas y domicilios de los documentos, direcciones, la dirección de
  cada consorcio, propietarios de las liquidaciones y usuarios). La lista se relee cada 5 minutos.
- `_tapar_span`, en `observabilidad.py`, lo aplica a la entrada y la salida de cada span: chat,
  consulta, ingesta y evaluación. Si algo falla, el span se guarda con `[no se pudo tapar]`, nunca con
  el texto original.
- `make borrar-trazas` borra las trazas guardadas antes (ver abajo).

La revisión que la administración cuelga de la traza (`registrar_revision`) no pasa por esa función,
pero solo manda el veredicto y un motivo de una lista cerrada, sin texto libre.

## Borrar las trazas viejas

Cada integrante tiene su propio MLflow, así que cada uno lo corre en su máquina, una vez, después de
actualizar el código:

```bash
make borrar-trazas HASTA=2026-11-30              # cuenta las trazas anteriores a esa fecha, sin borrar
make borrar-trazas HASTA=2026-11-30 CONFIRMAR=1  # las borra y dice cuántas
```

La fecha se cuenta a las 00:00 UTC, que son las 21:00 del día anterior en Argentina. Para borrar todo
lo que hay hasta ahora, conviene poner la fecha de pasado mañana. Solo borra trazas: los runs, sus
métricas y sus archivos quedan.

## Lo que no se tapa

Una regla automática no detecta todo. Los casos de esta sección se comprobaron el 28/11 corriendo
`tapar` sobre cada ejemplo, con los patrones; los nombres y direcciones conocidos se suman a eso.

**Nadie avisa.** Lo que no se detecta queda en la traza como texto común, sin ninguna marca: no se
entera quien escribió el mensaje, que no ve MLflow, ni quien mira la traza. Quien abra MLflow tiene que
suponer que puede haber algún nombre o dirección suelto.

**No tapa** (el dato queda a la vista en la traza):

| Caso | Ejemplo | En la traza |
|---|---|---|
| Nombre sin una palabra como "Sra." o "vecino" delante | `le pregunté a Gómez`, `Juan Pérez llamó` | Igual, salvo que el nombre esté en la base |
| Nombre conocido escrito en otro orden | `Juana Pérez` cuando la liquidación dice `PEREZ JUANA` | Igual: se busca en el orden en que está guardado |
| Nombre en minúscula | `la sra. ana pérez` | Igual |
| Nombre de cinco palabras con mayúscula o más | `la Sra. María del Carmen Pérez López García` | `la Sra. [NOMBRE] García`: se tapan hasta cuatro y la quinta queda a la vista |
| Dirección sin "calle", "av." o "domicilio en" delante | `Vivo en Mercedes 274` | Igual, salvo que la dirección esté en la base |
| Mail escrito con palabras | `ana arroba gmail punto com` | Igual |
| DNI con espacios | `DNI 12 345 678` | Igual |
| Fecha de nacimiento | `nací el 12/03/1980` | Igual, a propósito: una regla para fechas taparía también vencimientos y fechas de actas |

Tampoco se tapan, por cómo está hecho:

- el apellido solo de un nombre conocido ("Pérez" si se conoce "Juan Pérez");
- un nombre conocido de menos de 5 letras ("Ana"): taparía cada "Ana" del texto;
- en la ingesta, los nombres del documento que se está cargando, que todavía no están en la base; un
  documento nuevo tarda hasta 5 minutos en sumar sus nombres a la lista;
- la identidad, si no va bajo la clave `identidad`;
- `texto.md` y `extraccion.json`, que suben completos al run de ingesta, como decidió el grupo.

**Tapa de más** (se pierde un dato que no era personal):

| Caso | Ejemplo | En la traza |
|---|---|---|
| Importe de 7 u 8 cifras sin `$` y sin decimales | `pagué 1.500.000 de la bomba`, `el total es 15.000.000` | `pagué [DNI] de la bomba`, `el total es [DNI]` |
| Número de 10 cifras | `1234567890 pesos` | `[TELEFONO] pesos` |
| Número con la forma 1234-5678 | `expediente 1234-5678` | `expediente [TELEFONO]` |
| Cargo después de "Sr." o "Sra." | `Sr. Administrador` | `Sr. [NOMBRE]` |
| Palabras con mayúscula después de "de" o "del", a continuación de un nombre | `la Sra. Pérez del Consejo de Administración pidió` | `la Sra. [NOMBRE] pidió` |

Tapar de más solo afecta la traza. El mensaje llega completo al agente, Postgres y la web lo guardan
entero, y la respuesta no cambia. Los importes que escribe el sistema salen siempre como `$ 1.500.000,00`
(`canales/formato.py`), y esos no se tapan, como tampoco `$ 1.500.000`, `1.500.000,00` ni los importes
de 6 cifras o menos. Se eligió tapar de más: si la regla del DNI pidiera la palabra "DNI" delante, un
documento escrito solo, como `12345678`, pasaría sin tapar.

## Costo y latencia

El costo y la latencia por tarea están en `docs/resultados.md` (§2, 30/11). Salen de `turnos` (agente), de
`gastos_modelo` y de `documentos.costo_usd` (ingesta por documento).
MLflow guarda el mismo detalle por nodo y sirve para revisar un caso puntual.
