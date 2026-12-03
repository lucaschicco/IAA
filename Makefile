# Atajos para trabajar con Docker. Requiere .env (copiar de .env.example).
COMPOSE = docker compose
RUN = $(COMPOSE) exec app
# Base propia de los tests: varios la borran, y solo corren sobre esta (BASES_DESCARTABLES)
TEST_POSTGRES_URL = postgresql+psycopg://consorcio:consorcio@postgres:5432/consorcio_test

.PHONY: build up down logs shell ingestar preguntar calentar expensas evaluar-consultas evaluar-agente evaluar-mantenimiento diagnosticar-agente test lint evaluar-ocr psql bot bot-logs bot-down respaldar restaurar consorcios asignar migrar consultas

build:        ## Construye la imagen de la app
	$(COMPOSE) build

up:           ## Levanta app, postgres, seaweedfs y mlflow
	$(COMPOSE) up -d

down:         ## Baja todo (los datos quedan en los volúmenes)
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail=100

shell:        ## Bash dentro del contenedor de la app
	$(RUN) bash

ingestar:     ## make ingestar PDF="datos/documentos/archivo.pdf" [METODO=auto|texto|tesseract|vision]
	$(RUN) consorcio ingestar "$(PDF)" --metodo $(or $(METODO),auto)

evaluar-ocr:  ## Compara la transcripción de un PDF contra un .md de referencia
	$(RUN) consorcio evaluar-ocr "$(PDF)" "$(REF)" --metodo $(or $(METODO),auto)

preguntar:    ## make preguntar Q="¿Puedo tener dos autos en mi cochera?"
	$(RUN) consorcio preguntar "$(Q)"

calentar:     ## Antes de la demo: verifica ONNX y Ollama y carga Qwen con una pregunta. make calentar [Q="¿...?"]
	$(RUN) consorcio calentar $(if $(Q),"$(Q)")

expensas:     ## make expensas QUE=rubros PERIODO=2026-07  (QUE=resumen|rubros|gastos|unidades)
	$(RUN) consorcio expensas $(or $(QUE),resumen) $(if $(PERIODO),--periodo $(PERIODO)) $(if $(UNIDAD),--unidad "$(UNIDAD)") $(if $(TEXTO),--texto "$(TEXTO)")

evaluar-consultas:  ## make evaluar-consultas [PARTICION=dev|test|todas] [CON_MODELO=1]
	$(RUN) consorcio evaluar-consultas datos/evaluacion/preguntas.csv --particion $(or $(PARTICION),dev) $(if $(CON_MODELO),--con-modelo) --sin-detalle

evaluar-agente:  ## make evaluar-agente [PARTICION=dev] [ROUTER=ambos|modelo|palabras] [DETALLE=1] [PAUSA=segundos]; test pide TEST_FINAL=1
	$(RUN) consorcio evaluar-agente datos/evaluacion/mensajes_agente.csv --particion $(or $(PARTICION),dev) --router $(or $(ROUTER),ambos) $(if $(TEST_FINAL),--test-final) $(if $(DETALLE),,--sin-detalle) $(if $(PAUSA),--pausa $(PAUSA))

evaluar-mantenimiento:  ## make evaluar-mantenimiento [METODO=baseline|agente] [PARTICION=dev]; test pide CONFIRMAR_TEST=1; CONVERSACIONES=1 [REPETICIONES=N]: los guiones, sobre la base de tests
	$(if $(CONVERSACIONES),$(COMPOSE) exec -e POSTGRES_URL=$(TEST_POSTGRES_URL) app consorcio evaluar-mantenimiento --conversaciones $(if $(REPETICIONES),--repeticiones $(REPETICIONES)),$(RUN) consorcio evaluar-mantenimiento --metodo $(or $(METODO),baseline) --particion $(or $(PARTICION),dev) $(if $(CONFIRMAR_TEST),--confirmar-test))

diagnosticar-agente:  ## make diagnosticar-agente [ARCHIVO=docs/evaluaciones/...json] [ROUTER=modelo|palabras] [COMPARAR=corrida-anterior.json]
	$(RUN) consorcio diagnosticar-agente $(ARCHIVO) --router $(or $(ROUTER),modelo) $(if $(COMPARAR),--comparar $(COMPARAR))

test:
	$(COMPOSE) exec postgres sh -c 'createdb -U "$$POSTGRES_USER" consorcio_test 2>/dev/null || true'
	$(COMPOSE) exec -e POSTGRES_URL=$(TEST_POSTGRES_URL) app pytest -q

lint:
	$(RUN) ruff check src tests

bot:          ## Levanta el bot de Telegram (necesita TELEGRAM_BOT_TOKEN en .env)
	$(COMPOSE) --profile bot up -d bot

bot-logs:
	$(COMPOSE) logs -f --tail=100 bot

bot-down:
	$(COMPOSE) --profile bot stop bot

.PHONY: web web-logs web-down sembrar-demo revisar-mantenimiento gasto borrar-trazas

web:          ## Levanta la web de pruebas en http://127.0.0.1:8000 (ver WEB_* en .env)
	$(COMPOSE) --profile web up -d web

web-logs:
	$(COMPOSE) logs -f --tail=100 web

web-down:
	$(COMPOSE) --profile web stop web

sembrar-demo: ## Crea los consorcios y usuarios inventados de la web (idempotente)
	$(RUN) consorcio sembrar-demo

revisar-mantenimiento: ## Tarea diaria del mantenimiento. make revisar-mantenimiento [FECHA=AAAA-MM-DD]
	$(RUN) consorcio revisar-mantenimiento $(if $(FECHA),--fecha $(FECHA))

# ---- Login (src/consorcio/auth/, de Lucas)
.PHONY: alta-consorcio alta-unidades api

alta-consorcio: ## make alta-consorcio NOMBRE="Mercedes 274" DIRECCION="..." ADMIN=mail [ID=mercedes-274]: imprime la invitación del admin
	$(RUN) python -m consorcio.auth.alta consorcio --nombre "$(NOMBRE)" --direccion "$(DIRECCION)" --admin-email "$(ADMIN)" $(if $(ID),--id $(ID))

alta-unidades: ## make alta-unidades CONSORCIO=mercedes-274 CSV=datos/unidades/unidades.csv (piso,depto[,uf][,porcentual])
	$(RUN) python -m consorcio.auth.alta unidades --consorcio-id "$(CONSORCIO)" --csv "$(CSV)"

api:          ## API JSON del login en http://127.0.0.1:8002/docs (necesita JWT_SECRETO en .env; 8001 es de la web demo)
	$(RUN) uvicorn consorcio.auth.app:app --host 0.0.0.0 --port 8002 --reload

gasto:        ## Gasto en modelos del mes contra el tope
	$(RUN) consorcio gasto

borrar-trazas: ## make borrar-trazas HASTA=AAAA-MM-DD [CONFIRMAR=1]: trazas de MLflow anteriores a ese día; sin CONFIRMAR solo cuenta
	$(RUN) consorcio borrar-trazas --hasta "$(HASTA)" $(if $(CONFIRMAR),--confirmar)

respaldar:    ## Vuelca Postgres a datos/respaldo/postgres-<fecha>.sql (para pasar la base ya cargada)
	$(COMPOSE) exec -T postgres pg_dump -U consorcio -d consorcio --clean --if-exists --no-owner > datos/respaldo/postgres-$$(date +%Y-%m-%d).sql

restaurar:    ## make restaurar [DUMP=datos/respaldo/postgres-2026-10-26.sql]: carga el volcado en el Postgres local
	$(COMPOSE) exec -T postgres psql -U consorcio -d consorcio -q < $(or $(DUMP),$(lastword $(sort $(wildcard datos/respaldo/postgres-*.sql))))

consultas:    ## Últimas consultas de cualquier canal. make consultas ORIGEN=telegram
	$(RUN) consorcio consultas $(if $(ORIGEN),--origen $(ORIGEN)) $(if $(CONSORCIO),--consorcio $(CONSORCIO)) --ultimas $(or $(N),20)

consorcios:   ## Lista las bases (consorcios) y los chats asignados. make asignar CHAT=123 A=demo
	$(RUN) consorcio consorcios

asignar:      ## make asignar CHAT=<id de chat> A=<consorcio>: ese número/grupo pasa a usar esa base
	$(RUN) consorcio consorcios --asignar-chat $(CHAT) --a $(A)

migrar:       ## Migra una base anterior al 26/10/2026 al esquema con consorcios (idempotente)
	$(RUN) consorcio migrar

.PHONY: db-actualizar

db-actualizar:   ## Lleva la base a head, con o sin versión de Alembic, sin tocar datos. Respaldar antes
	$(RUN) consorcio actualizar-base

psql:         ## Consola de Postgres
	$(COMPOSE) exec postgres psql -U consorcio -d consorcio
