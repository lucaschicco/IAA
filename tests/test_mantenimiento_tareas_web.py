"""Pantallas de tareas de mantenimiento y el botón "Correr revisión" de la demo. Datos inventados de `sembrar-demo`.

Los dos consorcios tienen los mismos nombres: lo que cruza entre ellos se mira por id."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from sqlalchemy import text

from consorcio.agente.semilla import PALMERAS, ROBLES
from consorcio.almacen import postgres
from consorcio.config import config
from consorcio.identidad import resolver_identidad
from consorcio.mantenimiento import configuracion
from consorcio.mantenimiento.revision_diaria import ZONA, revisar_consorcio

ADMIN, PROP, MULTI = "demo-admin-palmeras", "demo-prop-palmeras", "demo-multi"


@pytest.fixture(autouse=True)
def base(monkeypatch):
    monkeypatch.setattr(config, "web_selector_usuarios", False)
    vaciar_y_sembrar()


@pytest.fixture
def selector(monkeypatch):
    monkeypatch.setattr(config, "web_selector_usuarios", True)


def _insertar_tarea(consorcio: str, equipo: str, estado: str, motivo: str | None = None) -> int:
    """Una tarea del mantenimiento `equipo`, con un vencimiento que la revisión no usa."""
    with postgres.engine().begin() as con:
        return con.execute(text(
            "INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado, motivo_escalado, "
            "fecha_confirmada) SELECT consorcio_id, id, proveedor_id, '2026-01-15', :e, :m, '2026-01-14 02:30+00' FROM planes_mantenimiento "
            "WHERE consorcio_id = :c AND equipo = :q RETURNING id"),
            {"c": consorcio, "q": equipo, "e": estado, "m": motivo}).scalar()


def _tareas(consorcio: str) -> int:
    with postgres.engine().connect() as con:
        return con.execute(text("SELECT count(*) FROM tareas WHERE consorcio_id = :c"), {"c": consorcio}).scalar()


def _fecha(dias: int = 0) -> str:
    return (datetime.now(ZONA).date() + timedelta(days=dias)).isoformat()


def _revisar(cliente, fecha: str):
    return cliente.post("/mantenimiento/tareas/revisar", data={"fecha": fecha, "csrf": cliente.csrf})


def _visible(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_quien_no_administra_el_consorcio_elegido_no_entra(selector):
    tarea = _insertar_tarea(PALMERAS, "Ascensor", "confirmada")
    for cliente in (cliente_como(PROP, PALMERAS), cliente_como(MULTI, PALMERAS)):  # MULTI administra Robles
        assert cliente.get("/mantenimiento/tareas").status_code == 403
        assert cliente.get(f"/mantenimiento/tareas/{tarea}").status_code == 403
        assert _revisar(cliente, _fecha()).status_code == 403
    assert _tareas(PALMERAS) == 1


def test_la_lista_muestra_abiertas_y_cerradas_del_consorcio_en_castellano():
    escalada = _insertar_tarea(PALMERAS, "Tanque de agua", "escalada", "sin_fecha_confirmada")
    esperando = _insertar_tarea(PALMERAS, "Ascensor", "esperando_proveedor")
    cerrada = _insertar_tarea(PALMERAS, "Matafuegos", "realizada")
    ajena = _insertar_tarea(ROBLES, "Ascensor", "confirmada")
    html = cliente_como(ADMIN, PALMERAS).get("/mantenimiento/tareas").text
    abiertas, cerradas = html.split("<h2>Cerradas</h2>")
    for tarea, lista, otra in ((escalada, abiertas, cerradas), (esperando, abiertas, cerradas),
                               (cerrada, cerradas, abiertas)):
        assert f'href="/mantenimiento/tareas/{tarea}"' in lista and f'href="/mantenimiento/tareas/{tarea}"' not in otra
    assert "Escalada" in abiertas and "Sin fecha confirmada a tiempo" in abiertas
    assert "Esperando al proveedor" in abiertas and "Realizada" in cerradas
    assert "13/01/2026 23:30" in abiertas  # 14/1 02:30 UTC, en hora de Buenos Aires
    assert "sin_fecha_confirmada" not in html and "esperando_proveedor" not in html
    assert f'href="/mantenimiento/tareas/{ajena}"' not in html


def test_el_detalle_muestra_el_historial_y_solo_el_propio():
    revisar_consorcio(PALMERAS, datetime.now(ZONA))  # crea la del ascensor, que vence en 5 días
    admin = cliente_como(ADMIN, PALMERAS)
    with postgres.engine().begin() as con:
        tarea = con.execute(text("SELECT id FROM tareas WHERE consorcio_id = :c"), {"c": PALMERAS}).scalar()
        con.execute(text(
            "INSERT INTO tareas_eventos (consorcio_id, tarea_id, tipo, actor, usuario_id, texto, propuesto, final) "
            "SELECT :c, :t, 'pedido', 'administracion', id, 'Texto del pedido', '\"Lo propuesto\"', "
            "'{\"pedido\": \"Lo final\"}' FROM usuarios WHERE sujeto_externo = :s"),
            {"c": PALMERAS, "t": tarea, "s": ADMIN})
    pagina = admin.get(f"/mantenimiento/tareas/{tarea}").text
    visible = _visible(pagina)
    for esperado in ("Ascensor", "Cambio de estado", "Pendiente", "Sistema", "Se acerca el vencimiento",
                     "Pedido al proveedor", "Administración (Ana Administradora (demo))", "Texto del pedido",
                     "Propuesto: Lo propuesto", "Final: pedido: Lo final"):
        assert esperado in visible
    historial = visible.split("Historial", 1)[1]
    assert historial.index("Se acerca el vencimiento") < historial.index("Texto del pedido")
    assert "<details" not in pagina.split("<h2>Historial</h2>", 1)[1]  # completo y a la vista, también con los mensajes
    # Arriba, en el encabezado: el link al chat y "Cancelar la tarea", que pide confirmación sin JavaScript
    encabezado = pagina.split('<header class="encabezado">', 1)[1].split("</header>", 1)[0]
    assert f'<a href="/mantenimiento/tareas?tarea={tarea}">Chat con el proveedor</a>' in encabezado
    confirmar = encabezado.split('<details class="cancelar-tarea">', 1)[1]
    assert re.search(r"<summary[^>]*>.*Cancelar la tarea</summary>", confirmar, re.S)
    assert "Pasa a cancelada y el próximo vencimiento avanza." in confirmar and "Sí, cancelar" in confirmar
    assert f'action="/mantenimiento/tareas/{tarea}/cancelar"' in confirmar and 'name="csrf"' in confirmar
    assert pagina.count("/cancelar") == 1
    # cerrada: sin chat ni cancelar
    with postgres.engine().begin() as con:
        con.execute(text("UPDATE tareas SET estado = 'cancelada' WHERE id = :t"), {"t": tarea})
    cerrada = admin.get(f"/mantenimiento/tareas/{tarea}").text
    assert "Chat con el proveedor" not in cerrada and "/cancelar" not in cerrada

    ajena = _insertar_tarea(ROBLES, "Ascensor", "confirmada")
    for ruta in (ajena, 999999, "abc"):
        assert admin.get(f"/mantenimiento/tareas/{ruta}").status_code == 404


def test_el_historial_muestra_una_vez_el_texto_si_propuesto_y_final_son_iguales():
    revisar_consorcio(PALMERAS, datetime.now(ZONA))  # el pedido sale con propuesto y final iguales al texto
    with postgres.engine().begin() as con:
        tarea = con.execute(text("SELECT id FROM tareas WHERE consorcio_id = :c"), {"c": PALMERAS}).scalar()
        pedido = con.execute(text("SELECT texto FROM tareas_eventos WHERE tarea_id = :t AND tipo = 'pedido'"),
                             {"t": tarea}).scalar()
        con.execute(text("UPDATE tareas_eventos SET propuesto = final WHERE tarea_id = :t AND tipo = 'pedido'"), {"t": tarea})
    historial = _visible(cliente_como(ADMIN, PALMERAS).get(f"/mantenimiento/tareas/{tarea}").text).split("Historial", 1)[1]
    assert historial.count(pedido) == 1
    assert "Propuesto:" not in historial and "Final:" not in historial


def test_con_el_selector_apagado_no_hay_boton_y_el_post_da_404():
    admin = cliente_como(ADMIN, PALMERAS)
    assert "Correr revisión" not in admin.get("/mantenimiento/tareas").text
    assert _revisar(admin, _fecha()).status_code == 404
    assert _tareas(PALMERAS) == 0


def test_con_el_selector_prendido_corre_la_revision_solo_del_consorcio_elegido(selector):
    admin = cliente_como(ADMIN, PALMERAS)
    pagina = admin.get("/mantenimiento/tareas").text
    assert "Correr revisión" in pagina and f'name="fecha" value="{_fecha()}"' in pagina

    r = _revisar(admin, _fecha())  # el ascensor vence en 5 días: dentro del plazo de coordinación
    assert r.status_code == 200 and "Tareas creadas: 1" in r.text and "Escaladas: ninguna" in r.text
    assert "Pedidos publicados: 1" in r.text
    assert "Mantenimientos programados salteados: ninguno" in r.text
    assert (_tareas(PALMERAS), _tareas(ROBLES)) == (1, 0)
    r = _revisar(admin, _fecha(2))  # faltan 3 días y no hay fecha confirmada
    assert "Tareas creadas: 0" in r.text and "Escaladas: Sin fecha confirmada a tiempo (1)" in r.text

    for invalida in ("", "ayer", "2026-02-30"):
        r = _revisar(admin, invalida)
        assert r.status_code == 422 and "Elegí una fecha válida." in r.text and 'class="alerta"' in r.text
    assert (_tareas(PALMERAS), _tareas(ROBLES)) == (1, 0)


def test_las_pantallas_dicen_mantenimientos_programados_y_no_planes(selector):
    admin = cliente_como(ADMIN, PALMERAS)
    tarea = _insertar_tarea(PALMERAS, "Ascensor", "realizada")
    with postgres.engine().connect() as con:
        plan, proveedor = con.execute(text("SELECT id, proveedor_id FROM planes_mantenimiento WHERE consorcio_id = :c "
                                           "ORDER BY id LIMIT 1"), {"c": PALMERAS}).one()
    paginas = [admin.get(ruta).text for ruta in (
        "/mantenimiento/tareas", f"/mantenimiento/tareas/{tarea}", "/mantenimiento/planes", "/mantenimiento/planes/nuevo",
        f"/mantenimiento/planes/{plan}", "/mantenimiento/proveedores", f"/mantenimiento/proveedores/{proveedor}")]
    # También el aviso de un proveedor en uso, que sale de configuracion.py, y el resumen de la revisión
    paginas.append(admin.post(f"/mantenimiento/proveedores/{proveedor}/activo",
                              data={"activo": "no", "csrf": admin.csrf}).text)
    paginas.append(_revisar(admin, _fecha()).text)
    for html in paginas:
        visible = _visible(html)
        assert "Mantenimientos programados" in visible
        assert not re.search(r"\bplan(es)?\b", visible, re.IGNORECASE), visible


def test_cambiar_el_proveedor_del_programado_no_cambia_el_de_una_tarea_existente():
    revisar_consorcio(PALMERAS, datetime.now(ZONA))  # la del ascensor
    with postgres.engine().connect() as con:
        tarea, plan, original = con.execute(text("SELECT id, plan_id, proveedor_id FROM tareas")).one()
        otro = con.execute(text("SELECT id FROM proveedores WHERE consorcio_id = :c AND rubro = 'Matafuegos y seguridad contra incendios'"),
                           {"c": PALMERAS}).scalar()
    identidad = resolver_identidad(ADMIN, PALMERAS)
    configuracion.guardar_plan(identidad, {**configuracion.plan(identidad, plan), "proveedor_id": str(otro)}, plan)
    with postgres.engine().connect() as con:
        assert con.execute(text("SELECT proveedor_id FROM planes_mantenimiento WHERE id = :p"), {"p": plan}).scalar() == otro
        assert con.execute(text("SELECT proveedor_id FROM tareas")).scalar() == original
    admin = cliente_como(ADMIN, PALMERAS)
    for ruta in ("/mantenimiento/tareas", f"/mantenimiento/tareas/{tarea}"):
        html = admin.get(ruta).text
        assert "Ascensores Inventados (demo)" in html and "Matafuegos Inventados (demo)" not in html
