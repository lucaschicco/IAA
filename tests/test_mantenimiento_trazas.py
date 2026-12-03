"""MLflow en las llamadas al modelo del mantenimiento: `docs/2026-12-01-spec-mlflow-mantenimiento.md`."""
from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from apoyo_web import vaciar_y_sembrar
from sqlalchemy import text

from consorcio import datos_personales, observabilidad
from consorcio.almacen import postgres
from consorcio.almacen.postgres import Proveedor
from consorcio.config import config
from consorcio.ingesta.skill import version_skill
from consorcio.mantenimiento import trazas
from consorcio.mantenimiento.trazas import PASOS, nodo, trazar_paso


def mlflow_de_mentira() -> SimpleNamespace:
    """Anota lo que la corrida le pide a MLflow."""
    m = SimpleNamespace(runs=[], tags={}, metricas={}, estados=[], activos=[])
    nada = lambda *a, **k: None  # noqa: E731

    def start_run(run_name=None, nested=False):
        m.runs.append(run_name)
        m.activos.append(run_name)

    def end_run(status=None):
        m.estados.append(status or "FINISHED")
        m.activos.pop()

    m.set_tracking_uri = m.set_experiment = m.set_trace_tag = nada
    m.langchain = SimpleNamespace(autolog=nada)
    m.tracing = SimpleNamespace(configure=nada)
    m.start_run, m.end_run = start_run, end_run
    m.active_run = lambda: m.activos[-1] if m.activos else None
    m.set_tags = lambda d: m.tags.update(d)
    m.log_metrics = lambda d: m.metricas.update(d)
    m.get_active_trace_id = lambda: "traza-1"
    m.get_last_active_trace_id = lambda thread_local=False: "traza-1"
    m.spans, m.sesiones = [], []

    class Span:
        def __init__(self, name):
            self.name, self.entrada = name, None

        def set_inputs(self, entrada):
            self.entrada = entrada

        def __enter__(self):
            m.spans.append(self)
            return self

        def __exit__(self, *a):
            return False

    m.start_span = lambda name=None, **k: Span(name)
    m.usuarios = []

    def update_current_trace(**k):
        if "session_id" in k:
            m.sesiones.append(k["session_id"])
        if "user" in k:
            m.usuarios.append(k["user"])

    m.update_current_trace = update_current_trace
    return m


@pytest.fixture
def mlflow(monkeypatch):
    m = mlflow_de_mentira()
    monkeypatch.setitem(sys.modules, "mlflow", m)
    monkeypatch.setattr(config, "mlflow_tracking_uri", "http://mlflow-de-mentira")
    monkeypatch.setattr(observabilidad, "_alcanzable", lambda _uri: True)
    monkeypatch.setattr(observabilidad, "_autolog_prendido", False)
    monkeypatch.setattr(observabilidad, "_configurado_para", None)
    monkeypatch.setattr(observabilidad, "_mlflow_caido_hasta", 0.0)
    return m


def llamada_de_mentira(contador, paso: str) -> dict:
    """Lo que hace `invocar_estructurado`: registra la llamada en el contador con el nodo del paso."""
    contador.registrar(nodo(paso), "fake", {"input_tokens": 120, "output_tokens": 30}, 0.4)
    return {"intencion": "acepta"}


def test_cada_paso_deja_un_run_con_sus_etiquetas_y_el_costo(mlflow):
    """Caso 7: el run se llama `mantenimiento-<paso>`, lleva consorcio, tarea y paso, y el contador usa el nodo
    `mantenimiento_<paso>`."""
    with trazar_paso("respuesta-proveedor", consorcio_id="demo-palmeras", tarea_id=7, origen="web") as (traza, contador):
        salida = llamada_de_mentira(contador, "respuesta-proveedor")

    assert salida == {"intencion": "acepta"} and traza.activo
    assert mlflow.runs == ["mantenimiento-respuesta-proveedor"] and mlflow.estados == ["FINISHED"]
    assert {k: mlflow.tags[k] for k in ("consorcio", "tarea_id", "paso", "origen")} == {
        "consorcio": "demo-palmeras", "tarea_id": "7", "paso": "respuesta-proveedor", "origen": "web"}
    assert mlflow.tags["skill_version"] == version_skill("mantenimiento") != "sin-skill"
    assert contador.consorcio_id == "demo-palmeras" and contador.llamadas[0].nodo == "mantenimiento_respuesta_proveedor"
    assert (mlflow.metricas["llamadas"], mlflow.metricas["tokens_entrada"], mlflow.metricas["tokens_salida"]) == (1, 120, 30)


def test_sin_mlflow_la_llamada_se_hace_igual(monkeypatch):
    """Caso 7: sin MLflow configurado, el contexto entrega una traza inactiva y el contador anda."""
    monkeypatch.setattr(config, "mlflow_tracking_uri", "")
    with trazar_paso("pedido", consorcio_id="demo-palmeras") as (traza, contador):
        llamada_de_mentira(contador, "pedido")
    assert not traza.activo and contador.resumen()["llamadas"] == 1


def test_un_error_en_la_llamada_cierra_el_run_como_fallido_con_lo_gastado(mlflow):
    with pytest.raises(RuntimeError), trazar_paso("aviso", consorcio_id="demo-palmeras", tarea_id=3) as (_, contador):
        llamada_de_mentira(contador, "aviso")
        raise RuntimeError("el proveedor de modelos no respondió")
    assert mlflow.estados == ["FAILED"] and mlflow.metricas["llamadas"] == 1


def test_el_paso_es_obligatorio_y_el_consorcio_no():
    """La evaluación del agente corre sin consorcio (02/12): `trazar_paso` no puede exigirlo."""
    with pytest.raises(ValueError), trazar_paso("otro", consorcio_id="demo-palmeras"):
        pass
    with trazar_paso("pedido", consorcio_id=None) as (_, contador):
        assert contador.consorcio_id is None


def test_los_pasos_del_diseno():
    assert PASOS == ("pedido", "respuesta-proveedor", "aviso", "reporte-visita")
    assert [nodo(p) for p in PASOS] == ["mantenimiento_pedido", "mantenimiento_respuesta_proveedor",
                                         "mantenimiento_aviso", "mantenimiento_reporte_visita"]


def test_las_corridas_de_mantenimiento_llevan_su_skill(mlflow):
    """Caso 8: antes, un run de mantenimiento quedaba con la versión del skill de ingesta; y buscar un skill que no
    existe lanzaba una excepción que `trazar_corrida` tomaba como MLflow caído, para todo el proceso."""
    assert observabilidad._skill_de("mantenimiento-pedido") == "mantenimiento"
    assert observabilidad._skill_de("ingesta") == "ingesta"
    assert version_skill("no-existe") == "sin-skill"
    with observabilidad.trazar_corrida("mantenimiento-pedido", {}) as traza:
        pass
    assert traza.activo and observabilidad._mlflow_caido_hasta == 0.0


def test_trazas_no_registra_el_nombre_del_proveedor(mlflow):
    """Las etiquetas del run son ids: el nombre y el contacto del proveedor no van."""
    with trazar_paso("pedido", consorcio_id="demo-palmeras", tarea_id=1):
        pass
    assert set(mlflow.tags) >= {"consorcio", "tarea_id", "paso", "origen"}
    assert not {k for k in mlflow.tags if "proveedor" in k and k != "proveedor"}  # `proveedor` es el de modelos


# ------------------------------------------------------------------ con la base de prueba

@pytest.fixture
def base():
    vaciar_y_sembrar()
    yield
    with postgres.engine().begin() as con:
        con.execute(text("TRUNCATE proveedores CASCADE"))


def test_el_proveedor_queda_tapado_en_las_trazas(base):
    """Caso 9: el nombre y el contacto de un proveedor cargado están en la lista de conocidos."""
    from sqlalchemy.orm import Session

    with Session(postgres.engine()) as s:
        s.add(Proveedor(consorcio_id="demo-palmeras", nombre="Cristóbal Ferreyra", rubro="plomería",
                        contacto="Cristóbal o Verónica Lezcano"))
        s.commit()
    conocidos = datos_personales.cargar_conocidos()
    texto = datos_personales.tapar("Habló Cristobal Ferreyra; si no atiende, Cristóbal o Verónica Lezcano.", conocidos)
    assert "Ferreyra" not in texto and "Lezcano" not in texto and "[NOMBRE]" in texto


def test_trazas_es_un_modulo_sin_estado():
    assert not [n for n in vars(trazas) if n.startswith("_cache")]


# ------------------------------------------------------------------ la capa sobre el agente de Dani
# `docs/2026-12-02-spec-mlflow-agente-mantenimiento.md`

from dataclasses import replace  # noqa: E402

from test_mantenimiento_coordinador import CONTEXTO, Modelo, _ai  # noqa: E402

from consorcio.llm import Contador  # noqa: E402
from consorcio.mantenimiento import avisos, coordinador, evaluar  # noqa: E402
from consorcio.mantenimiento.herramientas import AlmacenEnMemoria  # noqa: E402
from consorcio.mantenimiento.interpretacion import InterpretacionCierre  # noqa: E402


@pytest.fixture
def modelo(monkeypatch):
    """El modelo guionado de los tests del coordinador, por el grafo real."""
    m = Modelo()
    monkeypatch.setattr(coordinador, "obtener_llm", lambda *a, **k: m)
    monkeypatch.setattr(coordinador, "tope_excedido", lambda: False)
    monkeypatch.setattr(config, "mantenimiento_llm_provider", "anthropic")
    return m


def test_trazar_paso_con_un_contador_existente_y_la_sesion(mlflow):
    """Caso 3: usa el contador que le pasan, abre el paso raíz y fija la sesión de la tarea."""
    propio = Contador(consorcio_id="demo-palmeras")
    with trazar_paso("pedido", consorcio_id="demo-palmeras", tarea_id=4, contador=propio, sesion="tarea-4",
                     etiquetas={"mantenimiento_modelo": "claude-haiku-5-5"}) as (traza, contador):
        llamada_de_mentira(contador, "pedido")
    assert contador is propio and mlflow.metricas["llamadas"] == 1
    assert [s.name for s in mlflow.spans] == ["mantenimiento-pedido"] and mlflow.sesiones == ["tarea-4"]
    assert mlflow.spans[0].entrada == {"paso": "pedido", "tarea_id": 4}
    assert mlflow.tags["mantenimiento_modelo"] == "claude-haiku-5-5" and traza.traza_id() == "traza-1"


def test_un_mensaje_del_proveedor_deja_su_run_con_la_sesion_y_las_metricas(mlflow, modelo):
    """Caso 1."""
    modelo.respuestas = [_ai("", ("confirmar_visita", {"inicio": "2026-12-10 10:00"})), _ai("¡Genial, gracias!")]
    r = coordinador.atender("dale, el jueves a las 10", replace(CONTEXTO, tarea_id=12), AlmacenEnMemoria())

    assert r.guardado is not None and mlflow.runs == ["mantenimiento-respuesta-proveedor"]
    assert (mlflow.tags["tarea_id"], mlflow.tags["paso"], mlflow.tags["herramientas"]) == ("12", "respuesta-proveedor",
                                                                                         "confirmar_visita")
    assert {"mantenimiento_proveedor", "mantenimiento_modelo"} <= set(mlflow.tags) and mlflow.sesiones == ["tarea-12"]
    m = mlflow.metricas
    assert (m["llamadas"], m["tokens_entrada"], m["herramientas"], m["guardo"], m["cancelo"], m["escalo"], m["error"]) == (
        2, 2000, 1, 1, 0, 0, 0)


def test_sin_mlflow_el_agente_responde_lo_mismo(mlflow, modelo, monkeypatch):
    """Caso 4."""
    guion = [_ai("", ("confirmar_visita", {"inicio": "2026-12-10 10:00"})), _ai("¡Genial, gracias!")]
    modelo.respuestas = list(guion)
    con = coordinador.atender("dale", CONTEXTO, AlmacenEnMemoria())
    monkeypatch.setattr(config, "mlflow_tracking_uri", "")
    modelo.respuestas = list(guion)
    sin = coordinador.atender("dale", CONTEXTO, AlmacenEnMemoria())
    assert (con.respuesta, con.guardado, con.costo) == (sin.respuesta, sin.guardado, sin.costo)


def test_el_pedido_el_aviso_y_el_cierre_dejan_su_run(mlflow, monkeypatch):
    """Caso 2: cada llamada suelta al modelo queda en su run, con el nodo de siempre."""
    monkeypatch.setattr(coordinador, "tope_excedido", lambda: False)

    def texto(contador, nodo_, *a, **k):
        contador.registrar(nodo_, "fake", {"input_tokens": 50, "output_tokens": 10}, 0.1)
        return "Hola, ¿cuándo podés venir?"

    def estructurado(contador, nodo_, *a, **k):
        contador.registrar(nodo_, "fake", {"input_tokens": 50, "output_tokens": 10}, 0.1)
        return InterpretacionCierre(resultado="realizada", observacion="")

    monkeypatch.setattr(coordinador, "invocar_texto", texto)
    monkeypatch.setattr(avisos, "invocar_texto", texto)
    monkeypatch.setattr(coordinador, "invocar_estructurado", estructurado)
    plan = SimpleNamespace(id=3, consorcio_id="demo-palmeras", tipo="Mantenimiento", equipo="Ascensor")

    pedido, aviso = Contador(consorcio_id="demo-palmeras"), Contador(consorcio_id="demo-palmeras")
    coordinador.redactar_pedido(replace(CONTEXTO, tarea_id=7), pedido)
    avisos.redactar(plan, aviso)
    cierre = coordinador.interpretar_cierre("Hicieron todo, quedó funcionando", Contador(consorcio_id="demo-palmeras"))

    assert mlflow.runs == ["mantenimiento-pedido", "mantenimiento-aviso", "mantenimiento-reporte-visita"]
    assert [c.nodo for c in pedido.llamadas + aviso.llamadas] == ["mantenimiento_pedido", "mantenimiento_aviso"]
    assert cierre.resultado == "realizada" and mlflow.estados == ["FINISHED"] * 3


def _sin_traza(salida: dict) -> list[dict]:
    return [{k: v for k, v in f.items() if k != "mlflow_traza_id"} for f in salida["detalle"]]


def test_la_evaluacion_da_lo_mismo_y_registra_sus_metricas(mlflow, monkeypatch):
    """Casos 5 y 6, con el baseline, que no llama al modelo: el detalle es el mismo con y sin la capa, cada caso trae
    su traza y el run tiene las métricas del resumen."""
    con = evaluar.evaluar_mantenimiento("baseline", "dev")
    m = mlflow.metricas
    assert (m["paso_aciertos"], m["paso_n"]) == (con["total"]["paso"]["aciertos"], 33)
    assert {"fecha_exacta_aciertos", "etiqueta_aciertos", "escalados_de_mas", "escalados_de_menos", "errores_del_modelo",
            "costo_usd", "segundos_mediana"} <= set(m)
    assert all("mlflow_traza_id" in f for f in con["detalle"])
    monkeypatch.setattr(config, "mlflow_tracking_uri", "")
    sin = evaluar.evaluar_mantenimiento("baseline", "dev")
    assert _sin_traza(con) == _sin_traza(sin) and con["total"] == sin["total"]


def test_las_etiquetas_no_traen_datos_del_proveedor(mlflow, modelo):
    """Caso 7."""
    modelo.respuestas = [_ai("Te paso los horarios, ¿cuál te sirve?")]
    coordinador.atender("¿qué días tienen?", replace(CONTEXTO, tarea_id=2), AlmacenEnMemoria())
    valores = " ".join(str(v) for v in mlflow.tags.values())
    assert CONTEXTO.trabajo.edificio not in valores and "¿qué días" not in valores


# ------------------------------------------------------------------ etiquetas y mediciones (03/12)
# En la VM, el run del aviso salía con los modelos del chat (router, extraer, redactar) y sin el de mantenimiento, y solo
# la respuesta al proveedor tenía sesión.

def _cuatro_pasos(monkeypatch):
    """El pedido, el aviso y el cierre con llamadas de mentira, para mirar sus runs."""
    monkeypatch.setattr(coordinador, "tope_excedido", lambda: False)

    def texto(contador, nodo_, *a, **k):
        contador.registrar(nodo_, "fake", {"input_tokens": 50, "output_tokens": 10}, 0.1)
        return "Hola, ¿cuándo podés venir?"

    def estructurado(contador, nodo_, *a, **k):
        contador.registrar(nodo_, "fake", {"input_tokens": 50, "output_tokens": 10}, 0.1)
        return InterpretacionCierre(resultado="realizada", observacion="")

    monkeypatch.setattr(coordinador, "invocar_texto", texto)
    monkeypatch.setattr(avisos, "invocar_texto", texto)
    monkeypatch.setattr(coordinador, "invocar_estructurado", estructurado)


def test_los_runs_del_mantenimiento_llevan_su_modelo_y_no_los_del_chat(mlflow, monkeypatch):
    monkeypatch.setattr(config, "mantenimiento_llm_provider", "anthropic")
    monkeypatch.setattr(config, "mantenimiento_llm_model", "claude-haiku-5-5")
    _cuatro_pasos(monkeypatch)
    plan = SimpleNamespace(id=3, consorcio_id="demo-palmeras", tipo="Mantenimiento", equipo="Ascensor")
    avisos.redactar(plan, Contador(consorcio_id="demo-palmeras"), tarea_id=8)
    assert (mlflow.tags["proveedor"], mlflow.tags["modelo"]) == ("anthropic", "claude-haiku-5-5")
    assert not [k for k in mlflow.tags if k.startswith("modelo_")]


def test_todos_los_pasos_con_tarea_tienen_sesion(mlflow, monkeypatch):
    _cuatro_pasos(monkeypatch)
    plan = SimpleNamespace(id=3, consorcio_id="demo-palmeras", tipo="Mantenimiento", equipo="Ascensor")
    coordinador.redactar_pedido(replace(CONTEXTO, tarea_id=7), Contador(consorcio_id="demo-palmeras"))
    avisos.redactar(plan, Contador(consorcio_id="demo-palmeras"), tarea_id=7)
    coordinador.interpretar_cierre("Quedó funcionando", Contador(consorcio_id="demo-palmeras"), tarea_id=7, usuario_id=21)
    assert mlflow.sesiones == ["tarea-7", "tarea-7", "tarea-7"]
    assert mlflow.usuarios == ["21"]  # el cierre lo carga una persona de la administración


def test_cada_paso_mide_su_demora_y_si_fallo(mlflow):
    with trazar_paso("pedido", consorcio_id="demo-palmeras", tarea_id=1) as (_, contador):
        llamada_de_mentira(contador, "pedido")
    assert mlflow.metricas["excepcion"] == 0 and mlflow.metricas["segundos"] >= 0
    with pytest.raises(RuntimeError), trazar_paso("aviso", consorcio_id="demo-palmeras", tarea_id=1):
        raise RuntimeError("el modelo no respondió")
    assert mlflow.metricas["excepcion"] == 1 and mlflow.estados[-1] == "FAILED"
