"""Reinicio de la demo del mantenimiento y `MANTENIMIENTO_DEMO`. Datos inventados: los de `sembrar-demo` y un consorcio
que no es de la demo."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from fastapi.testclient import TestClient
from sqlalchemy import text

from consorcio.agente.semilla import PALMERAS, PLANES, ROBLES
from consorcio.almacen import postgres
from consorcio.cli import main
from consorcio.config import config
from consorcio.mantenimiento.revision_diaria import revisar_consorcio
from consorcio.mantenimiento.tareas import ZONA
from consorcio.web.app import crear_app

ADMIN = "demo-admin-palmeras"


@pytest.fixture(autouse=True)
def base(monkeypatch):
    """Las dos de la demo con tareas y mensajes, los planes tocados, un link, y otro consorcio con su tarea."""
    monkeypatch.setattr(config, "web_selector_usuarios", True)
    vaciar_y_sembrar()
    for consorcio in (PALMERAS, ROBLES):
        revisar_consorcio(consorcio, datetime.now(ZONA))
    with postgres.engine().begin() as con:
        con.execute(text("UPDATE planes_mantenimiento SET proximo_vencimiento = '2030-01-01', activo = false"))
        con.execute(text("INSERT INTO consorcios (id, nombre, creado_en) VALUES ('otro', 'Edificio Ajeno', now())"))
        con.execute(text("INSERT INTO proveedores (id, consorcio_id, nombre, rubro) VALUES (900, 'otro', 'Ajeno', 'x')"))
        con.execute(text("INSERT INTO planes_mantenimiento (id, consorcio_id, equipo, tipo, frecuencia_meses, proximo_vencimiento, "
                         "proveedor_id, duracion_minutos, requiere_acceso) VALUES (900, 'otro', 'Ascensor', 'Mensual', 1, "
                         "'2030-01-01', 900, 60, false)"))
        con.execute(text("INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento) VALUES ('otro', 900, 900, '2030-01-01')"))


def _contar(sql: str, **parametros) -> int:
    with postgres.engine().connect() as con:
        return con.execute(text(sql), parametros).scalar()


def _link(admin) -> tuple[str, int]:
    proveedor = _contar("SELECT proveedor_id FROM tareas WHERE consorcio_id = :c", c=PALMERAS)
    html = admin.post(f"/mantenimiento/proveedores/{proveedor}/link", data={"csrf": admin.csrf}).text
    return re.search(r'value="http://testserver/proveedor/([^"]+)"', html).group(1), proveedor


def _como_la_siembra(consorcio: str) -> None:
    hoy = datetime.now(ZONA).date()
    with postgres.engine().connect() as con:
        filas = {(e, t): (v, a, p) for e, t, v, a, p in con.execute(text(
            "SELECT p.equipo, p.tipo, p.proximo_vencimiento, p.activo, v.nombre FROM planes_mantenimiento p "
            "JOIN proveedores v ON v.id = p.proveedor_id WHERE p.consorcio_id = :c"), {"c": consorcio})}
    assert filas == {(e, t): (hoy + timedelta(days=dias), True, proveedor) for e, t, _, dias, proveedor, _, _ in PLANES}


def test_el_comando_borra_solo_la_demo_y_deja_los_vencimientos_como_en_la_siembra():
    token, _ = _link(cliente_como(ADMIN, PALMERAS))
    assert _contar("SELECT count(*) FROM tareas WHERE consorcio_id IN ('demo-palmeras', 'demo-robles')") == 2
    assert main(["reiniciar-demo-mantenimiento"]) == 0
    assert _contar("SELECT count(*) FROM tareas WHERE consorcio_id <> 'otro'") == 0
    assert _contar("SELECT count(*) FROM tareas_eventos") == 0
    for consorcio in (PALMERAS, ROBLES):
        _como_la_siembra(consorcio)
    assert _contar("SELECT count(*) FROM tareas WHERE consorcio_id = 'otro'") == 1
    assert _contar("SELECT proximo_vencimiento::text FROM planes_mantenimiento WHERE id = 900") == "2030-01-01"
    assert TestClient(crear_app()).get(f"/proveedor/{token}").status_code == 200  # el link sigue andando
    assert _contar("SELECT count(*) FROM horarios_visitas WHERE consorcio_id = :c", c=PALMERAS) == 6


def test_el_boton_pide_confirmar_y_reinicia_solo_el_consorcio_elegido():
    admin = cliente_como(ADMIN, PALMERAS)
    assert "Reiniciar demo" in admin.get("/mantenimiento/tareas").text
    r = admin.post("/mantenimiento/tareas/reiniciar-demo", data={"csrf": admin.csrf})
    assert r.status_code == 422 and "Marcá la casilla" in r.text and _contar("SELECT count(*) FROM tareas") == 3
    r = admin.post("/mantenimiento/tareas/reiniciar-demo", data={"confirmar": "si", "csrf": admin.csrf})
    assert r.status_code == 200 and "Borradas: 1 tarea, 3 eventos y 0 avisos." in r.text
    _como_la_siembra(PALMERAS)
    assert _contar("SELECT count(*) FROM tareas WHERE consorcio_id = :c", c=ROBLES) == 1


def test_con_el_selector_apagado_el_comando_se_niega_y_el_post_da_404(monkeypatch, capsys):
    monkeypatch.setattr(config, "web_selector_usuarios", False)
    assert main(["reiniciar-demo-mantenimiento"]) == 2 and "WEB_SELECTOR_USUARIOS" in capsys.readouterr().err
    admin = cliente_como(ADMIN, PALMERAS)
    assert "Reiniciar demo" not in admin.get("/mantenimiento/tareas").text
    for datos in ({"confirmar": "si"}, {}):
        assert admin.post("/mantenimiento/tareas/reiniciar-demo", data={**datos, "csrf": admin.csrf}).status_code == 404
    assert _contar("SELECT count(*) FROM tareas") == 3


def _revisar(admin):
    return admin.post("/mantenimiento/tareas/revisar", data={"fecha": datetime.now(ZONA).date().isoformat(), "csrf": admin.csrf})


def test_con_mantenimiento_demo_y_el_selector_apagado_las_herramientas_de_la_demo_andan(monkeypatch):
    monkeypatch.setattr(config, "web_selector_usuarios", False)
    monkeypatch.setattr(config, "mantenimiento_demo", True)
    admin = cliente_como(ADMIN, PALMERAS)
    pagina = admin.get("/mantenimiento/tareas").text
    assert "Correr revisión" in pagina and "Reiniciar demo" in pagina
    r = _revisar(admin)
    assert r.status_code == 200 and "Tareas creadas: 0" in r.text  # la tarea del ascensor ya estaba
    r = admin.post("/mantenimiento/tareas/reiniciar-demo", data={"confirmar": "si", "csrf": admin.csrf})
    assert r.status_code == 200 and "Borradas: 1 tarea" in r.text
    _como_la_siembra(PALMERAS)


def test_con_mantenimiento_demo_y_el_selector_apagados_no_hay_herramientas_de_la_demo(monkeypatch):
    monkeypatch.setattr(config, "web_selector_usuarios", False)
    monkeypatch.setattr(config, "mantenimiento_demo", False)
    admin = cliente_como(ADMIN, PALMERAS)
    pagina = admin.get("/mantenimiento/tareas").text
    assert "Correr revisión" not in pagina and "Reiniciar demo" not in pagina
    assert _revisar(admin).status_code == 404
    assert admin.post("/mantenimiento/tareas/reiniciar-demo", data={"confirmar": "si", "csrf": admin.csrf}).status_code == 404
    assert _contar("SELECT count(*) FROM tareas") == 3
