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
