"""Pantallas de la agenda y del calendario de visitas. Datos inventados de `sembrar-demo`.

Los dos consorcios tienen el mismo horario: lo que cruza entre ellos se mira por lo que se guarda."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from sqlalchemy import text

from consorcio.agente.semilla import PALMERAS, ROBLES, sembrar_demo
from consorcio.almacen import postgres
from consorcio.mantenimiento import agenda
from consorcio.mantenimiento.tareas import ZONA

ADMIN, PROP, MULTI = "demo-admin-palmeras", "demo-prop-palmeras", "demo-multi"
AGENDA, CALENDARIO = "/mantenimiento/agenda", "/mantenimiento/calendario"
DEMO = [(dia, "09:00", "18:00") for dia in range(5)] + [(5, "09:00", "12:00")]
VACIO = {f"{campo}_{dia}": "" for campo in ("desde", "hasta") for dia in range(7)}


def _lunes(semanas: int = 0) -> date:
    """El de esta semana, más `semanas`."""
    hoy = datetime.now(ZONA).date()
    return hoy - timedelta(days=hoy.weekday()) + timedelta(weeks=semanas)


@pytest.fixture(autouse=True)
def base():
    vaciar_y_sembrar()


def _horario(consorcio: str = PALMERAS) -> list[tuple]:
    with postgres.engine().connect() as con:
        filas = con.execute(text("SELECT dia_semana, desde, hasta FROM horarios_visitas WHERE consorcio_id = :c "
                                 "ORDER BY dia_semana"), {"c": consorcio}).all()
    return [(dia, f"{desde:%H:%M}", f"{hasta:%H:%M}") for dia, desde, hasta in filas]


def _guardar(cliente, **cambios):
    return cliente.post(AGENDA, data={**VACIO, **cambios, "csrf": cliente.csrf}, follow_redirects=False)


def _confirmada(consorcio: str, equipo: str, fecha: str, estado: str = "confirmada", motivo: str | None = None) -> int:
    with postgres.engine().begin() as con:
        return con.execute(text(
            "INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado, motivo_escalado, "
            "fecha_confirmada) SELECT consorcio_id, id, proveedor_id, '2099-12-31', :e, :m, :f "
            "FROM planes_mantenimiento WHERE consorcio_id = :c AND equipo = :q RETURNING id"),
            {"c": consorcio, "q": equipo, "e": estado, "m": motivo, "f": fecha}).scalar()


def test_quien_no_administra_el_consorcio_elegido_no_entra_ni_puede_guardar():
    for cliente in (cliente_como(PROP, PALMERAS), cliente_como(MULTI, PALMERAS)):  # MULTI administra Robles
        assert cliente.get(AGENDA).status_code == 403
        assert cliente.get(CALENDARIO).status_code == 403
        assert _guardar(cliente).status_code == 403
    assert cliente_como(ADMIN, PALMERAS).post(AGENDA, data=VACIO).status_code == 403  # sin csrf
    assert _horario() == DEMO


def test_guardar_reemplaza_el_horario_completo_solo_de_su_consorcio():
    admin = cliente_como(ADMIN, PALMERAS)
    r = _guardar(admin, desde_0="08:30", hasta_0="13:00", desde_6="10:00", hasta_6="11:30")
    assert r.status_code == 303 and r.headers["location"] == AGENDA
    assert _horario() == [(0, "08:30", "13:00"), (6, "10:00", "11:30")] and _horario(ROBLES) == DEMO
    html = admin.get(AGENDA).text
    assert html.count(" selected>") == 4
    for hora in ("08:30", "13:00", "10:00", "11:30"):
        assert f'<option value="{hora}" selected>' in html
    assert _guardar(admin).status_code == 303 and _horario() == []  # una semana sin visitas
    assert "Todavía no hay un horario de visitas" in admin.get(CALENDARIO).text


@pytest.mark.parametrize("cambio, error", [
    ({"desde_2": "09:00"}, "Miércoles: completá desde y hasta"),
    ({"hasta_2": "09:00"}, "Miércoles: completá desde y hasta"),
    ({"desde_2": "09:00", "hasta_2": "09:00"}, "Miércoles: la hora desde tiene que ser anterior"),
    ({"desde_2": "10:00", "hasta_2": "09:00"}, "Miércoles: la hora desde tiene que ser anterior"),
    ({"desde_2": "09:15", "hasta_2": "10:00"}, "Miércoles: elegí las horas de la lista"),
    ({"desde_2": "ayer", "hasta_2": "10:00"}, "Miércoles: elegí las horas de la lista"),
])
def test_cada_validacion_rechaza_el_horario_y_conserva_lo_escrito(cambio, error):
    admin = cliente_como(ADMIN, PALMERAS)
    r = _guardar(admin, desde_0="07:30", hasta_0="20:30", **cambio)
    assert r.status_code == 422 and error in r.text and 'class="alerta"' in r.text
    assert '<option value="07:30" selected>' in r.text and '<option value="20:30" selected>' in r.text
    assert _horario() == DEMO


def test_las_proximas_visitas_son_las_confirmadas_del_consorcio_en_hora_de_buenos_aires():
    _confirmada(PALMERAS, "Ascensor", "2099-05-14 01:00+00")  # 13/5 a las 22:00; dura 60 minutos
    _confirmada(PALMERAS, "Matafuegos", "2099-06-14 12:00+00", "escalada", "sin_acceso")
    _confirmada(PALMERAS, "Tanques de agua", "2020-07-14 12:00+00")  # ya pasó
    _confirmada(ROBLES, "Ascensor", "2099-08-14 12:00+00")
    html = cliente_como(ADMIN, PALMERAS).get(AGENDA).text
    for esperado in ("Ascensores Inventados (demo)", "13/05/2099 22:00", "13/05/2099 23:00"):
        assert esperado in html
    for ajeno in ("/06/2099", "/07/2020", "/08/2099"):
        assert ajeno not in html


def test_sembrar_deja_el_horario_y_no_lo_duplica():
    assert _horario(PALMERAS) == _horario(ROBLES) == DEMO
    sembrar_demo()
    assert _horario(PALMERAS) == _horario(ROBLES) == DEMO
    admin = cliente_como(ADMIN, PALMERAS)
    _guardar(admin, desde_0="08:00", hasta_0="10:00")
    sembrar_demo()  # si ya tiene horario, no lo cambia
    assert _horario() == [(0, "08:00", "10:00")]


def test_el_calendario_muestra_la_visita_propia_y_no_la_ajena():
    lunes = _lunes(2)
    propia = _confirmada(PALMERAS, "Ascensor", f"{lunes + timedelta(days=1)} 13:00+00")  # martes a las 10:00
    ajena = _confirmada(ROBLES, "Matafuegos", f"{lunes + timedelta(days=2)} 13:00+00")
    html = cliente_como(ADMIN, PALMERAS).get(f"{CALENDARIO}?semana={lunes + timedelta(days=3)}").text
    # Cualquier día lleva a su lunes
    assert f"Semana del {lunes:%d/%m/%Y} al {lunes + timedelta(days=6):%d/%m/%Y}" in html
    assert html.count(f'class="casilla-visita"><a href="/mantenimiento/tareas/{propia}">Ascensor</a>') == 2
    assert "Ascensores Inventados (demo)" in html
    assert f"/mantenimiento/tareas/{ajena}" not in html and "Matafuegos" not in html
    assert f'href="{CALENDARIO}?semana={_lunes(1)}"' in html and f'href="{CALENDARIO}?semana={_lunes(3)}"' in html
    for rotulo in ("Disponible", "Visita confirmada", "Feriado", "Fuera de horario", "Pasado (incluye hoy)"):
        assert rotulo in html


def test_el_calendario_muestra_feriado_y_fuera_de_horario(monkeypatch):
    lunes = _lunes(2)
    monkeypatch.setattr(agenda, "FERIADOS", {lunes + timedelta(days=4): "Feriado Inventado"})
    html = cliente_como(ADMIN, PALMERAS).get(f"{CALENDARIO}?semana={lunes}").text
    assert html.count('<td class="casilla-feriado">Feriado Inventado</td>') == 18  # el viernes de 9 a 18
    # El sábado de 12 a 18 y el domingo entero
    assert html.count('<td class="casilla-fuera_de_horario">') == 12 + 18


@pytest.mark.parametrize("semana", ["", "ayer", "2026-02-30", "0001-01-01", "9999-12-31", -13, 13])
def test_una_semana_invalida_o_fuera_de_rango_vuelve_a_la_actual(semana):
    if isinstance(semana, int):
        semana = str(_lunes(semana))
    r = cliente_como(ADMIN, PALMERAS).get(CALENDARIO, params={"semana": semana})
    assert r.status_code == 200 and f"Semana del {_lunes():%d/%m/%Y}" in r.text


@pytest.mark.parametrize("semanas, hay_anterior, hay_siguiente", [(-12, False, True), (0, True, True), (12, True, False)])
def test_en_los_extremos_del_calendario_no_hay_flecha(semanas, hay_anterior, hay_siguiente):
    html = cliente_como(ADMIN, PALMERAS).get(f"{CALENDARIO}?semana={_lunes(semanas)}").text
    assert f"Semana del {_lunes(semanas):%d/%m/%Y}" in html
    assert ("Semana anterior" in html) == hay_anterior and ("Semana siguiente" in html) == hay_siguiente


@pytest.mark.parametrize("pantalla", [AGENDA, CALENDARIO])
@pytest.mark.parametrize("consorcio, destino", [(PALMERAS, "/chat"), (ROBLES, None)])
def test_al_cambiar_de_consorcio_se_queda_en_la_pantalla_solo_si_lo_administra(pantalla, consorcio, destino):
    multi = cliente_como(MULTI, ROBLES)  # administra Robles; en Palmeras es propietaria
    r = multi.post("/consorcios", data={"consorcio_id": consorcio, "destino": pantalla, "csrf": multi.csrf},
                   follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == (destino or pantalla)
