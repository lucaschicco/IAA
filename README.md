# IAA – Asistente para consorcios

TP grupal de Inteligencia Artificial Agéntica (Maestría en Data Mining, UBA), Grupo 6.

Es un asistente para la administración de consorcios:

- responde consultas sobre reglamento, actas y expensas citando la fuente;
- registra reclamos y deriva a una persona lo que no puede resolver;
- coordina los mantenimientos preventivos del edificio con los proveedores y avisa a los vecinos;
- en las acciones importantes, la administración revisa antes de que se ejecuten.

Para ver cómo funciona hoy la prueba de concepto, con diagramas, el paso a paso de cada petición, números medidos
y límites, leer [`docs/poc.md`](docs/poc.md). El módulo de mantenimiento está en
[`docs/mantenimiento.md`](docs/mantenimiento.md). Los resultados de la evaluación, en
[`docs/resultados.md`](docs/resultados.md), y el costo de operar el sistema, en [`docs/costos.md`](docs/costos.md).

## Levantarlo en cualquier compu

Solo hace falta [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows o macOS) o Docker con
Compose v2 (Linux). No hace falta `.env`, ni `make`, ni ninguna clave:

```bash
git clone https://github.com/lucaschicco/IAA
cd IAA
docker compose up -d --build
```

Abrir **http://localhost:8000** y elegir un usuario en "Modo desarrollo". Por ejemplo, Pablo Propietario para el chat
o Daniela Administradora para la bandeja y el mantenimiento. La primera vez tarda unos minutos en construir la
imagen. Al arrancar, la web crea la base y siembra dos consorcios inventados (Las Palmeras y Los Robles).

Sin clave, el modelo es `fake`: contesta con un guion, para recorrer la web sin gastar. Para respuestas reales,
crear un `.env` con el proveedor y la clave, y recrear la web con `docker compose up -d web`:

```bash
LLM_PROVIDER=anthropic
LLM_MODEL=claude-haiku-5-5
LLM_MODEL_VISION=claude-haiku-5-5
ANTHROPIC_API_KEY=...
```

`docker compose down` apaga todo, y los datos quedan en los volúmenes. `docker compose down -v` los borra. Si el
puerto 8000 está ocupado: `WEB_PUERTO=8080 docker compose up -d`. El detalle de servicios y variables está en la
sección 5.

## Índice

1. [Cómo funciona](#1-cómo-funciona)
2. [Estado y próximos pasos](#2-estado-y-próximos-pasos)
3. [Stack](#3-stack)
4. [Estructura del repo](#4-estructura-del-repo)
5. [Puesta en marcha](#5-puesta-en-marcha)
6. [Configuración (`.env`)](#6-configuración-env)
7. [Comandos](#7-comandos)
8. [Componentes](#8-componentes)
9. [Modelo de datos](#9-modelo-de-datos)
10. [Pruebas](#10-pruebas)
11. [Probarlo por la web](#11-probarlo-por-la-web)
12. [Probarlo por Telegram](#12-probarlo-por-telegram)
13. [Entornos existentes y traspaso](#13-entornos-existentes-y-traspaso)

## 1. Cómo funciona

```mermaid
flowchart TD
    V["Vecinos<br/><small>propietarios e inquilinos</small>"] --> W
    A["Administración<br/><small>carga, consulta, aprueba</small>"] --> W
    W["Web (FastAPI + htmx)<br/><small>chat, documentos, bandeja</small>"] --> AG
    T["Telegram<br/><small>congelado, sin router</small>"] --> TO
    P["Proveedores<br/><small>sin cuenta, por link</small>"] --> PP["Portal del proveedor<br/><small>chat por pedido</small>"]

    subgraph M[Mantenimiento]
        RD["Revisión diaria<br/><small>sin modelo: vencimientos, recordatorios, escalados</small>"] --> TA["Tareas"]
        TA --> CO["Agente coordinador<br/><small>modelo con herramientas</small>"]
        PP --> CO
        CO --> AV["Avisos a vecinos y consejo"]
        TW["Twilio<br/><small>SMS y llamada, opcional</small>"] --> P
        TA --> TW
    end

    subgraph S[Sistema]
        AG["Agente: router<br/><small>1 llamada al modelo</small>"]
        AG --> F1[Reglamento / documentos]
        AG --> F2[Expensas]
        AG --> F3[Reclamo]
        AG --> F4[Derivar / fuera de alcance]
        TO["Tools<br/><small>ingesta · consulta · expensas</small>"]
        F1 --> TO
        F2 --> TO
        PG[("Postgres<br/><small>documentos, secciones, liquidaciones, usuarios, solicitudes</small>")]
        S3[("S3 / SeaweedFS<br/><small>PDF originales</small>")]
        TO --> PG
        TO --> S3
        F3 --> PG
        F4 --> PG
    end

    F1 --> O1["Respuesta con cita verificada<br/><small>o deriva a la administración</small>"]
    F2 --> O2["Importe exacto por SQL"]
    F3 --> O3["Bandeja de aprobación"]
    F4 --> O3
    TA --> PG
    CO -- "escalados y fechas a aprobar" --> O3
```

- **Consultas:** el sistema busca en los documentos o en las tablas y responde citando. Si no puede verificar la
  cita contra el texto original, deriva a la administración.
- **Importes:** salen siempre de SQL sobre las liquidaciones, nunca del modelo.
- **Acciones:** un reclamo queda como solicitud pendiente, y la administración la aprueba, edita o rechaza.
- **Mantenimiento:** una revisión diaria, sin modelo, detecta los vencimientos de los mantenimientos programados y
  crea una tarea por cada uno. El agente coordinador conversa con el proveedor en su portal y acuerda día y hora
  dentro del horario de visitas del edificio. Las fechas las valida el código, no el modelo. Con la visita confirmada
  salen los avisos a los vecinos y al consejo, y después la administración cuenta cómo fue la visita. Lo que el agente
  no puede resolver se escala a la administración. Ver §8.7.
- **Aislamiento:** cada consorcio es una base lógica (`consorcio_id`) y nada cruza entre consorcios. La única
  excepción es el CRM de plataforma, que solo muestra agregados.

En el diseño original había un flujo más, facturas, que no entra en esta etapa. Proveedores y calendario entraron
con el módulo de mantenimiento.

## 2. Estado y próximos pasos

La lista detallada de tareas, con lo que encontró el QA y su prioridad, está en [`docs/desarrollo/TODO.md`](docs/desarrollo/TODO.md).

**Datos**
- [x] OCR del reglamento de copropiedad y las 4 actas (76 páginas escaneadas) (26/10). Falta revisarlo a mano
- [x] Texto del reglamento de cocheras y las convocatorias (26/10). Falta la normativa
- [x] 8 liquidaciones pasadas a tablas: rubros, gastos y prorrateo por unidad (26/10)
- [x] Preguntas de prueba con respuesta y partición dev/test: `datos/evaluacion/preguntas.csv` y `mensajes_agente.csv`
- [ ] Facturas contra el listado de gastos de agosto (fuera de esta etapa)
- [ ] Tabla de unidades de Mercedes 274 (`make alta-unidades`)

**Búsqueda y respuestas**
- [x] Búsqueda de texto completo en español sobre las secciones y baseline por palabras clave (26/10)
- [x] Respuesta con cita verificada textualmente; si no se verifica, deriva (26/10)
- [x] Consulta en dos pasos: `extraer` hasta 3 citas, `verificar` y `redactar` solo con ellas (24/11)
- [ ] Embeddings o sinónimos: "perros" no encuentra "animales" (ver `docs/evaluaciones/2026-11-24-manzanares.md`)
- [ ] Actas escaneadas: recuperar el documento entero para preguntas de resumen

**Agente y canales**
- [x] Router con reglamento, expensas, documentos, reclamo, derivar y fuera de alcance (01/11)
- [x] Un solo Postgres separado por consorcio (`consorcio_id`), crudos en S3 y control de duplicados por hash y por período (01/11)
- [x] Telegram: PDF → ingesta, texto → consulta, `/expensas` (congelado, sin router)
- [x] Set de 36 mensajes para evaluar el router y `consorcio evaluar-agente`, que lo compara contra un router por
  palabras clave (23/11). Corrido en dev y una vez en test con Claude Haiku 5.5: intención 17 de 18 contra 10 de 18
  del router por palabras (29/11, `docs/evaluaciones/2026-11-29-agente-test.md`)
- [ ] Que un 429 de cuota diaria corte enseguida y no cree una derivación
- [ ] WhatsApp (la API de Meta pide número de negocio, verificación y webhook público)

**Web y seguimiento**
- [x] Chat, documentos, solicitudes y bandeja (01/11); login con mail, contraseña e invitaciones (09/11)
- [x] CRM de plataforma y tope de gasto mensual (01/11)
- [x] Medidor de certeza, revisión de respuestas por la administración y elevar a la administración (19/11)
- [x] Rediseño, panel multi-consorcio, invitaciones desde la web (20–23/11)
- [x] Carga de hasta 10 PDFs en segundo plano y consultas de la administración en `/consultar` (24/11)
- [x] Prueba de punta a punta con un consorcio nuevo y Claude Haiku 5.5: 31 de 47 correctas y 0 incorrectas (25/11)
- [ ] Juez automático y casos de prueba a partir de las revisiones
- [x] Datos personales tapados en las trazas de MLflow y comando para borrar las viejas
  (`docs/desarrollo/2026-11-27-spec-privacidad-trazas.md`, 28/11)

- [x] Ver el PDF original de un documento desde `/documentos` (02/12)

**Mantenimiento** (`docs/mantenimiento.md`)
- [x] Proveedores, mantenimientos programados, horario de visitas, calendario y feriados (30/11–01/12)
- [x] Revisión diaria: tareas, recordatorios y escalados, sin modelo (30/11)
- [x] Portal del proveedor con chat y agente coordinador con herramientas (01–02/12)
- [x] Avisos a vecinos y consejo, cierre de la visita interpretado por el agente y comprobante (02/12)
- [x] Llamada y SMS al proveedor con Twilio, para la demo (02/12)
- [x] Evaluación en test sobre 31 casos: el agente acierta el paso siguiente en 29 contra 18 del baseline sin modelo
  (02/12, `docs/evaluaciones/2026-12-02-mantenimiento-test.md`)

**Cierre**
- [x] Correr la evaluación sobre el set de test: consultas, agente y mantenimiento (29/11 y 02/12)
- [x] Medir costos y tiempos (`docs/resultados.md` §2) y estimar el costo de operar (`docs/costos.md`)
- [x] Informe y presentación (se entregan por fuera del repo)

## 3. Stack

| Capa | Tecnología |
|---|---|
| Lenguaje | Python 3.12 (imagen `python:3.12-slim`; `requires-python >= 3.11`) |
| Orquestación | LangGraph 1.x, LangChain 1.x (`init_chat_model`) |
| Modelos | `google_genai`, `anthropic`, `openai`, `openrouter`, `ollama` o `fake`, sin acoplarse a un SDK |
| PDF y OCR | pdfplumber, pypdfium2, Tesseract (`spa`) con pytesseract y poppler |
| Datos | Postgres 16, SQLAlchemy 2, psycopg 3 y Alembic |
| PDF crudos | API S3 con boto3; SeaweedFS en Compose |
| Web | FastAPI, Uvicorn, Jinja2, htmx vendorizado y CSS propio |
| Login | argon2-cffi, PyJWT (API JSON), email-validator |
| Observabilidad | MLflow (runs y trazas GenAI) y tablas de costo propias |
| Mantenimiento | holidays (feriados), phonenumbers (teléfono del proveedor) y Twilio (llamada y SMS, opcional) |
| Telegram | python-telegram-bot, con long polling |
| Calidad | pytest, ruff (`E,F,I,UP,B`, línea 100) y httpx para los tests web |

## 4. Estructura del repo

```
src/consorcio/          paquete Python (mapa de módulos en src/LEEME.md)
  ingesta/              tool 1: PDF → clasificar → extraer → estructurar → persistir
  consulta/             tool 2: buscar → extraer citas → verificar → redactar
  agente/               router, flujos, bandeja, memoria, certeza, revisión, panel, semilla demo
  mantenimiento/        revisión diaria, tareas, agenda, agente coordinador, avisos, cierre, portal, llamadas
  almacen/              postgres.py (todo el SQL) y crudos.py (S3)
  web/                  FastAPI: rutas, mantenimiento, portal del proveedor, Twilio, sesión/CSRF, cargas, plantillas
  auth/                 login: cuentas, Argon2, invitaciones, API JSON con JWT
  canales/              telegram.py y formato.py (textos compartidos con la web)
  llm.py · config.py · identidad.py · tope.py · crm.py · observabilidad.py · datos_personales.py · texto.py · cli.py
skills/                 prompts versionados: ingesta, consulta, agente, mantenimiento (SKILL.md con version:)
migraciones/            Alembic, de 0001_base a 0024_llamada_atendida
tests/                  pytest con el proveedor fake (más de 900 funciones de test)
scripts/e2e_web.py      prueba de punta a punta por HTTP contra la web levantada
datos/                  normativa, documentos y expensas reales, facturas, evaluación (ver docs/fuentes.md)
docs/                   poc, resultados, costos, mantenimiento, evaluaciones/, diseno/ (spec de la web), observabilidad,
                        consigna, propuesta/ y desarrollo/ (bitácora, TODO y specs internas)
```

## 5. Puesta en marcha

Hace falta Docker con Compose v2. `make` es opcional: sin él, usar el comando equivalente del `Makefile`.

```bash
cp .env.example .env        # opcional: sin .env corre en modo demo, sin clave
docker compose up -d --build   # web, app, postgres, seaweedfs, mlflow
make test && make lint
```

El `.env` es opcional. Sin él, las conexiones apuntan a los servicios de Compose y la web arranca en modo demo:
`FAKE_GUIONADO`, `WEB_SELECTOR_USUARIOS` y `MANTENIMIENTO_DEMO` valen `true` salvo que el `.env` diga otra cosa.
Al arrancar, la web corre `consorcio sembrar-demo` (idempotente); con `SEMBRAR_DEMO=false` no lo hace. Una base
vacía se crea sola en head. Una base existente con un esquema viejo frena la web con el comando a correr
(`make db-actualizar`, después de `make respaldar`).

El proyecto de Compose se llama `iaa`. Los volúmenes `iaa_pgdata` e `iaa_seaweeddata` no dependen del nombre de la
carpeta.

| Servicio | Contenedor | Puerto | Para qué |
|---|---|---|---|
| `app` | `consorcio-app` | 127.0.0.1:8001, 8002 | CLI, tests, web a mano (8001) y API del login (8002). Corre `sleep infinity` y monta el repo en `/app` |
| `web` | `consorcio-web` | 127.0.0.1:8000 (`WEB_PUERTO`) | La web. Arranca con `docker compose up` y siembra la demo |
| `bot` (perfil `bot`) | `consorcio-bot` | — | `make bot` |
| `postgres` | `consorcio-postgres` | 5432 | Base `consorcio` y la de tests, `consorcio_test` |
| `seaweedfs` | `consorcio-seaweedfs` | 127.0.0.1:8333 | Bucket S3 de PDF originales |
| `mlflow` | `consorcio-mlflow` | 127.0.0.1:5000 | Trazas y métricas, sin login (ver `docs/observabilidad.md`) |

El código se monta como volumen, así que un cambio en Python se ve al reiniciar el proceso. Un cambio en
`pyproject.toml` pide `docker compose build`, y un cambio en `.env` pide `docker compose up -d --force-recreate app`.

**La web dentro de `app`, en el 8001**, con las variables solo para ese proceso:

```bash
docker compose exec -d -T \
  -e WEB_SELECTOR_USUARIOS=false -e WEB_SECRETO="$(python -c 'import secrets;print(secrets.token_urlsafe(32))')" \
  -e LLM_PROVIDER=anthropic -e LLM_MODEL=claude-haiku-5-5 -e LLM_MODEL_VISION=claude-haiku-5-5 \
  -e ANTHROPIC_API_KEY=... \
  app uvicorn --factory consorcio.web.app:crear_app --host 0.0.0.0 --port 8001
```

## 6. Configuración (`.env`)

`.env.example` documenta cada variable. Las principales:

| Variable | Default | Qué hace |
|---|---|---|
| `LLM_PROVIDER` | `fake` | `google_genai`, `anthropic`, `openai`, `openrouter`, `ollama` o `fake` |
| `LLM_MODEL`, `LLM_MODEL_VISION` | vacío (default de `config.py`) | Modelo de texto y de visión. Por corrida: `--proveedor`, `--modelo`, `--modelo-vision` |
| `*_API_KEY` | — | Clave del proveedor elegido. Solo en `.env` |
| `FAKE_GUIONADO` | `false` | Con `fake`, contesta con guion (`agente/guion_fake.py`) en vez de con esquemas vacíos |
| `TOPE_USD_MENSUAL` | `20` | Tope de gasto por mes calendario UTC, para todo el sistema; 0 = sin tope |
| `MEMORIA_MENSAJES`, `AGENTE_MAX_MENSAJE` | `6`, `2000` | Historial que ve el router y largo máximo de un mensaje |
| `OCR_UMBRAL_TEXTO_CHARS`, `OCR_UMBRAL_CONFIANZA` | `200`, `75` | Desde cuántos caracteres una página tiene texto; desde qué confianza Tesseract alcanza |
| `OCR_PAGINAS_MUESTRA`, `OCR_ESCALAR_A_VISION`, `OCR_DPI` | `3`, `true`, `200` | Muestra del clasificador, escalar a visión, resolución |
| `POSTGRES_URL` | `…@postgres:5432/consorcio` | Base de trabajo. Los tests usan `consorcio_test` |
| `MLFLOW_TRACKING_URI`, `MLFLOW_EXPERIMENT` | `http://mlflow:5000`, `consorcio-ingesta` | Vacío = sin MLflow |
| `CONSORCIO_POR_DEFECTO` | `mercedes-274` | Solo la CLI y la evaluación lo usan |
| `WEB_SELECTOR_USUARIOS` | `false` | `true` = entrar como usuario demo sin contraseña. Solo desarrollo |
| `WEB_SECRETO` | vacío | Firma las cookies: aleatorio y de 32 caracteres o más. Obligatorio con el selector apagado |
| `WEB_MAX_MB_PDF`, `WEB_SESION_HORAS` | `20`, `8` | Tamaño máximo de un PDF y duración de la sesión |
| `JWT_SECRETO` | vacío | Solo para la API JSON del login (`make api`) |
| `S3_ENDPOINT_URL`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET` | SeaweedFS local | Sin endpoint, la ingesta sigue sin guardar el crudo, con un warning |
| `MANTENIMIENTO_LLM_PROVIDER`, `MANTENIMIENTO_LLM_MODEL` | vacío (los de arriba) | Modelo del agente de mantenimiento. Necesita un proveedor con herramientas (Anthropic, Google u OpenAI) |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_NUMERO`, `URL_PUBLICA` | vacío | Llamada y SMS al proveedor. Sin las cuatro no aparece el botón "Llamar al proveedor". `URL_PUBLICA` es la dirección pública de la web (túnel o servidor) |
| `TWILIO_VOZ`, `NGROK_AUTHTOKEN` | `Polly.Lupe-Neural`, vacío | Voz de la llamada y token del túnel de ngrok |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHATS_PERMITIDOS` | vacío | Bot y lista blanca de chats |
| `DIR_PROCESADOS`, `DIR_ENTRADA` | `datos/procesados`, `datos/entrada` | Salidas de la ingesta y PDFs recibidos |

Los precios por millón de tokens, usados para el costo y el tope, están en `config.py`
(`PRECIOS_USD_POR_MILLON`). Un modelo sin precio no suma al tope.

## 7. Comandos

### Make

| Comando | Qué hace |
|---|---|
| `make build` / `up` / `down` / `logs` / `shell` | Imagen, servicios, logs, bash en `app` |
| `make test` / `make lint` | pytest sobre `consorcio_test` (la crea si falta) / `ruff check src tests` |
| `make ingestar PDF=... [METODO=auto\|texto\|tesseract\|vision]` | Tool 1 |
| `make preguntar Q="..."` | Tool 2: respuesta con cita verificada |
| `make calentar [Q="..."]` | Antes de la demo: verifica el ONNX y Ollama y manda una pregunta sin guardarla, para cargar Qwen |
| `make expensas QUE=resumen\|rubros\|gastos\|unidades [PERIODO=AAAA-MM] [UNIDAD=5-D] [TEXTO=...]` | Liquidaciones por SQL, sin modelo |
| `make evaluar-consultas [PARTICION=dev\|test\|todas] [CON_MODELO=1]` | recall@3 del buscador y, con modelo, calidad de las respuestas |
| `make evaluar-agente [PARTICION=dev\|test] [ROUTER=ambos\|modelo\|palabras] [DETALLE=1]` | Router del modelo contra uno por palabras clave, sobre los datos de `sembrar-demo`. Test pide `TEST_FINAL=1` |
| `make diagnosticar-agente [ARCHIVO=...] [COMPARAR=...]` | Causa de cada falla de una corrida de `evaluar-agente` en dev, sin modelo |
| `make evaluar-mantenimiento [METODO=baseline\|agente] [PARTICION=dev]` | Agente de mantenimiento contra el baseline sin modelo. Test pide `CONFIRMAR_TEST=1` |
| `make revisar-mantenimiento [FECHA=AAAA-MM-DD]` | Tarea diaria del mantenimiento: a mano o con un cron del host |
| `make evaluar-ocr PDF=... REF=...` | Compara la transcripción contra una referencia hecha a mano |
| `make web` / `web-logs` / `web-down` | Web en el 8000 |
| `make sembrar-demo` | Consorcios y usuarios inventados, idempotente |
| `make alta-consorcio NOMBRE=... DIRECCION=... ADMIN=mail [ID=...]` | Crea el consorcio e imprime la invitación del administrador |
| `make alta-unidades CONSORCIO=... CSV=...` | Carga unidades (`piso,depto[,uf][,porcentual]`) |
| `make api` | API JSON del login en http://127.0.0.1:8002/docs |
| `make bot` / `bot-logs` / `bot-down` | Telegram |
| `make gasto` | Gasto del mes contra el tope |
| `make borrar-trazas HASTA=AAAA-MM-DD [CONFIRMAR=1]` | Trazas de MLflow anteriores a esa fecha: sin `CONFIRMAR` solo las cuenta |
| `make consultas [ORIGEN=...] [CONSORCIO=...] [N=20]` | Últimas consultas registradas |
| `make consorcios` / `make asignar CHAT=... A=...` | Bases y chats de Telegram |
| `make respaldar` / `make restaurar [DUMP=...]` | Volcado de Postgres en `datos/respaldo/` (ignorado por git) |
| `make db-actualizar` | Lleva la base a head con o sin versión de Alembic, sin tocar datos. Respaldar antes |
| `make migrar` | Migra una base anterior al 26/10/2026 al esquema con consorcios |
| `make psql` | Consola de Postgres |

### CLI (`consorcio ...`, dentro de `app`)

`ingestar`, `clasificar`, `evaluar-ocr`, `preguntar`, `expensas`, `evaluar-consultas`, `evaluar-agente`,
`evaluar-mantenimiento`, `diagnosticar-agente`, `documentos`, `consorcios`, `administraciones`, `migrar`,
`actualizar-base`, `consultas`, `gasto`, `borrar-trazas`, `sembrar-demo`, `revisar-mantenimiento`,
`reiniciar-demo-mantenimiento`, `dibujar-grafo` y `bot`.
`consorcio <cmd> --help` muestra las opciones. Ejemplos:

```bash
docker compose exec app consorcio ingestar "datos/documentos/ACTA_MERCEDES_25-7-2024.pdf" --metodo vision
docker compose exec app consorcio ingestar "<pdf>" --paginas 1-5 --proveedor anthropic --modelo claude-haiku-5-5
docker compose exec app consorcio ingestar "<pdf>" --reusar-texto   # reestructura sin volver a pagar OCR/visión
docker compose exec app consorcio ingestar "<pdf>" --forzar         # reprocesa y reemplaza (también otro PDF del período)
docker compose exec app consorcio clasificar "<pdf>"                # solo la decisión del clasificador, sin modelo
docker compose exec app consorcio preguntar "¿Qué dice sobre el fondo de reserva?" --consorcio cabrera --json
docker compose exec app consorcio preguntar "..." --busqueda palabras   # baseline por palabras clave
docker compose exec app consorcio documentos --desactivar "ACTA_MERCEDES_25-7-2024"   # saca un doc del buscador
docker compose exec app consorcio administraciones --crear "NOMBRE"     # empresas administradoras y sus consorcios
docker compose exec app consorcio dibujar-grafo                         # mermaid de los grafos
```

## 8. Componentes

### 8.1 Ingesta (`ingesta/`, tool 1)

```
hash sha256 → ¿duplicado? → clasificar (sin modelo) ─┬→ extraer_texto      ─┐
                                                     ├→ extraer_tesseract  ─┼→ estructurar → guardar_disco → preparar_guardado → persistir
                                                     └→ extraer_vision     ─┘
```

- **`clasificador.py`:** decide sin modelo, página por página.
  - capa de texto de `OCR_UMBRAL_TEXTO_CHARS` caracteres o más → `texto`, gratis;
  - escaneo con confianza de Tesseract de `OCR_UMBRAL_CONFIANZA` o más → `tesseract`, gratis;
  - el resto → `vision`, con el modelo multimodal.
- **`estructurar.py`:** una llamada que devuelve título, tipo de documento, secciones, personas, organizaciones,
  direcciones, eventos, montos y datos sensibles. Los prompts están en `skills/ingesta/SKILL.md`.
- **`liquidacion.py`:** en las liquidaciones, el modelo extrae encabezado, rubros y gastos, y una regex parsea el
  prorrateo por unidad (unas 140 filas).
- **Freno a los bucles:**
  - toda llamada lleva `max_tokens` (16.000; visión 4.000);
  - `texto_degenerado()` manda a Tesseract las transcripciones en bucle;
  - hay un tope de llamadas por documento.
- **Resultado:** `final["estado"]` dice cómo terminó.
  - `procesado`;
  - `solo_disco`: con `--sin-persistir` o `--paginas`;
  - `duplicado`: ya estaba en ese consorcio y corta sin OCR ni modelo;
  - `en_proceso`: hay un candado `pg_try_advisory_lock`;
  - `periodo_duplicado`: ya hay una liquidación de ese período;
  - `tope_excedido`.
- **Documentos incompletos:** si falla `estructurar` y el documento queda sin secciones, se guarda con
  `estado='incompleto'`. Al subirlo de nuevo se reprocesa reusando el texto.
- **Qué deja:**
  - `datos/procesados/<archivo>-<hash>-<consorcio>[-pags-N-M]-<proveedor>-<modelo>/`, con `texto.md` y
    `extraccion.json`;
  - el PDF en S3, con la clave `<consorcio>/<sha256>.pdf`;
  - las filas en Postgres (§9) y un run en MLflow.

### 8.2 Consulta (`consulta/`, tool 2)

```
buscar (Postgres tsvector 'spanish', sin modelo) → extraer (≤ 3 citas textuales) → verificar → redactar
```

- **`buscador.py`:** busca con `tsvector` en español sobre el título, el tema y el resumen de `secciones`, solo en
  documentos `activo=true` del consorcio. El baseline es `--busqueda palabras`.
- **`extraer`:** el modelo devuelve hasta 3 citas textuales con su documento y página, más `puede_responder`.
- **`verificar`:** cada cita tiene que aparecer textualmente, una vez normalizada, en las páginas originales. Las
  que no aparecen se descartan; si no queda ninguna, deriva.
- **`redactar`:** una segunda llamada que ve solo la pregunta y las citas verificadas.
- **`verificar_respuesta`:** la piden el agente y la evaluación.
  - ningún número del texto libre puede faltar en las citas o las fuentes;
  - hay una cuota de palabras ajenas del 25 %, sin contar las de la pregunta;
  - la página se calcula desde el texto.
- **`evaluar.py`:** recall@k y calidad de las respuestas contra `datos/evaluacion/preguntas.csv`. Los resultados
  están en `docs/evaluaciones/`.

### 8.3 Agente (`agente/`)

- **Entrada:** `atender(mensaje, identidad, conversacion_id, canal)`. Nunca propaga excepciones.
- **Grafo:** `preparar` (sin modelo: conversación, mensaje y tope) → `router` (una llamada; `SalidaRouter` plana,
  con intención, pregunta reescrita, período, unidad, filtros y título/detalle del reclamo) → flujo → `registrar`.
- **Flujos** (`nodos.py`, registrados en `registro.py`):
  - `reglamento` y `documentos` → tool 2;
  - `expensas` → SQL;
  - `reclamo` → solicitud pendiente;
  - `derivar` → solicitud;
  - `fuera_de_alcance` → mensaje de bienvenida.
- **Otros módulos:**
  - `bandeja.py`: solicitudes, aprobación y resolución;
  - `memoria.py`: conversaciones;
  - `certeza.py`: medidor de 0 a 1 calculado en código;
  - `revision.py`: la administración califica las respuestas;
  - `panel.py` y `ficha.py`: vistas por consorcio;
  - `semilla.py`: datos de `sembrar-demo`.
- **Prompt:** `skills/agente/SKILL.md` (0.1.5). La consulta usa `skills/consulta/SKILL.md` (0.4.0) y la ingesta
  `skills/ingesta/SKILL.md` (0.2.0).

### 8.4 Web (`web/`)

FastAPI con Jinja y htmx. Es cliente de las tools y del agente. Para entrar hace falta sesión; sin ella, todo
redirige a `/entrar`, salvo `/salud`, `/entrar`, `/registro` y los estáticos.

| Ruta | Quién | Qué |
|---|---|---|
| `/entrar`, `/salir`, `/registro?token=` | todos | Login con mail y contraseña; alta desde una invitación |
| `/consorcios`, `/panel` | con membresía | Elegir consorcio y fichas; panel de quien administra varios |
| `/consorcios/nuevo` | quien puede crear consorcios | Alta de un consorcio; quien lo crea queda como administración |
| `/chat`, `/chat/mensaje`, `/chat/feedback`, `/chat/elevar` | vecinos | Chat con el agente, opinión sobre la respuesta y "Pasar a la administración" |
| `/mis-solicitudes` | vecinos | Reclamos y derivaciones propios, con la respuesta |
| `/documentos`, `/documentos/cargas` | todos (cargar: administración) | Listado; carga de hasta 10 PDFs en segundo plano con polling |
| `/documentos/{id}/pdf` | miembros del consorcio | El PDF original, desde el bucket; de otro consorcio da 404 |
| `/avisos` | vecinos y consejo | Avisos de visitas de mantenimiento, con marca de leído |
| `/mantenimiento/tareas`, `/planes`, `/proveedores`, `/agenda`, `/calendario` | administración | Tareas con su conversación, mantenimientos programados, proveedores y sus links, horario de visitas y calendario |
| `/mantenimiento/consejo` | consejo | Solo lectura: programados, próximas visitas, lo realizado y el cumplimiento de los proveedores |
| `/proveedor/{token}`, `/proveedor/pedido/{token}` | proveedor, sin cuenta | Portal con sus pedidos y el chat de cada uno; el link por tarea abre solo esa tarea |
| `/twilio/llamadas/{token}/…` | Twilio | Webhooks de la llamada, públicos y con firma verificada |
| `/bandeja`, `/bandeja/{id}/aprobar\|editar\|rechazar\|resolver` | administración | Solicitudes pendientes |
| `/revisar`, `/revisar/{turno_id}` | administración | Calificar respuestas del agente |
| `/consultar` | administración | Consultas sobre los documentos (k=5, sin crear solicitud) |
| `/invitaciones`, `/invitaciones/{id}/anular` | administración | Links de invitación (el token se ve una sola vez) |
| `/crm` | `usuarios.plataforma` | Métricas agregadas entre consorcios; el resto recibe 404 |
| `/salud` | todos | Chequeo de vida |

- **Seguridad:**
  - todo POST lleva CSRF;
  - CSP `default-src 'self'`, sin script ni style en línea;
  - la cookie es firmada con `WEB_SECRETO` y lleva `Secure` cuando el selector está apagado;
  - rol y membresía se resuelven en cada pedido.
- **`cargas.py`:** una cola con una sola hebra en el proceso web. Sirve para una sola instancia, y un reinicio
  pierde lo pendiente.

### 8.5 Login (`auth/`)

- **Cuentas:**
  - `cuentas.py` autentica, con bloqueo por intentos (`accesos`), y gestiona invitaciones;
  - en la base se guarda solo el hash del token;
  - `seguridad.py` hace Argon2 y JWT.
- **API JSON** (`make api`): `/login`, `/yo`, `/invitaciones`, `/registro`, `/{consorcio_id}/unidades` y `/salud`.
- **Alta por terminal:** `alta.py` (`make alta-consorcio`, `make alta-unidades`).
- **Frontera con el resto:** al sistema solo le llega un `sujeto_externo`, que
  `identidad.resolver_identidad(sujeto_externo, consorcio_id)` convierte en `Identidad` (rol principal y UF
  propias). Si no hay membresía, lanza `SinMembresia`. Ver `src/consorcio/auth/LEEME.md`.

### 8.6 Costos, tope y observabilidad

- **`llm.Contador`:** cuenta llamadas, tokens, segundos y USD por nodo. Se guarda en `llamadas_modelo`, en
  `extraccion.json` y en MLflow.
- **`gastos_modelo`:** libro de solo inserción con toda llamada real. `tope.py` lo suma contra `TOPE_USD_MENSUAL`.
  - corta el chat web y toda carga de PDF;
  - Telegram, la CLI y la evaluación cuentan, pero no se frenan;
  - se chequea antes de cada corrida, así que no reemplaza al tope de la consola del proveedor.
- **MLflow** (http://localhost:5000, experimento `consorcio-ingesta`): runs con métricas y trazas GenAI de
  LangGraph. Qué se guarda y quién lo ve está en `docs/observabilidad.md`.
- **Costo medido** con Claude Haiku 5.5: unos 0,0009 USD y 2,7 s por consulta con cita, y 0,00076 USD por mensaje
  de un proveedor al agente de mantenimiento. Los números están en `docs/resultados.md` §2, y la proyección mensual, en
  `docs/costos.md`.

### 8.7 Mantenimiento (`mantenimiento/`)

El diseño completo, con estados, plazos y pantallas, está en `docs/mantenimiento.md`.

- **Revisión diaria** (`revision_diaria.py`, `make revisar-mantenimiento`): sin modelo, salvo el pedido de cada tarea
  nueva. Crea una tarea por vencimiento, manda recordatorios y escala lo que no avanza. Correrla dos veces el mismo
  día no duplica nada. Se corre a mano o con un cron del host; en la demo, desde el botón "Correr revisión".
- **Agente coordinador** (`coordinador.py`, `herramientas.py`): un grafo de LangGraph aparte del agente de los
  vecinos, con su skill (`skills/mantenimiento/SKILL.md`, 0.4.0). Conversa con el proveedor y usa herramientas para
  ver horarios libres, verificar uno, confirmar la visita, registrar una cancelación, pasar a la administración o
  escalar. Hasta 5 herramientas por mensaje.
- **Lo que decide el código:** las fechas válidas (`agenda.py`: horario de visitas, feriados, duración y tolerancia),
  los estados, los destinatarios de los avisos y el próximo vencimiento. El modelo redacta e interpreta, y devuelve
  salidas estructuradas.
- **Aprobación humana:** con el interruptor prendido, las fechas y los avisos esperan la aprobación de la
  administración. Lo escalado aparece en la Bandeja y en el Panel (`integracion.py`).
- **Avisos** (`avisos.py`): con la visita confirmada, el modelo escribe un texto corto y el código le agrega el bloque
  fijo con el día, el horario y quién da el acceso. Si el modelo falla, sale una plantilla.
- **Cierre** (`cierre.py`): la administración cuenta en texto libre cómo fue la visita, el agente lo interpreta
  (realizada, no vino, no pudo entrar, parcial o requiere seguimiento) y se puede adjuntar un comprobante.
- **Portal del proveedor** (`portal.py`): sin cuenta, por un link permanente por proveedor o un link por tarea. En la
  base va solo el hash del token.
- **Twilio** (`llamadas.py`, opcional): llamada al proveedor con el horario ofrecido y SMS con el link de la tarea.
- **Demo:** `make sembrar-demo` crea proveedores y mantenimientos programados en Palmeras y Robles. En
  Mantenimiento > Tareas, "Correr revisión" corre la revisión diaria en la fecha elegida y "Reiniciar demo" borra las
  tareas. Los dos botones aparecen solo con `WEB_SELECTOR_USUARIOS=true`.

### 8.8 Telegram (`canales/telegram.py`)

Está congelado hasta terminar la web. Usa long polling y las mismas tools, sin router (ver §12).

## 9. Modelo de datos

El esquema se versiona con Alembic (`migraciones/versions/0001` a `0024`). `crear_tablas()` sube a head solo una
base vacía; con otra frena y dice qué comando correr (`make db-actualizar`). Nunca se edita una revisión ya
aplicada: se agrega una nueva y se comprueba con `alembic check`.

| Grupo | Tablas |
|---|---|
| Consorcios | `consorcios`, `administraciones`, `chats` (Telegram → consorcio) |
| Documentos | `documentos` (`consorcio_id`, `sha256`, `crudo_clave`, `estado`, `activo`), `paginas`, `secciones` |
| Entidades | `personas`, `organizaciones`, `direcciones`, `eventos`, `unidades`, `montos`, `datos_sensibles` (`sensible=true`) |
| Expensas | `liquidaciones`, `liquidacion_rubros`, `liquidacion_gastos`, `liquidacion_unidades` |
| Usuarios | `usuarios` (Argon2, `activo`, `plataforma`), `unidades_funcionales`, `membresias` (rol: `administracion`, `consejo`, `propietario`, `inquilino`), `invitaciones`, `accesos` |
| Agente | `conversaciones`, `mensajes` (texto), `turnos` (solo métricas, certeza), `solicitudes` (derivaciones y reclamos), `revisiones` |
| Mantenimiento | `proveedores`, `planes_mantenimiento`, `planes_unidades`, `horarios_visitas`, `tareas`, `tareas_eventos`, `avisos`, `avisos_lecturas`, `links_proveedor`, `links_tarea`, `llamadas_proveedor`, `ajustes_mantenimiento` |
| Costos | `consultas`, `llamadas_modelo`, `gastos_modelo`, `cargas` |

El id de un documento es `<consorcio>:<hash>`, así que el mismo PDF en dos consorcios da dos documentos
independientes. `unidades_funcionales` son las unidades reales del consorcio; `unidades` son las que se extraen
de los documentos.

## 10. Pruebas

### 10.1 Unitarias e integración (pytest)

```bash
make test       # = docker compose exec -e POSTGRES_URL=.../consorcio_test app pytest -q
make lint
```

- **Base:** corren con el proveedor `fake`, sin tokens, sobre `consorcio_test`. Solo se permiten bases
  descartables (`BASES_DESCARTABLES`), porque varios tests borran la base.
- **S3:** `test_crudos.py` y parte de `test_duplicados.py` necesitan SeaweedFS y las variables `S3_*`; sin ellas
  se saltean. Para correr todo, sin salteados:

  ```bash
  docker compose exec -T \
    -e POSTGRES_URL=postgresql+psycopg://consorcio:consorcio@postgres:5432/consorcio_test \
    -e S3_ENDPOINT_URL=http://seaweedfs:8333 -e S3_ACCESS_KEY=consorcio -e S3_SECRET_KEY=consorcio123 \
    app sh -c "ruff check src tests && pytest -q"
  ```

- **Resultados y tiempos:**
  - la suite completa dio 943 passed y 0 skipped el 25/11, en unos 7 minutos. Desde entonces se sumaron los tests
    del mantenimiento y del PDF de documentos, así que hoy son más y tarda más;
  - con poca RAM, correrla en dos partes (`tests/test_[a-l]*.py` y `tests/test_[m-z]*.py`).
- **Qué cubre cada grupo:**
  - **ingesta y almacén:** `test_ingesta`, `test_duplicados`, `test_crudos`, `test_almacen`, `test_migraciones`;
  - **consultas y modelo:** `test_consulta`, `test_llm`;
  - **agente:** `test_agente`, `test_bandeja`, `test_calidad`, `test_elevar`, `test_arreglos_qa`, `test_evaluar_agente`;
  - **web y seguridad:** `test_web`, `test_web_seguridad`, `test_login_web`, `test_invitaciones_web`,
    `test_aislamiento` (nada cruza entre consorcios);
  - **login y altas:** `test_auth`, `test_alta`, `test_identidad`, `test_administraciones`;
  - **CRM, tope y observabilidad:** `test_crm`, `test_crm_web`, `test_tope`, `test_observabilidad`,
    `test_datos_personales`;
  - **mantenimiento:** los 17 archivos `test_mantenimiento_*` (agenda, revisión, coordinador, portal, avisos, cierre,
    llamadas, trazas y evaluación);
  - **otros:** `test_recorrido` (recorre todas las pantallas con los datos demo y el fake guionado), `test_semilla`,
    `test_telegram`, `test_entorno`.

### 10.2 Evaluación de consultas

- `make evaluar-consultas PARTICION=dev` mide el recall@3 del buscador (`tsvector` contra palabras clave), sin modelo.
- Con `CON_MODELO=1` y `PARTICION=test` mide además la calidad de las respuestas y deja
  `docs/evaluaciones/<fecha>-consultas-test.json`, que es lo que muestra el CRM.
- Evaluación del agente: `make sembrar-demo` y después `make evaluar-agente PARTICION=dev`. El plan está fijado en
  `docs/evaluaciones/2026-11-21-plan-agente.md`: test se corre una sola vez, con `TEST_FINAL=1`.
- Evaluación del mantenimiento: `make evaluar-mantenimiento METODO=agente` contra `METODO=baseline`, sobre los casos
  de `datos/mantenimiento/`. El plan está en `docs/evaluaciones/2026-12-01-plan-mantenimiento.md`, y la corrida única
  en test, en `2026-12-02-mantenimiento-test.md`.

### 10.3 Punta a punta por HTTP (`scripts/e2e_web.py`)

Hace lo mismo que un navegador, solo con la biblioteca estándar:

1. entra como administración;
2. sube los PDFs de una carpeta (todos juntos; si pasan de 10, la web responde 422 y se mandan en lotes);
3. espera a que termine la cola;
4. hace cada pregunta de `preguntas.csv`: las de rol `vecino` por `/chat` y las demás por `/consultar`;
5. guarda `resultados-<ronda>.json`.

```bash
# web levantada en el 8001 con un modelo real (§5) y usuarios creados con membresía en el consorcio
E2E_CLAVE=... python -u scripts/e2e_web.py ronda1
E2E_CLAVE=... python -u scripts/e2e_web.py ronda2 --sin-carga
```

| Variable | Default |
|---|---|
| `E2E_BASE` | `http://127.0.0.1:8001` |
| `E2E_DOCS` | `datos/entrada/doc-manzanares`. Ignorada por git: los PDFs y `evaluacion/preguntas.csv` no vienen con el repo |
| `E2E_CONSORCIO` | `manzanares` |
| `E2E_ADMIN`, `E2E_VECINO` | usuarios de prueba de administración y vecino |
| `E2E_CLAVE` | contraseña de ambos (obligatoria) |

El método, los criterios y los resultados de las rondas 1 a 5 están en
`docs/evaluaciones/2026-11-24-manzanares.md`.

## 11. Probarlo por la web

Sin clave ni datos reales alcanza con `docker compose up -d` (ver "Levantarlo en cualquier compu"). Sin `.env`, la
web ya arranca con estos valores; si el `.env` los define, mandan los del `.env`:

```bash
LLM_PROVIDER=fake
FAKE_GUIONADO=true           # sin esto, el fake deriva casi todo
WEB_SELECTOR_USUARIOS=true   # usuarios demo sin contraseña; solo desarrollo, nunca expuesto a una red
```

La web corre `sembrar-demo` al arrancar (sin modelo, sin bucket y sin `datos/`). Con una base de antes de la
última migración: `make respaldar`, `make db-actualizar` y `docker compose up -d web`.

`sembrar-demo` crea dos consorcios inventados, `demo-palmeras` y `demo-robles`, cada uno con reglamento, acta, dos
liquidaciones, tres proveedores y cuatro mantenimientos programados. Se puede correr de nuevo sin duplicar nada: una
base sembrada antes del módulo de mantenimiento necesita correrlo otra vez para tenerlo. Salvo el de plataforma, los
usuarios también entran con `<usuario>@demo.test` y la contraseña `demo-consorcio-2026`:

| Usuario | Qué ve |
|---|---|
| `demo-admin-palmeras` | Administración de Palmeras: bandeja, carga de PDF, consultar, revisar, invitar |
| `demo-prop-palmeras` | Propietario de la UF 3 de Palmeras: chat, documentos y sus solicitudes |
| `demo-prop-robles` | Propietario de la UF 1 de Robles: lo mismo, en otro consorcio |
| `demo-multi` | Propietario en Palmeras y administración en Robles: elige consorcio al entrar |
| `demo-admin-dos` | Administración de Palmeras y de Robles: va al Panel de los dos |
| `demo-consejo` | Consejo de Palmeras y de Robles: avisos y la vista de mantenimiento del consejo |
| `demo-plataforma` | Equipo de plataforma, sin membresías: va directo a `/crm` |

**Para probar el asistente:**

1. preguntar por el reglamento o las expensas;
2. pedir un listado de documentos;
3. cargar un reclamo;
4. aprobarlo desde la bandeja con el administrador;
5. ver la respuesta en "Mis solicitudes".

**Para probar el mantenimiento:**

1. entrar como administración de Palmeras e ir a Mantenimiento > Tareas;
2. "Reiniciar demo" y después "Correr revisión": se crea la tarea del ascensor y sale el pedido al proveedor;
3. en Proveedores, generar el link del proveedor y abrirlo en una ventana de incógnito;
4. chatear como proveedor hasta acordar una fecha. Con el interruptor de aprobación prendido, la fecha y el aviso
   esperan que la administración los apruebe desde la tarea; después se ven en el calendario y en Avisos.

Los documentos demo no tienen PDF guardado, así que en `/documentos` no se pueden abrir. Para ver un PDF, cargar uno
desde la web con el bucket configurado (`S3_ENDPOINT_URL`).

**Cuentas reales.** Una cuenta real se crea desde una invitación:

- la del administrador sale de `make alta-consorcio`;
- las demás, de `/invitaciones` o de la API.

Con `WEB_SELECTOR_USUARIOS=false`, la web exige `WEB_SECRETO`. Las cookies llevan `Secure`: los navegadores las
aceptan en `http://127.0.0.1`, pero fuera de la máquina local hace falta HTTPS.

### Ver las trazas en MLflow

MLflow guarda una traza por cada mensaje del chat, cada consulta y cada ingesta, con el texto de cada paso. Desde
el 28/11 ese texto se guarda con los datos personales tapados (`[MAIL]`, `[DNI]`, `[NOMBRE]`…); las trazas
anteriores se borran con `make borrar-trazas`. Qué guarda, quién lo puede ver, la decisión de privacidad del
grupo y lo que no se tapa están en [`docs/observabilidad.md`](docs/observabilidad.md). Lo levanta
`docker compose up -d`, y se publica solo en la máquina local porque no pide usuario ni contraseña.

1. Abrir http://127.0.0.1:5000 y entrar a **Experiments → consorcio-ingesta → Traces**. Cada mensaje del chat es
   una traza; la columna **Session** dice de qué conversación es, y filtrar por esa sesión muestra la charla
   completa.
2. Desde un mensaje: `turnos.mlflow_traza_id` es el **Trace ID** de su traza. Con `make psql`:
   `select id, resultado, mlflow_traza_id from turnos order by id desc limit 5;`
3. Los runs del mismo experimento tienen las métricas de cada corrida: tokens, costo y segundos.

**En un Codespace**, el puerto 5000 se abre desde la pestaña **Puertos**, con el ícono del globo, y queda
privado. Escribir a mano la dirección `*.app.github.dev`, o usar una pestaña vieja después de reiniciar el
Codespace, da HTTP 401. MLflow además rechaza esa dirección si no está entre sus hosts permitidos: hace falta
un `docker-compose.override.yml` local, que no se sube, y después `docker compose up -d mlflow`:

```yaml
# Solo para Codespaces (no se sube): que MLflow acepte la dirección *.app.github.dev
services:
  mlflow:
    environment:
      MLFLOW_SERVER_ALLOWED_HOSTS: "mlflow,mlflow:5000,localhost,localhost:5000,127.0.0.1,127.0.0.1:5000,*.app.github.dev"
      MLFLOW_SERVER_CORS_ALLOWED_ORIGINS: "http://localhost:5000,http://127.0.0.1:5000,https://*.app.github.dev"
```

## 12. Probarlo por Telegram

Telegram está congelado hasta terminar la web: no usa el router.

**Qué hace:**

- un PDF adjunto dispara la ingesta;
- un texto o `/preguntar` va a la consulta;
- `/expensas` consulta las liquidaciones por SQL y `/documentos` lista los documentos.

**Cómo se levanta:**

```bash
# 1. Crear el bot con @BotFather y poner el token en .env (TELEGRAM_BOT_TOKEN=...). El token no va al repo.
make bot && make bot-logs
# 2. Mandar /start: contesta la ayuda y el id del chat. Ponerlo en TELEGRAM_CHATS_PERMITIDOS
#    (vacío = responde a cualquiera, solo para probar) y recrear:
docker compose --profile bot up -d --force-recreate bot
```

**Bases y pedidos:**

- Cada chat tiene su propia base: la primera vez se crea un consorcio vacío, `chat-<id>` o `grupo-<id>`.
- `make asignar CHAT=<id> A=<consorcio>` hace que varios números compartan un consorcio.
- Los pedidos se atienden de a uno, y las consultas quedan en `consultas` con `origen=telegram`.
- En los grupos, el *privacy mode* de BotFather impide que el bot vea los mensajes comunes. Se puede desactivar
  con `/setprivacy` o usar `/preguntar ...`.

## 13. Entornos existentes y traspaso

**Si recibís el proyecto.** Para probarlo sin reingestar nada, porque la ingesta completa con una cuota gratuita
lleva horas:

```bash
cp .env.example .env
docker compose build && docker compose up -d
make restaurar          # sobre una base vacía: carga el último datos/respaldo/postgres-<fecha>.sql
make db-actualizar      # sirve para cualquier volcado, tenga o no versión de Alembic
make test && make lint
make expensas QUE=rubros PERIODO=2026-07
make evaluar-consultas PARTICION=dev
```

- **Volcado:** está fuera de git, porque tiene datos personales, y se comparte por fuera.
- **`make restaurar`:** no reinicia `alembic_version`, así que tiene que ir sobre una base vacía.
- **Modelo real:** hace falta una clave en `.env`. La opción gratuita es Ollama cloud (`LLM_PROVIDER=ollama`,
  `LLM_MODEL=gpt-oss:120b`, `LLM_MODEL_VISION=gemma4:31b`, un pedido a la vez).
- **Cuotas:** la gratuita de Gemini es de 20 pedidos por día y por modelo, y no alcanza para una evaluación. Con
  una clave paga, Claude Haiku 5.5 fue la mejor relación entre calidad y costo.

**Base anterior al 01/11.** Desde el 01/11 el esquema va con Alembic, y hasta migrar, la app, la web y el bot
frenan con un error que indica el comando:

```bash
docker compose build && docker compose up -d
make respaldar
make migrar            # solo si la base es anterior al 26/10
make db-actualizar
```

**Neo4j.** Se quitó el 01/11. Un entorno viejo conserva el contenedor `consorcio-neo4j` y el volumen
`<proyecto>_neo4jdata`. Se borran a mano con `docker rm -f consorcio-neo4j` y `docker volume rm <proyecto>_neo4jdata`,
y lo que tenga el volumen no se puede recuperar. No se pierde nada que use el agente, porque las entidades están en
Postgres.

**Windows sin `make`.** Usar el comando del `Makefile`, por ejemplo
`docker compose exec app consorcio ingestar "ruta.pdf" --metodo auto`. Con Git Bash, anteponer `MSYS_NO_PATHCONV=1`
a los `docker compose exec` que llevan rutas.

## Integrantes

- Lucas Chicco
- Jessica Sandagorda
- Daniela Volpellier
- Joaquin Rodriguez Kalmbach
