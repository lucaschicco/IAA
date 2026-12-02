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
    assert mlflow.tags["skill_version"] == "sin-skill"  # skills/mantenimiento todavía no existe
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


@pytest.mark.parametrize("paso, consorcio", [("otro", "demo-palmeras"), ("pedido", None), ("pedido", "")])
def test_paso_y_consorcio_son_obligatorios(paso, consorcio):
    with pytest.raises(ValueError), trazar_paso(paso, consorcio_id=consorcio):
        pass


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
