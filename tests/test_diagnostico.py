"""`consorcio diagnosticar-agente`: casos 1 a 6 de `docs/evaluaciones/2026-11-29-spec-ciclo-dev.md`."""
from __future__ import annotations

import json

import pytest
from apoyo_web import vaciar_y_sembrar
from sqlalchemy import text

from consorcio import cli
from consorcio.agente import diagnostico
from consorcio.agente.diagnostico import (
    MARCA_PROPUESTAS,
    DiagnosticoNoPermitido,
    categoria,
    diagnosticar,
    guardar_informe,
)
from consorcio.agente.evaluar import evaluar_agente
from consorcio.almacen import postgres
from consorcio.config import config


def fila(id_: str, camino="reglamento", intencion=None, resultado="respondida", acierta_resultado=True,
         contiene=None, mensaje="¿Se permiten mascotas?") -> dict:
    intencion = intencion or camino
    return {"id": id_, "camino": camino, "mensaje": mensaje, "intencion": intencion, "resultado": resultado,
            "acierta_intencion": intencion == camino, "acierta_resultado": acierta_resultado, "contiene": contiene,
            "respuesta": "…", "mlflow_traza_id": f"tr-{id_}", "turno_id": int(id_)}


def corrida(filas: list[dict], particion="dev") -> dict:
    return {"particion": particion, "fecha": "2026-11-29T18:00:00+00:00", "modelo": "fake",
            "routers": {"modelo": {"detalle": filas}}}


ROUTER_OK = {"intencion": "reglamento"}


def test_una_fila_de_cada_categoria():
    """Caso 1."""
    casos = {
        "1": (fila("1", resultado="error", acierta_resultado=False), ROUTER_OK, {"error": "429 RESOURCE_EXHAUSTED"}, "proveedor"),
        "2": (fila("2", acierta_resultado=False), None, {}, "sin_traza"),
        "3": (fila("3", camino="expensas", intencion="reglamento", acierta_resultado=False), ROUTER_OK, {}, "intencion"),
        "4": (fila("4", camino="expensas", resultado="sin_datos", acierta_resultado=False, mensaje="¿Y la de julio?"),
              {"intencion": "expensas", "periodo": "2024-07"}, {}, "dato_no_dicho"),
        "5": (fila("5", camino="expensas", resultado="sin_datos", acierta_resultado=False, mensaje="¿Y la de julio?"),
              {"intencion": "expensas"}, {}, "expensas_sin_datos"),
        "6": (fila("6", resultado="derivada", acierta_resultado=False), ROUTER_OK,
              {"motivo": "la búsqueda no encontró secciones relacionadas"}, "busqueda"),
        "7": (fila("7", resultado="derivada", acierta_resultado=False), ROUTER_OK,
              {"motivo": "cita no verificada: no aparece en la página"}, "cita"),
        "8": (fila("8", resultado="derivada", acierta_resultado=False), ROUTER_OK,
              {"motivo": "el modelo no encontró respaldo en las fuentes"}, "citas_no_alcanzan"),
        "9": (fila("9", resultado="derivada", acierta_resultado=False), ROUTER_OK,
              {"motivo": "respuesta sin respaldo: trae montos que no están en la cita"}, "control"),
        "10": (fila("10", contiene=False), ROUTER_OK, {}, "contenido"),
        "11": (fila("11", acierta_resultado=False, resultado="sin_datos"), ROUTER_OK, {}, "sin_clasificar"),
    }
    diag = diagnosticar(
        corrida([c[0] for c in casos.values()]),
        leer_router=lambda traza: casos[traza.removeprefix("tr-")][1],
        leer_contexto=lambda turno, mensaje: {"error": None, "motivo": None, "textos_del_vecino": [mensaje],
                                              **casos[str(turno)][2]},
    )
    assert {f["id"]: f["categoria"] for f in diag["filas"]} == {k: c[3] for k, c in casos.items()}
    assert diag["fallas"] == 11 and diag["por_categoria"]["proveedor"] == 1


def test_el_anio_inventado_del_29_11():
    """Caso 2: "2024-08" ante "agosto" es un dato que el vecino no dijo; un año dicho antes en la
    conversación, no."""
    f = fila("3", camino="expensas", resultado="sin_datos", acierta_resultado=False,
             mensaje="¿Cuánto tengo que pagar de expensas en agosto?")
    router = {"intencion": "expensas", "periodo": "2024-08", "propia": True}
    ctx = {"textos_del_vecino": [f["mensaje"]]}
    assert categoria(f, router, ctx) == "dato_no_dicho"
    ctx_con_anio = {"textos_del_vecino": ["rubros de julio de 2024", f["mensaje"]]}
    assert categoria(f, router, ctx_con_anio) == "expensas_sin_datos"


@pytest.mark.parametrize("unidad, mensaje, dicha", [
    ("2-B", "¿Cuánto paga la unidad 2-B?", True),
    ("2-B", "¿cuánto paga el 2b?", True),
    ("3", "¿Cuánto paga la UF 3?", True),
    ("3", "¿Cuánto pagó en 2023?", False),
    ("4-C", "¿Cuánto paga la 2-B?", False),
])
def test_la_unidad_tiene_que_estar_en_el_mensaje(unidad, mensaje, dicha):
    assert (diagnostico.dato_no_dicho({"unidad": unidad}, [mensaje]) is None) == dicha


def test_la_unidad_propia_no_cuenta_como_inventada():
    assert diagnostico.dato_no_dicho({"unidad": "3", "propia": True}, ["¿Cuánto pago?"]) is None


def test_fila_sin_traza_no_rompe():
    """Caso 3."""
    f = {**fila("1", acierta_resultado=False), "mlflow_traza_id": None}
    diag = diagnosticar(corrida([f]), leer_contexto=lambda t, m: {"textos_del_vecino": [m]})
    assert diag["filas"][0]["categoria"] == "sin_traza" and diag["sin_trazas"]


def test_una_corrida_de_test_no_se_diagnostica(tmp_path):
    """Caso 4: corta sin escribir nada."""
    ruta = tmp_path / "2026-11-29-agente-test.json"
    ruta.write_text(json.dumps(corrida([fila("1", acierta_resultado=False)], particion="test")), encoding="utf-8")
    with pytest.raises(DiagnosticoNoPermitido):
        diagnostico.leer_corrida(ruta)
    with pytest.raises(DiagnosticoNoPermitido):
        diagnosticar(corrida([], particion="test"))
    assert cli.main(["diagnosticar-agente", str(ruta)]) == 2
    assert list(tmp_path.iterdir()) == [ruta]


def test_las_filas_que_aciertan_no_aparecen(tmp_path):
    """Caso 6."""
    diag = diagnosticar(corrida([fila("1"), fila("2", contiene=True), fila("3", contiene=False)]),
                        leer_router=lambda t: ROUTER_OK, leer_contexto=lambda t, m: {"textos_del_vecino": [m]})
    assert [f["id"] for f in diag["filas"]] == ["3"]
    texto = guardar_informe(diag, tmp_path).read_text(encoding="utf-8")
    assert "## Fila 3" in texto and "## Fila 1" not in texto and "## Fila 2" not in texto


def test_el_informe_conserva_las_propuestas(tmp_path):
    diag = diagnosticar(corrida([fila("1", contiene=False)]), leer_router=lambda t: ROUTER_OK,
                        leer_contexto=lambda t, m: {"textos_del_vecino": [m]})
    ruta = guardar_informe(diag, tmp_path)
    ruta.write_text(ruta.read_text(encoding="utf-8").replace(
        "Las completa `/ciclo-dev diagnosticar`.", "1. Propuesta escrita a mano."), encoding="utf-8")
    texto = guardar_informe(diag, tmp_path).read_text(encoding="utf-8")
    assert texto.count(MARCA_PROPUESTAS) == 1 and "1. Propuesta escrita a mano." in texto


def test_corrida_mas_reciente_ignora_las_copias(tmp_path):
    for nombre in ("2026-11-28-agente-dev.json", "2026-11-29-agente-dev-skill-0.1.3.json", "2026-11-29-agente-test.json"):
        (tmp_path / nombre).write_text("{}", encoding="utf-8")
    assert diagnostico.corrida_mas_reciente(tmp_path).name == "2026-11-28-agente-dev.json"


def test_comparar_fila_por_fila(tmp_path):
    """Umbral de C: una fila que acertaba y deja de acertar, o una derivación de menos, no pasan; cambiar un
    acierto por otro no se esconde en el total."""
    antes = corrida([fila("1"), fila("2", acierta_resultado=False, resultado="derivada"), fila("3", contiene=True)])
    igual_total = corrida([fila("1", acierta_resultado=False, resultado="derivada"), fila("2"), fila("3", contiene=True)])
    res = diagnostico.comparar(antes, igual_total)
    assert res["empeoran"] == ["1:acierta_resultado"] and res["mejoran"] == ["2:acierta_resultado"] and not res["pasa"]

    mejor = corrida([fila("1"), fila("2"), fila("3", contiene=True)])
    assert diagnostico.comparar(antes, mejor)["pasa"]
    con_de_menos = corrida([fila("1"), fila("2"), {**fila("3", contiene=True), "derivacion_de_menos": True}])
    assert diagnostico.comparar(antes, con_de_menos)["derivaciones_de_menos"] == ["3"]

    (tmp_path / "a.json").write_text(json.dumps(antes), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps(igual_total), encoding="utf-8")
    assert cli.main(["diagnosticar-agente", str(tmp_path / "b.json"), "--comparar", str(tmp_path / "a.json")]) == 1
    with pytest.raises(DiagnosticoNoPermitido):
        diagnostico.comparar(antes, corrida([], particion="test"))


# ------------------------------------------------------------------ con la base de prueba

@pytest.fixture
def base(monkeypatch):
    vaciar_y_sembrar()
    monkeypatch.setattr(config, "fake_guionado", True)
    yield
    with postgres.engine().begin() as con:
        con.execute(text("TRUNCATE turnos, mensajes, conversaciones, solicitudes, consultas CASCADE"))


def test_sin_mlflow_todo_queda_sin_traza(base, tmp_path, monkeypatch):
    """Caso 5, con turnos reales: el contexto sale de Postgres y, sin MLflow, nada se adivina."""
    monkeypatch.setattr(config, "mlflow_tracking_uri", "")
    ruta = tmp_path / "mensajes.csv"
    ruta.write_text(
        "id,particion,consorcio,usuario,conversacion,mensaje,intencion_esperada,resultado_esperado,debe_contener,estilo,nota\n"
        "1,dev,demo-palmeras,demo-prop-palmeras,,Pasame una receta de empanadas,fuera_de_alcance,fuera_de_alcance,,directo,\n",
        encoding="utf-8")
    res = evaluar_agente(str(ruta), "dev", "palabras")
    diag = diagnosticar(res, "palabras")
    assert [f["categoria"] for f in diag["filas"]] == ["sin_traza"] and diag["sin_trazas"]
    assert "Sin trazas de MLflow" in diagnostico.informe(diag)
