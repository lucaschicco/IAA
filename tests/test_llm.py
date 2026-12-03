"""Salida estructurada que llega mal armada desde el proveedor, y las piezas locales de la POC."""
import io
import json
import urllib.request

import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from consorcio.config import config
from consorcio.llm import _reparar_listas_como_texto, verificar_modelos_locales


class Esquema(BaseModel):
    titulo: str
    personas: list[dict] = []


def _raw(args: dict) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": "Esquema", "args": args, "id": "1"}])


def test_una_lista_mandada_como_texto_json_se_repara():
    """Haiku 5.5 mandó `personas` como texto JSON y el acta del 12/12/2023 quedó sin secciones (25/11)."""
    r = _reparar_listas_como_texto(_raw({"titulo": "[Acta]", "personas": '[{"nombre": "X"}]'}), Esquema)
    assert r == Esquema(titulo="[Acta]", personas=[{"nombre": "X"}])  # un texto que no es JSON queda como texto


def test_lo_que_no_se_puede_reparar_sigue_fallando():
    assert _reparar_listas_como_texto(_raw({"titulo": "a", "personas": "[roto"}), Esquema) is None
    assert _reparar_listas_como_texto(_raw({"personas": []}), Esquema) is None
    assert _reparar_listas_como_texto(AIMessage(content="hola"), Esquema) is None


# ------------------------------------------------------------------ chequeo al arrancar (auditoría #2)


class _Respuesta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_la_web_no_arranca_sin_el_onnx_del_reranker(monkeypatch, tmp_path):
    from consorcio.consulta import reranker
    from consorcio.web.app import crear_app

    monkeypatch.setattr(reranker, "_modelo", None)
    monkeypatch.setattr(config, "consulta_extraer", "reranker")
    monkeypatch.setattr(config, "reranker_dir", tmp_path)  # carpeta sin model_int8.onnx
    with pytest.raises(RuntimeError, match="ONNX"):
        crear_app()


def test_redactar_con_ollama_exige_que_responda_y_tenga_el_modelo(monkeypatch):
    monkeypatch.setattr(config, "llm_provider_redactar", "ollama")
    monkeypatch.setattr(config, "llm_model_redactar", "qwen3:1.7b")
    monkeypatch.setattr(config, "ollama_base_url", "http://ollama:11434/v1")
    urls = []

    def tags(modelos):
        def abrir(url, timeout):
            urls.append(url)
            return _Respuesta(json.dumps({"models": [{"name": m} for m in modelos]}).encode())
        return abrir

    monkeypatch.setattr(urllib.request, "urlopen", tags(["qwen3:1.7b"]))
    verificar_modelos_locales()
    assert urls == ["http://ollama:11434/api/tags"]

    monkeypatch.setattr(urllib.request, "urlopen", tags(["otro"]))
    with pytest.raises(RuntimeError, match="no tiene el modelo"):
        verificar_modelos_locales()

    def caido(url, timeout):
        raise OSError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", caido)
    with pytest.raises(RuntimeError, match="no responde"):
        verificar_modelos_locales()


def test_redactar_con_ollama_forzado_arma_el_pedido_y_cuenta_los_tokens(monkeypatch):
    """El camino de `redactar` en la POC (auditoría #9): API nativa, schema en `format`, sin razonamiento, 60 s."""
    from consorcio.consulta.esquemas import RespuestaRedactada
    from consorcio.llm import Contador, invocar_estructurado

    monkeypatch.setattr(config, "llm_provider_redactar", "ollama")
    monkeypatch.setattr(config, "llm_model_redactar", "qwen3:1.7b")
    monkeypatch.setattr(config, "ollama_salida_forzada", True)
    monkeypatch.setattr(config, "ollama_base_url", "http://ollama:11434/v1/")
    pedidos = []

    def abrir(pedido, timeout):
        pedidos.append((pedido.full_url, json.loads(pedido.data), timeout))
        contenido = json.dumps({"respuesta": "Sí, con correa.", "alcanza": True})
        return _Respuesta(json.dumps({"message": {"content": contenido}, "prompt_eval_count": 120,
                                      "eval_count": 9}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", abrir)
    contador = Contador()
    r = invocar_estructurado(contador, "redactar", "sistema", "usuario", RespuestaRedactada)
    assert r.respuesta == "Sí, con correa." and r.alcanza is True
    url, cuerpo, timeout = pedidos[0]
    assert url == "http://ollama:11434/api/chat" and timeout == 60
    assert cuerpo["model"] == "qwen3:1.7b" and cuerpo["think"] is False and cuerpo["stream"] is False
    assert cuerpo["format"] == RespuestaRedactada.model_json_schema()
    assert "num_thread" not in cuerpo["options"]  # sin OLLAMA_NUM_THREAD, como antes: decide Ollama
    assert (contador.llamadas[0].nodo, contador.llamadas[0].tokens_entrada, contador.llamadas[0].tokens_salida) == (
        "redactar", 120, 9)

    def vencido(pedido, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr(config, "ollama_num_thread", 4)  # Ollama en otro contenedor, con 4 CPU
    monkeypatch.setattr(urllib.request, "urlopen", abrir)
    invocar_estructurado(Contador(), "redactar", "sistema", "usuario", RespuestaRedactada)
    assert pedidos[-1][1]["options"]["num_thread"] == 4

    monkeypatch.setattr(urllib.request, "urlopen", vencido)  # sube: `protegido` deriva el turno como cualquier error
    with pytest.raises(TimeoutError):
        invocar_estructurado(Contador(), "redactar", "sistema", "usuario", RespuestaRedactada)


def test_el_cliente_del_modelo_se_arma_una_vez_por_proveedor_modelo_y_tope(monkeypatch):
    """Auditoría #15: un cliente nuevo por llamada pagaba un handshake TLS nuevo en cada turno."""
    import langchain.chat_models

    from consorcio import llm

    creados = []
    monkeypatch.setattr(langchain.chat_models, "init_chat_model", lambda *a, **k: creados.append((a, k)) or object())
    llm._cliente.cache_clear()
    try:
        assert llm.obtener_llm("m", proveedor="anthropic") is llm.obtener_llm("m", proveedor="anthropic")
        llm.obtener_llm("m", 100, proveedor="anthropic")
        assert [k["max_tokens"] for _, k in creados] == [config.max_tokens_salida, 100]
    finally:
        llm._cliente.cache_clear()
