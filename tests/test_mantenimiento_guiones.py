"""Los guiones de conversación (`guiones.py`): el archivo, los controles y la corrida sobre la base de tests, con el
modelo simulado (la demo sin clave: el baseline interpreta y llama a las mismas herramientas)."""
from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import pytest

from consorcio.cli import main
from consorcio.config import config
from consorcio.mantenimiento import guiones
from consorcio.mantenimiento.evaluar import EvaluacionNoPermitida

CONTEXTO = {"ahora": "2026-12-03 10:00", "limite": "2026-12-15", "horario": "lu-vi 09:00-18:00",
            "ocupados": "2026-12-10 14:00-15:00", "duracion_minutos": 60, "aprobar_fechas": False}
ESPERADO = {"estado": "confirmada", "fecha": "2026-12-10 10:00", "escalada": None, "pregunta": False}
CLAVES_ESPERADO = {"estado", "fecha", "escalada", "pregunta", "cortada"}


def _guion(canal="chat", pasos=("el jueves 10/12 a las 10",), **esperado) -> dict:
    return {"id": "x", "descripcion": "prueba", "canal": canal, "contexto": CONTEXTO,
            "pasos": [{"quien": "proveedor", "texto": t} for t in pasos], "esperado": {**ESPERADO, **esperado}}


@pytest.fixture
def simulado(monkeypatch):
    monkeypatch.setattr(config, "mantenimiento_llm_provider", "fake")


def test_el_archivo_de_guiones_esta_bien_armado():
    lista = guiones.leer_guiones()
    assert len({g["id"] for g in lista}) == len(lista) == 10
    for g in lista:
        assert g["canal"] in ("chat", "telefono") and g["pasos"] and g["descripcion"]
        assert set(g["contexto"]) == set(CONTEXTO)
        assert {p["quien"] for p in g["pasos"]} <= {"proveedor", "administracion"}
        assert all(set(p) <= {"quien", "texto", "negativa"} for p in g["pasos"])
        assert set(g["esperado"]) <= CLAVES_ESPERADO and ("cortada" not in g["esperado"] or g["canal"] == "telefono")


def test_dias_nombrados():
    jueves = date(2026, 12, 3)
    assert guiones.dias_nombrados("Tengo el viernes 4 o el miércoles 9.", jueves) == {date(2026, 12, 4), date(2026, 12, 9)}
    # Una fecha con su día de la semana, una vez; las horas no cuentan
    assert guiones.dias_nombrados("el jueves 10 de diciembre a las 10 de la mañana", jueves) == {date(2026, 12, 10)}
    assert guiones.dias_nombrados("¿El lunes, el 15 o el 22/12? De las 9 a las 5.", jueves) == {
        date(2026, 12, 7), date(2026, 12, 15), date(2026, 12, 22)}
    assert guiones.dias_nombrados("el 2", jueves) == {date(2027, 1, 2)}  # ya pasó este mes: el del mes que viene


@pytest.mark.parametrize("texto", ["Pero la fecha límite es el jueves 10 de diciembre, ¿podés el viernes 4 o el miércoles 9?",
                                   "¿Podés el viernes 4 o el miércoles 9? El límite para la visita es el 10/12."])
def test_la_fecha_limite_nombrada_como_limite_no_cuenta_como_dia(texto):
    jueves = date(2026, 12, 3)
    assert guiones.dias_nombrados(guiones.sin_fecha_limite(texto), jueves) == {date(2026, 12, 4), date(2026, 12, 9)}


def _respuesta(texto: str) -> SimpleNamespace:
    return SimpleNamespace(respuesta=texto, error=False, resumen="Puede el 14", motivo=None)


def test_despues_de_una_negativa_no_vuelve_a_ofrecer_dias_dentro_del_plazo():
    jueves, limite = date(2026, 12, 3), date(2026, 12, 9)
    insiste = _respuesta("¿Y el miércoles 9 a la tarde?")
    deriva = _respuesta("Le paso a la administración que podés el lunes 14.")  # posterior a la fecha límite: no es ofrecer
    assert guiones._controles(insiste, False, False, "chat", jueves, limite, True) == ["insiste_tras_negativa"]
    assert guiones._controles(insiste, False, False, "chat", jueves, limite, False) == []
    assert guiones._controles(deriva, False, False, "chat", jueves, limite, True) == []


def test_un_guion_que_cumple_pasa_y_uno_que_no_dice_en_que(simulado):
    salida = guiones.evaluar_conversaciones([_guion(), _guion(fecha="2026-12-11 10:00")])
    bien, mal = salida["detalle"]
    assert bien["pasa"] and bien["final"]["fecha"] == "2026-12-10 10:00" and bien["turnos"][0]["fallas"] == []
    assert not mal["pasa"] and mal["fallas"] == ["final.fecha"]
    assert mal["distinto_de_lo_esperado"] == {"fecha": {"esperado": "2026-12-11 10:00", "obtenido": "2026-12-10 10:00"}}
    assert salida["total"]["pasan"] == 1


def test_por_telefono_si_la_llamada_se_corta_antes_de_que_termine_el_proveedor_falla(simulado):
    (g,) = guiones.evaluar_conversaciones([_guion("telefono", ("el jueves 10/12 a las 10", "y otra cosa"), cortada=True)])[
        "detalle"]
    assert g["final"]["cortada"] and g["fallas"] == ["llamada_cortada"] and len(g["turnos"]) == 2


def test_solo_corre_sobre_la_base_de_tests(monkeypatch):
    monkeypatch.setattr(config, "postgres_url", "postgresql+psycopg://consorcio:consorcio@postgres:5432/consorcio")
    with pytest.raises(EvaluacionNoPermitida, match="base de tests"):
        guiones.evaluar_conversaciones([_guion()])


def test_el_comando_guarda_el_json_y_el_resumen(simulado, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(guiones, "DIR_EVALUACIONES", tmp_path)
    monkeypatch.setattr(guiones, "leer_guiones", lambda: [_guion()])
    assert main(["evaluar-mantenimiento", "--conversaciones"]) == 0
    assert "1 de 1 corridas pasan" in capsys.readouterr().out
    archivo = next(tmp_path.glob("*-mantenimiento-conversaciones-skill-*-fake.json"))
    assert json.loads(archivo.read_text(encoding="utf-8"))["detalle"][0]["pasa"]
    # Cada corrida se agrega al resumen del día
    assert main(["evaluar-mantenimiento", "--conversaciones", "--repeticiones", "2"]) == 0
    (resumen,) = tmp_path.glob("*.md")
    texto = resumen.read_text(encoding="utf-8")
    assert texto.count("## Corrida: skill") == 2 and "- x (chat): 1 de 1." in texto and "- x (chat): 2 de 2." in texto


def test_con_repeticiones_da_cuantas_pasa_cada_guion(simulado):
    salida = guiones.evaluar_conversaciones([_guion(), {**_guion(fecha="2026-12-11 10:00"), "id": "y"}], repeticiones=2)
    assert (salida["total"]["corridas"], salida["total"]["pasan"]) == (4, 2)
    assert [(g["id"], g["pasan"], g["n"], g["fallas"]) for g in salida["por_guion"]] == [
        ("x", 2, 2, {}), ("y", 0, 2, {"final.fecha": 2})]
