"""Configuración central, leída de variables de entorno / .env.

Todo lo que el sistema necesita decidir "desde afuera" (proveedor de modelo,
umbrales del OCR, conexiones) vive acá. El resto del código no lee os.environ.
"""
from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ_REPO = Path(__file__).resolve().parents[2]

# Modelo por defecto de cada proveedor cuando LLM_MODEL está vacío.
MODELOS_POR_DEFECTO = {
    "google_genai": "gemini-2.5-flash",
    "anthropic": "claude-haiku-5-5",  # Opus cuesta 40 veces más: una carga de PDF podía comerse el tope
    "openai": "gpt-5",
    # Endpoints compatibles con OpenAI: el modelo se elige con LLM_MODEL según el catálogo de cada uno
    "openrouter": "google/gemini-2.5-flash",
    "ollama": "gpt-oss:120b",  # texto; para visión usar LLM_MODEL_VISION=gemma4:31b
    "fake": "fake",
}

# USD por millón de tokens (entrada, salida). Alimenta la sección de costos del informe.
# Actualizar cuando cambie el proveedor o el modelo; los valores no verificados van en None.
PRECIOS_USD_POR_MILLON: dict[str, tuple[float | None, float | None]] = {
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-3.5-flash-lite": (0.30, 2.50),  # capa paga, aistudio.google.com/docs/pricing (29/11/2026)
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "gpt-5": (None, None),
    "fake": (0.0, 0.0),
}


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=RAIZ_REPO / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Modelo
    llm_provider: str = "fake"
    llm_model: str = ""
    llm_model_vision: str = ""
    # Modelo del mantenimiento; vacíos, los del sistema
    mantenimiento_llm_provider: str = ""
    mantenimiento_llm_model: str = ""
    # Muestra las herramientas de la demo del mantenimiento (correr la revisión, reiniciar) sin abrir el acceso a la web
    mantenimiento_demo: bool = False
    # Llamada al proveedor (mantenimiento/llamadas.py). Sin las cuatro primeras, no se ofrece llamar
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_numero: str = ""  # el que llama y manda el SMS, en formato internacional
    url_publica: str = ""  # donde Twilio alcanza la web (en la demo, el túnel de ngrok)
    twilio_voz: str = "Polly.Lupe-Neural"
    google_api_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    ollama_api_key: str = ""
    ollama_base_url: str = "https://ollama.com/v1"
    # Modelo por nodo (POC, docs/evaluaciones/2026-11-30-informe-tecnico-modelos.md). Vacío = el de LLM_PROVIDER/LLM_MODEL
    llm_provider_router: str = ""
    llm_model_router: str = ""
    llm_provider_redactar: str = ""
    llm_model_redactar: str = ""
    # Ollama: pasa el schema como `format` por la API nativa (salida forzada por gramática), sin razonamiento
    ollama_salida_forzada: bool = False
    # Hilos de llama.cpp en `redactar`: las CPU del contenedor de Ollama (= OLLAMA_CPUS). 0 = no se manda y Ollama usa
    # 8 aunque tenga 4: Qwen tarda ~3 veces más (e2e del 2/12). Las CPU de la app no sirven: ve 16 y fue peor
    ollama_num_thread: int = 0
    # `extraer` de la consulta: llm (modelo de chat) o reranker (cross-encoder ONNX int8, sin chat)
    consulta_extraer: str = "llm"
    reranker_umbral: float = -2.2  # logit del cross-encoder, ajustado en dev
    # Reescritura condicional (experimento, docs/evaluaciones/2026-12-03-reescritura-condicional.md): con el reranker,
    # si el mejor puntaje queda bajo el umbral, un modelo reformula la pregunta y se busca de nuevo. Apagada por defecto
    consulta_reescribir: bool = False
    consulta_reescribir_umbral: float = 0.0
    consulta_reescribir_modo: str = "sinonimos"  # sinonimos | pseudodoc (sección del skill de consulta)
    llm_provider_reescribir: str = ""
    llm_model_reescribir: str = ""
    reranker_dir: Path = Field(default=RAIZ_REPO / "experimentos" / "benchmark" / "sin_chat" / "onnx" / "modelos" / "mmarco-minilm")

    # OCR
    ocr_umbral_texto_chars: int = 200
    ocr_umbral_confianza: float = 75.0
    ocr_paginas_muestra: int = 3
    ocr_escalar_a_vision: bool = True
    ocr_dpi: int = 200
    # Cuántas páginas de texto van en cada llamada al estructurar
    estructurar_paginas_por_lote: int = 5
    # Tope de llamadas al modelo por documento (presupuesto, como pide la práctica)
    presupuesto_llamadas: int = 120
    # Tope de tokens de salida por llamada. Un lote de 5 páginas estructurado ocupa hasta ~8.000;
    # una página transcripta, ~1.000. Sin tope, un modelo en bucle llegó a 261.000 (26/10/2026).
    max_tokens_salida: int = 16000
    max_tokens_vision: int = 4000
    # Tope de gasto en modelos por mes calendario UTC, en USD; 0 = sin tope (ver tope.py)
    tope_usd_mensual: float = 20.0
    # True: el proveedor fake contesta con guion (agente/guion_fake.py) en vez de con esquemas vacíos
    fake_guionado: bool = False

    # Agente
    memoria_mensajes: int = 6  # cuántos mensajes de la conversación ve el router
    agente_max_mensaje: int = 2000  # caracteres
    chat_turnos_por_hora: int = 30  # por usuario, en el chat web; 0 = sin cupo

    # Web. Con el selector prendido cualquiera entra como usuario demo: es el modo desarrollo.
    web_selector_usuarios: bool = False
    web_secreto: str = ""  # firma las cookies de sesión; obligatorio con el selector apagado
    web_max_mb_pdf: int = 20
    web_max_mb_carga: int = 60  # todos los PDFs de una carga juntos
    web_max_archivos_carga: int = 10
    web_espera_carga: float = 3.0  # segundos que la pantalla espera el resultado antes de dejarlo en segundo plano
    web_sesion_horas: int = 8

    # Login (ver auth/). JWT_SECRETO firma los tokens de la API JSON (`make api`); la web usa WEB_SECRETO.
    jwt_secreto: str = ""

    # Bases de datos
    postgres_url: str = "postgresql+psycopg://consorcio:consorcio@localhost:5432/consorcio"

    # Trazabilidad
    mlflow_tracking_uri: str = ""
    mlflow_experiment: str = "consorcio-ingesta"

    # Consorcio (base) que usan la CLI y la evaluación cuando no se indica --consorcio.
    # Cada consorcio tiene su propia base: documentos, secciones, liquidaciones y consultas.
    consorcio_por_defecto: str = "mercedes-274"

    # Crudos: PDF originales en un bucket S3 (ver almacen/crudos.py). Sin S3_ENDPOINT_URL la ingesta
    # sigue solo en local, con un warning; con endpoint, un fallo del bucket la frena.
    s3_endpoint_url: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket: str = "consorcio-crudos"

    # Canales
    telegram_bot_token: str = ""
    # Ids de chat (separados por coma) a los que el bot responde; vacío = a ninguno
    telegram_chats_permitidos: str = ""

    # Salidas
    dir_procesados: Path = Field(default=RAIZ_REPO / "datos" / "procesados")
    # PDFs que llegan por un canal (Telegram) antes de ingestarse
    dir_entrada: Path = Field(default=RAIZ_REPO / "datos" / "entrada")

    @property
    def modelo(self) -> str:
        return self.llm_model or MODELOS_POR_DEFECTO.get(self.llm_provider, "")

    def para_nodo(self, nodo: str) -> tuple[str, str]:
        """(proveedor, modelo) de un nodo: los LLM_*_<NODO> pisan a los generales."""
        proveedor = getattr(self, f"llm_provider_{nodo}", "") or self.llm_provider
        modelo = getattr(self, f"llm_model_{nodo}", "") or (
            self.llm_model if proveedor == self.llm_provider else "") or MODELOS_POR_DEFECTO.get(proveedor, "")
        return proveedor, modelo

    @property
    def modelos(self) -> str:
        """Lo que corre de verdad en router, extraer y redactar, sin repetir: con modelos por nodo (POC),
        `claude-haiku-5-5+reranker+<qwen>`; sin ellos, lo mismo que `modelo`. Cabe en `turnos.modelo` (80)."""
        extraer = "reranker" if self.consulta_extraer == "reranker" else self.para_nodo("extraer")[1]
        return "+".join(dict.fromkeys([self.para_nodo("router")[1], extraer, self.para_nodo("redactar")[1]]))[:80]

    @property
    def modelos_por_nodo(self) -> dict[str, tuple[str, str]]:
        return {n: self.para_nodo(n) for n in ("router", "extraer", "redactar")}

    @property
    def modelo_vision(self) -> str:
        return self.llm_model_vision or self.modelo

    @property
    def twilio_configurado(self) -> bool:
        return all((self.twilio_account_sid, self.twilio_auth_token, self.twilio_numero, self.url_publica))

    @property
    def proveedor_mantenimiento(self) -> str:
        return self.mantenimiento_llm_provider or self.llm_provider

    @property
    def modelo_mantenimiento(self) -> str:
        """Con otro proveedor que el del sistema, LLM_MODEL no vale: es un modelo del otro."""
        if self.mantenimiento_llm_model:
            return self.mantenimiento_llm_model
        if self.proveedor_mantenimiento == self.llm_provider:
            return self.modelo
        return MODELOS_POR_DEFECTO.get(self.proveedor_mantenimiento, "")

    def ruta_procesados(self) -> Path:
        return self._absoluta(self.dir_procesados)

    def ruta_entrada(self) -> Path:
        return self._absoluta(self.dir_entrada)

    @staticmethod
    def _absoluta(p: Path) -> Path:
        p = Path(p)
        return p if p.is_absolute() else RAIZ_REPO / p


config = Config()
