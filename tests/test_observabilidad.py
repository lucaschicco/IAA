"""Trazas de MLflow de verdad: lo que los tests de `test_agente.py` no pueden ver con un MLflow de mentira.

- 16/11: la traza de un turno de reglamento quedaba "In progress", sin el span raíz ni el nodo
  `reglamento`: la consulta anidada volvía a llamar a `mlflow.set_experiment`, que reinicia el proveedor
  de trazas con la traza del turno todavía abierta.
- 18/11: `turnos.mlflow_traza_id` y las etiquetas de la consulta anidada iban a la traza del turno
  anterior: `get_last_active_trace_id` se actualiza recién cuando termina el span raíz.
- 28/11: los datos personales y la identidad se tapan antes de que el span salga hacia MLflow, y las
  trazas viejas, guardadas sin tapar, se borran con `borrar-trazas`
  (docs/desarrollo/2026-11-27-spec-privacidad-trazas.md, casos 7 a 10).

Usa MLflow real, con sqlite en una carpeta temporal y nunca el del proyecto. Cada guion corre en otro
proceso porque el autolog de LangChain y el destino de MLflow son globales: así no se filtran a los
demás tests, que corren con MLflow apagado (`conftest.py`)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml
from packaging.requirements import Requirement
from packaging.version import Version

RAIZ = Path(__file__).resolve().parents[1]

# Grafos de LangGraph de juguete y un resumen de las trazas guardadas, que el guion imprime como última línea
BASE = """
import json
from typing import TypedDict

import mlflow
from langgraph.graph import END, START, StateGraph

from consorcio import datos_personales
from consorcio.config import config
from consorcio.observabilidad import trazar_corrida

# Sin Postgres: los nombres conocidos de estas trazas son fijos
datos_personales.cargar_conocidos = lambda: datos_personales.Conocidos(nombres=["Juan Carlos Pérez"])


class Estado(TypedDict):
    texto: str


def paso(nombre):
    return lambda estado: {"texto": f"{estado['texto']} {nombre}"}


def grafo(*nodos):
    g = StateGraph(Estado)
    for nombre, funcion in nodos:
        g.add_node(nombre, funcion)
    nombres = [nombre for nombre, _ in nodos]
    g.add_edge(START, nombres[0])
    for origen, destino in zip(nombres, nombres[1:]):
        g.add_edge(origen, destino)
    g.add_edge(nombres[-1], END)
    return g.compile()


def consulta(n):
    def reglamento(estado):
        with trazar_corrida("consulta", {"origen": f"consulta-{n}"}):
            final = grafo(("buscar", paso("buscar")), ("verificar", paso("verificar"))).invoke(estado)
        return {"texto": final["texto"]}
    return reglamento


def trazas():
    experimento = mlflow.get_experiment_by_name(config.mlflow_experiment)
    return [
        {
            "id": t.info.trace_id,
            "estado": str(getattr(t.info.state, "value", t.info.state)),
            "raices": [s.name for s in t.data.spans if s.parent_id is None],
            "entrada": next((s.inputs for s in t.data.spans if s.parent_id is None), None),
            "spans": sorted(s.name for s in t.data.spans),
            "etiquetas": dict(t.info.tags),
            "metadata": dict(t.info.trace_metadata),
        }
        for t in mlflow.search_traces(locations=[experimento.experiment_id], return_type="list", flush=True)
    ]


def contenido():
    # Todo el texto que queda guardado: el resumen de cada traza y la entrada y la salida de cada span
    experimento = mlflow.get_experiment_by_name(config.mlflow_experiment)
    return [
        {
            "resumen": [t.info.request_preview, t.info.response_preview],
            "spans": [{"nombre": s.name, "entrada": s.inputs, "salida": s.outputs} for s in t.data.spans],
        }
        for t in mlflow.search_traces(locations=[experimento.experiment_id], return_type="list", flush=True)
    ]
"""

# Como un turno del agente: el nodo `reglamento` abre su propia corrida (la consulta) y corre otro grafo
# adentro, con la traza del turno abierta
TURNO_CON_CONSULTA = """
turno = grafo(("preparar", paso("preparar")), ("reglamento", consulta(1)), ("registrar", paso("registrar")))
with trazar_corrida("agente", {"canal": "prueba"}):
    turno.invoke({"texto": "hola"})
print(json.dumps(trazas()))
"""

# Un turno con modelos falsos por paso: el router (Haiku), `extraer` con el reranker y `redactar` con Qwen en Ollama
TURNO_CON_MODELOS_POR_PASO = """
from consorcio.consulta.esquemas import CitasExtraidas
from consorcio.llm import Contador, invocar_estructurado
from consorcio.observabilidad import etiquetar_traza_actual, span_paso

config.llm_provider, config.llm_model, config.llm_model_router = "fake", "", "haiku-falso"
config.llm_provider_redactar, config.llm_model_redactar, config.ollama_num_thread = "ollama", "qwen-falso", 4
config.consulta_extraer = "reranker"


def router(estado):
    invocar_estructurado(Contador(), "router", "sistema", "usuario", CitasExtraidas)
    with span_paso("extraer", "RERANKER", {"model": "mmarco", "umbral": -2.2}):
        pass
    etiquetar_traza_actual({"camino": "reglamento:respondida"})
    return {"texto": estado["texto"]}


with trazar_corrida("agente", {"canal": "prueba"}):
    grafo(("router", router)).invoke({"texto": "hola"})
experimento = mlflow.get_experiment_by_name(config.mlflow_experiment)
t = mlflow.search_traces(locations=[experimento.experiment_id], return_type="list", flush=True)[0]
spans = {s.name: {"tipo": s.span_type, **{k: v for k, v in s.attributes.items() if not k.startswith("mlflow.")}}
         for s in t.data.spans if s.span_type in ("LLM", "RERANKER")}
print(json.dumps({"spans": spans, "etiquetas": dict(t.info.tags)}))
"""


# Dos turnos seguidos, como `nodo_registrar`: anota el id de la traza desde adentro. Después, una
# corrida suelta (como una ingesta), que se etiqueta cuando su traza ya terminó.
DOS_TURNOS_Y_UNA_INGESTA = """
anotados = {}


def registro(n, traza):
    def registrar(estado):
        anotados[str(n)] = traza.traza_id()
        return {"texto": f"{estado['texto']} registrar"}
    return registrar


for n in (1, 2):
    with trazar_corrida("agente", {"canal": "prueba", "turno": str(n)}) as traza:
        turno = grafo(("preparar", paso("preparar")), ("reglamento", consulta(n)), ("registrar", registro(n, traza)))
        turno.invoke({"texto": f"turno {n}"})
with trazar_corrida("ingesta", {"origen": "ingesta"}):
    grafo(("clasificar", paso("clasificar"))).invoke({"texto": "pdf"})
print(json.dumps({"anotados": anotados, "trazas": trazas()}))
"""

# Tres turnos de dos conversaciones: `registrar` asocia la traza a la conversación y al usuario
TRES_TURNOS_EN_DOS_CONVERSACIONES = """
def registro(conversacion, usuario, traza):
    def registrar(estado):
        traza.asociar_conversacion(conversacion, usuario)
        return {"texto": f"{estado['texto']} registrar"}
    return registrar


for n, conversacion, usuario in ((1, "conv-a", 7), (2, "conv-a", 7), (3, "conv-b", 8)):
    with trazar_corrida("agente", {"canal": "prueba"}) as traza:
        grafo(("preparar", paso("preparar")), ("registrar", registro(conversacion, usuario, traza))).invoke(
            {"texto": f"turno {n}"}
        )
print(json.dumps(trazas()))
"""


# Caso 7: un mail, un DNI, un teléfono, un nombre por patrón y uno conocido, en la entrada y en la salida
TURNO_CON_DATOS_PERSONALES = """
MENSAJE = ("Soy Juan Carlos Pérez, mi mail es ana.perez@ejemplo.com y mi DNI 12345678. "
           "Llamame al 11 4567-8901 o hablá con la Sra. Ana Torres")


def responder(estado):
    return {"texto": "Recibido: " + estado["texto"]}


with trazar_corrida("agente", {"canal": "prueba"}):
    grafo(("responder", responder)).invoke({"texto": MENSAJE})
print(json.dumps(contenido()))
"""

# Caso 8: el estado del agente lleva la identidad del turno, como en `agente/grafo.py`
TURNO_CON_IDENTIDAD = """
from consorcio.identidad import Identidad


class EstadoTurno(TypedDict):
    texto: str
    identidad: Identidad


g = StateGraph(EstadoTurno)
g.add_node("preparar", lambda estado: {"texto": estado["texto"] + " preparado"})
g.add_edge(START, "preparar")
g.add_edge("preparar", END)
identidad = Identidad(usuario_id=4242, consorcio_id="consorcio-secreto", rol="propietario", unidades=(3,),
                      roles=frozenset({"propietario"}))
with trazar_corrida("agente", {"canal": "prueba"}):
    g.compile().invoke({"texto": "hola", "identidad": identidad})
print(json.dumps(contenido()))
"""

# Caso 9: si tapar falla, MLflow mandaría el span sin tapar; el nuestro tiene que borrar el texto
TAPAR_FALLA = """
def falla(*args, **kwargs):
    raise RuntimeError("tapar falló")


datos_personales.tapar_valor = falla
with trazar_corrida("agente", {"canal": "prueba"}):
    grafo(("responder", paso("respondido"))).invoke({"texto": "mi mail es ana.perez@ejemplo.com"})
print(json.dumps(contenido()))
"""


# Caso 10: tres trazas viejas, una justo en la fecha límite, una de ahora y un run
BORRAR_TRAZAS_VIEJAS = """
from datetime import UTC, date, datetime

from consorcio.observabilidad import borrar_trazas

mlflow.set_tracking_uri(config.mlflow_tracking_uri)
experimento = mlflow.set_experiment(config.mlflow_experiment)


def traza(nombre, cuando=None):
    inicio = None if cuando is None else int(cuando.timestamp() * 1_000_000_000)
    mlflow.start_span_no_context(nombre, inputs={"texto": nombre}, start_time_ns=inicio).end()


traza("vieja 1", datetime(2026, 1, 10, tzinfo=UTC))
traza("vieja 2", datetime(2026, 1, 31, 23, 59, tzinfo=UTC))
traza("justo", datetime(2026, 2, 1, tzinfo=UTC))
traza("nueva")
with mlflow.start_run(run_name="corrida"):
    pass


def nombres():
    trazas = mlflow.search_traces(locations=[experimento.experiment_id], return_type="list", flush=True)
    return sorted(t.data.spans[0].name for t in trazas)


antes = nombres()  # también espera a que MLflow termine de guardar las cuatro
contadas = borrar_trazas(date(2026, 2, 1))
despues_de_contar = nombres()
borradas = borrar_trazas(date(2026, 2, 1), confirmar=True)
runs = mlflow.search_runs([experimento.experiment_id], output_format="list")
print(json.dumps({"antes": antes, "contadas": contadas, "despues_de_contar": despues_de_contar, "borradas": borradas,
                  "quedan": nombres(), "runs": len(runs)}))
"""


def _correr(guion: str, tmp_path: Path):
    entorno = {
        **os.environ,
        "MLFLOW_TRACKING_URI": f"sqlite:///{tmp_path / 'mlflow.db'}",
        "MLFLOW_EXPERIMENT": "prueba-trazas",
        "PYTHONPATH": os.pathsep.join(filter(None, [str(RAIZ / "src"), os.environ.get("PYTHONPATH")])),
    }
    # En la carpeta temporal: un experimento nuevo guarda sus artefactos en ./mlruns
    salida = subprocess.run(
        [sys.executable, "-c", BASE + guion], cwd=tmp_path, env=entorno, capture_output=True, text=True,
        timeout=300,
    )
    assert salida.returncode == 0, salida.stderr[-3000:]
    return json.loads(salida.stdout.strip().splitlines()[-1])


def _por_entrada(trazas: list[dict]) -> dict[str, dict]:
    return {(t["entrada"] or {}).get("texto"): t for t in trazas}


def test_la_consulta_anidada_deja_completa_la_traza_del_turno(tmp_path):
    trazas = _correr(TURNO_CON_CONSULTA, tmp_path)

    assert len(trazas) == 1, trazas  # la consulta queda dentro de la traza del turno, no en otra
    traza = trazas[0]
    assert traza["estado"] == "OK", traza
    assert traza["raices"] == ["LangGraph"], traza
    assert {"preparar", "reglamento", "buscar", "verificar", "registrar"} <= set(traza["spans"]), traza


def test_cada_paso_deja_su_span_con_el_modelo_que_corrio(tmp_path):
    """02/12: la traza decía un solo modelo (Haiku, anthropic) y no tenía un span por paso."""
    salida = _correr(TURNO_CON_MODELOS_POR_PASO, tmp_path)
    spans, etiquetas = salida["spans"], salida["etiquetas"]
    assert spans["router"]["tipo"] == "LLM" and spans["router"]["model"] == "haiku-falso", spans
    assert spans["router"]["provider"] == "fake" and "tokens_entrada" in spans["router"], spans
    assert (spans["extraer"]["tipo"], spans["extraer"]["umbral"]) == ("RERANKER", -2.2), spans
    assert etiquetas["camino"] == "reglamento:respondida"
    assert etiquetas["modelo_router"] == "fake:haiku-falso" and etiquetas["modelo_redactar"] == "ollama:qwen-falso"
    assert etiquetas["modelo_extraer"].startswith("onnx:") and "modelo" not in etiquetas, etiquetas


def test_cada_turno_anota_y_etiqueta_su_propia_traza(tmp_path):
    salida = _correr(DOS_TURNOS_Y_UNA_INGESTA, tmp_path)
    trazas = _por_entrada(salida["trazas"])
    assert set(trazas) == {"turno 1", "turno 2", "pdf"}, salida["trazas"]

    for n in ("1", "2"):
        traza = trazas[f"turno {n}"]
        # Lo que `turnos.mlflow_traza_id` guarda: la traza de este turno, no la del anterior
        assert salida["anotados"][n] == traza["id"], (n, salida["anotados"], traza["id"])
        assert traza["etiquetas"].get("turno") == n, traza["etiquetas"]
        # La consulta anidada etiqueta la traza de su turno
        assert traza["etiquetas"].get("origen") == f"consulta-{n}", traza["etiquetas"]
    assert trazas["pdf"]["etiquetas"].get("origen") == "ingesta", trazas["pdf"]["etiquetas"]


def test_la_traza_del_turno_dice_de_que_conversacion_y_de_que_usuario_es(tmp_path):
    """Lo que usa la vista Sessions de MLflow para mostrar una conversación completa."""
    trazas = _por_entrada(_correr(TRES_TURNOS_EN_DOS_CONVERSACIONES, tmp_path))

    asociadas = {
        texto: (t["metadata"].get("mlflow.trace.session"), t["metadata"].get("mlflow.trace.user"))
        for texto, t in trazas.items()
    }
    assert asociadas == {"turno 1": ("conv-a", "7"), "turno 2": ("conv-a", "7"), "turno 3": ("conv-b", "8")}


def test_las_trazas_guardan_el_texto_con_los_datos_personales_tapados(tmp_path):
    trazas = _correr(TURNO_CON_DATOS_PERSONALES, tmp_path)

    assert len(trazas) == 1, trazas
    guardado = json.dumps(trazas, ensure_ascii=False)
    for dato in ("ana.perez@ejemplo.com", "12345678", "4567-8901", "Juan Carlos", "Ana Torres"):
        assert dato not in guardado, dato
    for marca in ("[MAIL]", "[DNI]", "[TELEFONO]", "Sra. [NOMBRE]", "Recibido: Soy [NOMBRE]"):
        assert marca in guardado, marca
    # El resumen de la traza (las columnas Input y Output de la lista) se arma con lo ya tapado
    assert all("[MAIL]" in parte for parte in trazas[0]["resumen"]), trazas[0]["resumen"]


def test_la_identidad_del_turno_no_queda_en_ningun_span(tmp_path):
    trazas = _correr(TURNO_CON_IDENTIDAD, tmp_path)

    guardado = json.dumps(trazas, ensure_ascii=False)
    assert "4242" not in guardado and "consorcio-secreto" not in guardado, guardado
    assert "[identidad]" in guardado and "hola preparado" in guardado, guardado


def test_si_tapar_falla_el_span_se_guarda_sin_texto(tmp_path):
    trazas = _correr(TAPAR_FALLA, tmp_path)

    assert "ana.perez" not in json.dumps(trazas), trazas
    spans = trazas[0]["spans"]
    assert spans and all(s["entrada"] == s["salida"] == "[no se pudo tapar]" for s in spans), spans


def test_borrar_trazas_cuenta_sin_confirmar_y_borra_solo_las_anteriores(tmp_path):
    salida = _correr(BORRAR_TRAZAS_VIEJAS, tmp_path)

    assert salida["antes"] == ["justo", "nueva", "vieja 1", "vieja 2"], salida
    assert salida["contadas"]["anteriores"] == 2 and salida["contadas"]["borradas"] == 0, salida
    assert salida["despues_de_contar"] == ["justo", "nueva", "vieja 1", "vieja 2"], salida  # contar no borra
    assert salida["borradas"]["borradas"] == 2, salida
    assert salida["quedan"] == ["justo", "nueva"], salida  # la de las 00:00 del día límite queda
    assert salida["runs"] == 1, salida  # los runs y sus archivos no se tocan


def test_borrar_trazas_sin_mlflow_configurado_avisa_y_no_hace_nada(capsys):
    """Los tests corren con MLflow apagado (`conftest.py`)."""
    from consorcio import cli

    with pytest.raises(SystemExit) as fin:
        cli.main(["borrar-trazas", "--hasta", "2026-02-01"])
    assert fin.value.code == 1
    assert "MLFLOW_TRACKING_URI" in capsys.readouterr().err


def test_mlflow_se_publica_solo_en_la_maquina_local():
    """Sin login y con textos de todos los consorcios (docs/observabilidad.md): hasta el 20/11 cualquiera
    en la misma red podía abrirlo. Adentro escucha en todas las interfaces para que la app lo alcance."""
    mlflow = yaml.safe_load((RAIZ / "docker-compose.yml").read_text(encoding="utf-8"))["services"]["mlflow"]
    assert mlflow["ports"] == ["127.0.0.1:5000:5000"]
    assert "--host 0.0.0.0 --port 5000" in mlflow["command"]


def test_mlflow_tiene_version_fija():
    """Los arreglos del 17/11 y del 18/11 dependen de cómo se comporta MLflow 3.18, sobre todo la librería
    que corre dentro de la app. Con la imagen en `latest` y la librería en `>=3.0`, un Codespace nuevo podía
    bajar otra versión. Servidor y librería quedan en la misma versión."""
    imagen = yaml.safe_load((RAIZ / "docker-compose.yml").read_text(encoding="utf-8"))["services"]["mlflow"]["image"]
    nombre, _, etiqueta = imagen.rpartition(":")
    assert nombre == "ghcr.io/mlflow/mlflow"
    assert re.fullmatch(r"v\d+\.\d+\.\d+", etiqueta), imagen
    version = Version(etiqueta.removeprefix("v"))
    dependencias = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    libreria = next(r for r in map(Requirement, dependencias) if r.name == "mlflow-skinny")
    assert libreria.specifier.contains(version), libreria
    assert not libreria.specifier.contains(f"{version.major}.{version.minor + 1}.0"), libreria
