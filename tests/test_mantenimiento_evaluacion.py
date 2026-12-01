"""Set de evaluación del mantenimiento, paso siguiente, baseline y comando. Sin base y sin modelo."""
from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import date, datetime, time, timedelta
from typing import get_args

import pytest

from consorcio.cli import main
from consorcio.mantenimiento import evaluar
from consorcio.mantenimiento.baseline import interpretar_cierre, interpretar_proveedor
from consorcio.mantenimiento.interpretacion import (
    Contexto,
    Intencion,
    InterpretacionCierre,
    InterpretacionProveedor,
    Paso,
    Resultado,
    paso_siguiente,
)
from consorcio.mantenimiento.tareas import ZONA

COLUMNAS = ["id", "tipo", "particion", "ahora", "limite", "horario", "ocupados", "duracion_minutos", "mensaje_previo", "mensaje",
            "etiqueta", "inicio_esperado", "paso_esperado", "nota", "autor"]
# Los que escribió Claude, por tipo y etiqueta. Los de Daniela se suman aparte, solo en test
CANTIDADES = {("proveedor", "acepta"): 8, ("proveedor", "propone"): 10, ("proveedor", "ambigua"): 6, ("proveedor", "pregunta"): 4,
              ("proveedor", "rechaza"): 4, ("proveedor", "cancela"): 4, ("cierre", "realizada"): 6, ("cierre", "no_vino"): 4,
              ("cierre", "no_pudo_entrar"): 3, ("cierre", "parcial"): 3, ("cierre", "requiere_seguimiento"): 4}


def test_el_csv_es_valido():
    with open(evaluar.RUTA_CASOS, encoding="utf-8", newline="") as f:
        lector = csv.DictReader(f)
        casos = list(lector)
    assert lector.fieldnames == COLUMNAS
    assert len({c["id"] for c in casos}) == len(casos)
    assert Counter((c["tipo"], c["etiqueta"]) for c in casos if c["autor"] == "claude") == CANTIDADES
    assert all(c["particion"] == "test" for c in casos if c["autor"] != "claude")
    for c in casos:
        assert c["particion"] in ("dev", "test") and c["autor"] in ("claude", "daniela") and c["mensaje"], c["id"]
        assert c["etiqueta"] in get_args(Intencion if c["tipo"] == "proveedor" else Resultado), c["id"]
        assert c["paso_esperado"] in get_args(Paso), c["id"]
        assert bool(c["inicio_esperado"]) == (c["etiqueta"] in ("acepta", "propone")), c["id"]
        inicio = evaluar.leer_fecha(c["inicio_esperado"]) if c["inicio_esperado"] else None
        # Con la etiqueta y la fecha correctas se llega al paso esperado
        perfecta = (InterpretacionProveedor(intencion=c["etiqueta"], inicio=inicio) if c["tipo"] == "proveedor"
                    else InterpretacionCierre(resultado=c["etiqueta"]))
        assert paso_siguiente(perfecta, evaluar.contexto_de(c)) == c["paso_esperado"], c["id"]
    # En cada partición hay propuestas que sirven y que no
    propuestas = {(c["particion"], c["paso_esperado"]) for c in casos if c["etiqueta"] == "propone"}
    assert propuestas == {(p, paso) for p in ("dev", "test") for paso in ("proponer_fecha", "repreguntar")}


# Jueves 10/12/2026 a las 10:00, con una visita ya confirmada de 14 a 15
CONTEXTO = Contexto(ahora=datetime(2026, 12, 3, 9, tzinfo=ZONA), limite=date(2026, 12, 18), duracion=timedelta(minutes=60),
                    horario={dia: (time(9), time(18)) for dia in range(5)},
                    ocupados=[(datetime(2026, 12, 10, 14, tzinfo=ZONA), datetime(2026, 12, 10, 15, tzinfo=ZONA))])
LIBRE = datetime(2026, 12, 10, 10)


@pytest.mark.parametrize("intencion, inicio, paso", [
    ("acepta", LIBRE, "proponer_fecha"),
    ("propone", LIBRE, "proponer_fecha"),
    ("acepta", None, "repreguntar"),
    ("propone", None, "repreguntar"),
    ("propone", datetime(2026, 12, 8, 10), "repreguntar"),  # feriado
    ("propone", datetime(2026, 12, 10, 20), "repreguntar"),  # fuera de horario
    ("propone", datetime(2026, 12, 21, 10), "repreguntar"),  # después del límite
    ("acepta", datetime(2026, 12, 10, 14, 30), "repreguntar"),  # choca con una visita
    ("acepta", datetime(2026, 12, 3, 15), "repreguntar"),  # hoy
    ("ambigua", LIBRE, "repreguntar"),
    ("pregunta", None, "repreguntar"),
    ("rechaza", None, "escalar"),
    ("cancela", LIBRE, "reprogramar"),
])
def test_paso_siguiente_del_proveedor(intencion, inicio, paso):
    assert paso_siguiente(InterpretacionProveedor(intencion=intencion, inicio=inicio), CONTEXTO) == paso


@pytest.mark.parametrize("resultado, paso", [
    ("realizada", "cerrar"), ("no_vino", "reprogramar"), ("no_pudo_entrar", "escalar"), ("parcial", "escalar"),
    ("requiere_seguimiento", "escalar"),
])
def test_paso_siguiente_del_cierre(resultado, paso):
    assert paso_siguiente(InterpretacionCierre(resultado=resultado), CONTEXTO) == paso


def test_el_baseline_acierta_los_casos_claros():
    ahora = datetime(2026, 12, 3, 9, tzinfo=ZONA)
    ofrecido = "¿Te sirve el jueves 10/12 a las 10:00?"

    def proveedor(mensaje, previo=""):
        i = interpretar_proveedor(mensaje, previo, ahora)
        return i.intencion, i.inicio

    assert proveedor("Dale, el jueves 10/12 a las 10 voy", ofrecido) == ("acepta", LIBRE)
    assert proveedor("Puedo el 11/12 a las 15:30") == ("propone", datetime(2026, 12, 11, 15, 30))
    assert proveedor("No hacemos ese trabajo, busquen otro") == ("rechaza", None)
    assert proveedor("mañana a las 9") == ("propone", datetime(2026, 12, 4, 9))
    assert interpretar_cierre("Hicieron el trabajo completo, todo ok").resultado == "realizada"
    assert interpretar_cierre("No vino nadie en todo el día").resultado == "no_vino"


def test_el_comando_corre_dev_y_se_niega_a_correr_test_sin_confirmar(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evaluar, "DIR_EVALUACIONES", tmp_path)
    assert main(["evaluar-mantenimiento", "--particion", "test"]) == 2
    assert "--confirmar-test" in capsys.readouterr().err and not list(tmp_path.iterdir())

    assert main(["evaluar-mantenimiento"]) == 0
    assert "baseline en dev" in capsys.readouterr().out
    (archivo,) = tmp_path.iterdir()
    assert archivo.name.endswith("-mantenimiento-baseline-dev.json")
    salida = json.loads(archivo.read_text(encoding="utf-8"))
    assert salida["n"] == len(salida["detalle"]) == sum(t["n"] for t in salida["tipos"].values()) == 33
    assert {autor: r["n"] for autor, r in salida["autores"].items()} == {"claude": 33}
    assert salida["total"]["costo_usd"]["total"] == 0 and salida["total"]["segundos"]["mediana"] == 0
