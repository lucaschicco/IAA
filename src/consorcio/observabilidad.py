"""Trazabilidad con MLflow (práctica, diseño 8). Si MLFLOW_TRACKING_URI está
vacío, todo es no-op y el sistema corre igual.

Por corrida se abre un run con etiquetas (nodo raíz, archivo, versión del skill,
decisión del clasificador) y se registran métricas: llamadas, tokens, costo,
segundos, y el conteo de entidades extraídas.

MLflow es opcional y nunca debe demorar a quien espera una respuesta: con sus valores
por defecto (120 s y 7 reintentos por pedido), un servidor caído frenó un turno del chat
más de 9 minutos. Por eso se sondea el puerto antes y, si no contesta, no se lo vuelve a
intentar durante `_PAUSA_TRAS_FALLO`.

Las trazas guardan el texto con los datos personales tapados y sin la identidad del turno
(`_tapar_span`, opción B de docs/observabilidad.md).
"""
from __future__ import annotations

import contextlib
import logging
import os
import socket
import sys
import time
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

from . import datos_personales
from .config import config

log = logging.getLogger("consorcio")

_ESPERA_SONDEO = 1.0  # segundos
_PAUSA_TRAS_FALLO = 60.0  # segundos
_mlflow_caido_hasta = 0.0
# Servidor y experimento con los que ya se configuró MLflow en este proceso (ver `_configurar`)
_configurado_para: tuple[str, str] | None = None

# Si MLflow se cae con la corrida abierta, cada pedido pendiente espera esto y no los valores por defecto
os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "10")
os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "1")


def _avisos_a_stderr():
    """MLflow escribe «🏃 View run … / 🧪 View experiment …» con `sys.stdout.write` al cerrar un run (3.18,
    `TrackingServiceClient._log_url`), y la CLI usa stdout para el JSON de `evaluar-consultas` y `preguntar
    --json` (29/11: con MLflow levantado, el JSON dejaba de leerse). Todo lo que se le pide a MLflow al abrir
    y cerrar una corrida pasa por acá. `redirect_stdout` cambia `sys.stdout` del proceso: en la web, lo que
    otro hilo imprima en ese instante va a stderr, que son los mismos logs del contenedor."""
    return contextlib.redirect_stdout(sys.stderr)


@contextlib.contextmanager
def _sin_frenar_la_corrida():
    """MLflow que cae con la corrida abierta: si la excepción llegara al agente, un turno correcto se
    informaría como error y el vecino repetiría un reclamo ya creado. Sus avisos van a stderr."""
    try:
        with _avisos_a_stderr():
            yield
    except Exception as e:
        _marcar_caido()
        log.warning("MLflow dejó de responder (%s); la corrida sigue sin trazas", e)


class _Traza:
    def __init__(self, activo: bool):
        self.activo = activo
        self._id: str | None = None  # la traza de la corrida, cuando ya se la vio abierta

    def traza_id(self) -> str | None:
        """Id de la traza GenAI de la corrida; None sin MLflow o si nunca se la vio abierta.

        Se llama desde adentro de la traza (el nodo `registrar` del agente), así que se pide la traza
        abierta. `get_last_active_trace_id` no sirve: MLflow la actualiza recién cuando termina el span
        raíz (3.18, `BaseMlflowSpanProcessor._on_end_impl`). Con la traza del turno abierta devolvía la
        del turno anterior, y como es global al proceso, con dos turnos simultáneos podía ser la de otra
        persona (18/11)."""
        if not self.activo:
            return None
        try:
            import mlflow

            self._id = mlflow.get_active_trace_id() or self._id
        except Exception as e:
            log.debug("no se pudo leer el id de la traza: %s", e)
        return self._id

    def asociar_conversacion(self, conversacion_id: str | None, usuario_id: int | None) -> None:
        """Guarda en la traza abierta de qué conversación es (la sesión de MLflow, con la que la vista
        Sessions junta los mensajes de una charla) y de qué usuario, por su número interno: nunca el
        nombre ni el mail. Va desde adentro de la traza porque MLflow no deja cambiar la metadata
        después. En el primer mensaje la conversación recién existe al registrar el turno (18/11)."""
        if not self.activo:
            return
        datos = {"session_id": conversacion_id, "user": None if usuario_id is None else str(usuario_id)}
        datos = {k: v for k, v in datos.items() if v}
        if not datos:
            return
        try:
            import mlflow

            mlflow.update_current_trace(**datos)
        except Exception as e:
            log.debug("no se pudo asociar la traza a la conversación: %s", e)

    def registrar_metricas(self, etiquetas: dict[str, str], metricas: dict[str, float]) -> None:
        """Para corridas que no son ingestas (consultas, evaluaciones)."""
        if not self.activo:
            return
        import mlflow

        with _sin_frenar_la_corrida():
            if etiquetas:
                mlflow.set_tags({k: str(v) for k, v in etiquetas.items()})
            if metricas:
                mlflow.log_metrics({k: float(v) for k, v in metricas.items() if v is not None})

    def registrar(self, estado_final: dict) -> None:
        if not self.activo:
            return
        import mlflow

        clasif = estado_final.get("clasificacion", {})
        costo = estado_final.get("costo", {})
        extraccion = estado_final.get("extraccion", {})
        with _sin_frenar_la_corrida():
            mlflow.set_tags(
                {
                    "metodo": clasif.get("metodo", ""),
                    "tipo_documento": extraccion.get("metadatos", {}).get("tipo_documento", ""),
                    "documento_id": estado_final.get("documento_id", ""),
                }
            )
        metricas: dict[str, float] = {
            "confianza_clasificador": float(clasif.get("confianza", 0)),
            "paginas": float(clasif.get("total_paginas", 0)),
            "segundos_total": float(estado_final.get("segundos_total", 0)),
            "errores": float(len(estado_final.get("errores", []))),
        }
        for k in ("llamadas", "tokens_entrada", "tokens_salida", "segundos_modelo", "costo_usd"):
            if costo.get(k) is not None:
                metricas[k] = float(costo[k])
        for coleccion in ("personas", "organizaciones", "direcciones", "eventos", "unidades", "montos", "secciones"):
            metricas[f"n_{coleccion}"] = float(len(extraccion.get(coleccion, [])))
        with _sin_frenar_la_corrida():
            mlflow.log_metrics(metricas)
        carpeta = estado_final.get("persistido", {}).get("carpeta")
        if carpeta:
            with contextlib.suppress(Exception):
                mlflow.log_artifacts(carpeta, artifact_path="procesados")


_autolog_prendido = False


def _prender_autolog(mlflow) -> None:
    """Trazas GenAI de MLflow: cada llamada de LangChain/LangGraph queda como span dentro del run.
    Necesita `pandas` (lo importa `mlflow.langchain`); si falta, se avisa en vez de callar: hasta el
    26/10 el error se tragaba y las trazas nunca se generaron."""
    global _autolog_prendido
    if _autolog_prendido:
        return
    try:
        mlflow.langchain.autolog()
        _autolog_prendido = True
    except Exception as e:
        log.warning("autolog de LangChain en MLflow no disponible (%s); quedan los runs, sin trazas", e)


def _marcar_caido() -> None:
    """Además de la pausa, olvida la configuración: si el servidor volvió con otra base, el experimento
    ya no existe y hay que fijarlo de nuevo al reconectar."""
    global _mlflow_caido_hasta, _configurado_para
    _mlflow_caido_hasta = time.monotonic() + _PAUSA_TRAS_FALLO
    _configurado_para = None


def _configurar(mlflow) -> None:
    """Fija servidor y experimento una sola vez por proceso; de nuevo solo si cambian o tras una caída.

    `mlflow.set_experiment` reinicia el proveedor de trazas aunque el experimento sea el mismo (MLflow
    3.18, `_sync_trace_destination_and_provider`), y los spans abiertos en ese momento ya no se exportan.
    La consulta que corre dentro del turno del agente lo llamaba con la traza del turno abierta: la traza
    quedaba "In progress", sin el span raíz ni el nodo `reglamento` (16/11). Lo mismo podía pasar entre
    dos turnos simultáneos de la web."""
    global _configurado_para
    destino = (config.mlflow_tracking_uri, config.mlflow_experiment)
    if _configurado_para == destino:
        return
    mlflow.set_tracking_uri(destino[0])
    mlflow.set_experiment(destino[1])
    # Vale para todas las trazas del proceso: chat, consulta, ingesta y evaluación. `set_experiment` no
    # lo borra (reinicia el proveedor de trazas, no esta configuración)
    mlflow.tracing.configure(span_processors=[_tapar_span])
    _configurado_para = destino


_NO_SE_PUDO_TAPAR = "[no se pudo tapar]"


def _sin_identidad(valor: Any) -> Any:
    """La identidad del turno (usuario, consorcio, rol, unidades) va en el estado del agente, así que
    aparece en la entrada y la salida de cada nodo. Consorcio y rol ya están en las etiquetas de la traza
    y el usuario, por su número, en la metadata."""
    if isinstance(valor, dict):
        # `_traza` y `_t0` son internos: su repr (una dirección de memoria) ni siquiera se tapaba bien (02/12)
        return {k: "[identidad]" if k == "identidad" else _sin_identidad(v) for k, v in valor.items()
                if k not in ("_traza", "_t0")}
    if isinstance(valor, list):
        return [_sin_identidad(v) for v in valor]
    return valor


def _tapar_span(span) -> None:
    """Corre al cerrar cada span, con la entrada y la salida ya puestas y antes de que salga hacia
    MLflow, así que el dato tapado nunca llega al servidor (`LiveSpan.end` en la 3.18). El resumen de la
    traza se arma después, con esto ya tapado. Si esta función lanzara una excepción, MLflow mandaría el
    span sin tapar: por eso, ante cualquier error, borra el texto."""
    try:
        conocidos = datos_personales.conocidos_vigentes()
        entrada, salida = span.inputs, span.outputs
        if entrada is not None:
            span.set_inputs(datos_personales.tapar_valor(_sin_identidad(entrada), conocidos))
        if salida is not None:
            span.set_outputs(datos_personales.tapar_valor(_sin_identidad(salida), conocidos))
    except Exception as e:
        log.warning("no se pudo tapar un span (%s); se guarda sin su texto", type(e).__name__)
        span.set_inputs(_NO_SE_PUDO_TAPAR)
        span.set_outputs(_NO_SE_PUDO_TAPAR)


def _alcanzable(uri: str) -> bool:
    """Un URI local (`sqlite:`, una carpeta) no tiene puerto que sondear."""
    if time.monotonic() < _mlflow_caido_hasta:
        return False
    try:
        destino = urlsplit(uri)
        if destino.hostname:
            puerto = destino.port or (443 if destino.scheme == "https" else 80)
            socket.create_connection((destino.hostname, puerto), timeout=_ESPERA_SONDEO).close()
        return True
    except (OSError, ValueError) as e:
        _marcar_caido()
        log.warning("MLflow no disponible (%s); se sigue sin trazas por %.0f s", type(e).__name__, _PAUSA_TRAS_FALLO)
        return False


@contextlib.contextmanager
def trazar_corrida(nombre: str, etiquetas: dict[str, Any]):
    """Abre un run de MLflow si está configurado; si MLflow no responde, sigue sin trazas.
    Las excepciones de la corrida se propagan tal cual (no se tragan)."""
    if not config.mlflow_tracking_uri or not _alcanzable(config.mlflow_tracking_uri):
        yield _Traza(False)
        return
    try:
        import mlflow

        from .ingesta.skill import version_skill

        with _avisos_a_stderr():
            _configurar(mlflow)  # nunca en cada corrida: con una traza abierta la rompe
            _prender_autolog(mlflow)
            # Anidado: la consulta corre dentro del turno del agente, y un segundo run suelto lanza excepción
            mlflow.start_run(run_name=nombre, nested=mlflow.active_run() is not None)
            mlflow.set_tags(
                {
                    **{k: str(v) for k, v in etiquetas.items()},
                    "skill_version": version_skill(_skill_de(nombre)),
                    **_etiquetas_modelos(nombre),
                }
            )
    except Exception as e:  # MLflow caído no debe frenar la ingesta
        _marcar_caido()  # el puerto contestó pero el servidor no: no repetir la espera en cada turno
        log.warning("MLflow no disponible (%s); se sigue sin trazas", e)
        yield _Traza(False)
        return

    etiquetas_traza = {
        **{k: str(v) for k, v in etiquetas.items()},
        **_etiquetas_modelos(nombre), "skill_version": version_skill(_skill_de(nombre)),
    }
    traza = _Traza(True)
    try:
        yield traza
    except Exception:
        _etiquetar_traza(mlflow, etiquetas_traza, traza)
        with _sin_frenar_la_corrida():
            mlflow.end_run(status="FAILED")
        raise
    else:
        _etiquetar_traza(mlflow, etiquetas_traza, traza)
        with _sin_frenar_la_corrida():
            mlflow.end_run()


@contextlib.contextmanager
def span_paso(nombre: str, tipo: str, atributos: dict[str, Any]):
    """Span de un paso que llama a un modelo (router, extraer, redactar), con qué modelo corrió: en la UI
    se ve qué corrió dónde. Solo dentro de una traza abierta: sin ella no abre una traza suelta. Devuelve
    una función para sumar atributos al final (tokens, segundos); un fallo de MLflow no frena el paso."""
    with contextlib.ExitStack() as pila:
        span = None
        if config.mlflow_tracking_uri:
            try:
                import mlflow

                if mlflow.get_current_active_span() is not None:
                    span = pila.enter_context(mlflow.start_span(name=nombre, span_type=tipo, attributes=atributos))
            except Exception as e:
                log.debug("no se pudo abrir el span %s: %s", nombre, e)

        def sumar(**mas: Any) -> None:
            if span is not None:
                with contextlib.suppress(Exception):
                    span.set_attributes(mas)

        yield sumar


def etiquetar_traza_actual(etiquetas: dict[str, str]) -> None:
    """Etiquetas que se saben adentro de la traza (el camino que tomó el turno)."""
    if not config.mlflow_tracking_uri:
        return
    try:
        import mlflow

        if mlflow.get_active_trace_id():
            mlflow.update_current_trace(tags=etiquetas)
    except Exception as e:
        log.debug("no se pudo etiquetar la traza: %s", e)


def _etiquetas_modelos(nombre_corrida: str) -> dict[str, str]:
    """Qué modelo corre en cada paso, como `proveedor:modelo`. Un único `modelo`/`proveedor` confundía con
    la POC: decía Haiku/anthropic y Haiku solo era el router (02/12). `modelos` queda: lo leen los turnos.
    La ingesta no pasa por esos nodos: sigue con `modelo` y `proveedor`."""
    if _skill_de(nombre_corrida) == "ingesta":
        return {"proveedor": config.llm_provider, "modelo": config.modelo,
                "endpoint": _endpoint_proveedor(config.llm_provider)}
    if _skill_de(nombre_corrida) == "mantenimiento":
        # Tiene su propio modelo (`MANTENIMIENTO_LLM_*`): los del chat no corren acá (03/12, en la VM el aviso salía
        # con el router, extraer y redactar del chat)
        return {"proveedor": config.proveedor_mantenimiento, "modelo": config.modelo_mantenimiento,
                "endpoint": _endpoint_proveedor(config.proveedor_mantenimiento)}
    etiquetas = {f"modelo_{n}": f"{p}:{m}" for n, (p, m) in config.modelos_por_nodo.items()}
    if config.consulta_extraer == "reranker":
        etiquetas["modelo_extraer"] = f"onnx:{config.reranker_dir.name}"
    endpoints = {f"endpoint_{n}": _endpoint_proveedor(p) for n, (p, _) in config.modelos_por_nodo.items()}
    return {**etiquetas, **endpoints, "modelos": config.modelos, "consulta_extraer": config.consulta_extraer}


def _skill_de(nombre_corrida: str) -> str:
    """Skill cuya versión se registra: `agente` para los turnos y su evaluación, `consulta` para preguntas y
    su evaluación, `mantenimiento` para lo suyo, `ingesta` para el resto."""
    if nombre_corrida.startswith(("mantenimiento", "evaluacion-mantenimiento")):
        return "mantenimiento"
    if nombre_corrida.startswith(("agente", "evaluacion-agente")):
        return "agente"
    return "consulta" if nombre_corrida.startswith(("consulta", "evaluacion-consultas")) else "ingesta"


def _endpoint_proveedor(proveedor: str) -> str:
    """A dónde van las llamadas. Ollama y OpenRouter usan la API compatible con OpenAI, por eso el span
    del autolog se llama `ChatOpenAI` aunque el proveedor no sea OpenAI."""
    return {
        "ollama": config.ollama_base_url, "openrouter": config.openrouter_base_url,
        "openai": "https://api.openai.com/v1", "anthropic": "https://api.anthropic.com",
        "google_genai": "https://generativelanguage.googleapis.com", "fake": "sin llamadas",
    }.get(proveedor, proveedor)


def _etiquetar_traza(mlflow, etiquetas: dict[str, str], traza: _Traza) -> None:
    """Copia a la traza GenAI (autolog) las mismas etiquetas del run: proveedor, modelo, endpoint, origen…

    Qué traza: la que la corrida ya vio abierta (`traza_id`, el turno del agente); si no, la abierta
    ahora (la consulta anidada termina con la del turno abierta, y antes del 18/11 etiquetaba la del
    turno anterior); si no, la última que terminó en este hilo (una ingesta o una consulta suelta, que
    terminan antes de etiquetar)."""
    try:
        tid = traza._id or mlflow.get_active_trace_id() or mlflow.get_last_active_trace_id(thread_local=True)
        if not tid:
            return
        for k, v in etiquetas.items():
            mlflow.set_trace_tag(tid, k, v)
    except Exception as e:
        log.debug("no se pudo etiquetar la traza: %s", e)


def registrar_revision(traza_id: str | None, veredicto: str, motivo: str | None) -> bool:
    """Cuelga la revisión de la administración de la traza del turno, como evaluación humana.

    Solo veredicto y motivo: la respuesta correcta que escribe la administración es texto del consorcio y
    no sale de Postgres. Si MLflow no está, la revisión ya quedó guardada igual: devuelve False y sigue."""
    if not traza_id or not config.mlflow_tracking_uri or not _alcanzable(config.mlflow_tracking_uri):
        return False
    try:
        from mlflow.entities import AssessmentSource, AssessmentSourceType

        import mlflow

        mlflow.set_tracking_uri(config.mlflow_tracking_uri)
        mlflow.log_feedback(
            trace_id=traza_id, name="revision_administracion", value=veredicto, rationale=motivo,
            source=AssessmentSource(source_type=AssessmentSourceType.HUMAN, source_id="administracion"),
        )
        return True
    except Exception as e:  # p. ej. una traza que ya no existe: no es motivo para pausar MLflow
        log.warning("no se pudo registrar la revisión en MLflow: %s", type(e).__name__)
        return False


def borrar_trazas(hasta: date, confirmar: bool = False) -> dict[str, Any]:
    """Las trazas del experimento configurado anteriores a `hasta`, a las 00:00 UTC. Sin `confirmar` solo
    las cuenta. Sirve para borrar las que se guardaron antes de tapar los datos personales (28/11): cada
    integrante lo corre en su máquina, porque cada uno tiene su propio MLflow. No toca los runs ni sus
    archivos, así que `texto.md` y `extraccion.json` de las ingestas quedan."""
    if not config.mlflow_tracking_uri:
        raise RuntimeError("MLflow no está configurado: MLFLOW_TRACKING_URI está vacío en el .env")
    import mlflow
    from mlflow import MlflowClient

    limite_ms = int(datetime(hasta.year, hasta.month, hasta.day, tzinfo=UTC).timestamp() * 1000)
    resumen: dict[str, Any] = {"experimento": config.mlflow_experiment, "hasta": f"{hasta.isoformat()} 00:00 UTC"}
    mlflow.set_tracking_uri(config.mlflow_tracking_uri)
    experimento = mlflow.get_experiment_by_name(config.mlflow_experiment)
    if experimento is None:
        return {**resumen, "anteriores": 0, "borradas": 0}
    if not confirmar:
        trazas = mlflow.search_traces(locations=[experimento.experiment_id], include_spans=False, return_type="list")
        return {**resumen, "anteriores": sum(t.info.request_time < limite_ms for t in trazas), "borradas": 0}
    # MLflow borra las de fecha menor o igual al límite: un milisegundo antes, las de ese día quedan
    borradas = MlflowClient().delete_traces(experimento.experiment_id, max_timestamp_millis=limite_ms - 1)
    return {**resumen, "borradas": borradas}


def configurar_logging(nivel: int = logging.INFO) -> None:
    logging.basicConfig(level=nivel, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
