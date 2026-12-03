"""Lo de mantenimiento en la Bandeja, el contador del menú y el Panel. Datos inventados de `sembrar-demo`."""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from sqlalchemy import text

from consorcio.agente.bandeja import pedido_directo
from consorcio.agente.semilla import PALMERAS, ROBLES
from consorcio.almacen import postgres
from consorcio.identidad import resolver_identidad
from consorcio.mantenimiento.tareas import ZONA

ADMIN, DOS, MULTI, PROP = "demo-admin-palmeras", "demo-admin-dos", "demo-multi", "demo-prop-palmeras"


@pytest.fixture(autouse=True)
def base():
    vaciar_y_sembrar()


def _hace(horas: float) -> datetime:
    return datetime.now(UTC) - timedelta(hours=horas)


def _tarea(consorcio: str, equipo: str, estado: str, hace_horas: float = 1, motivo: str | None = None,
           visita: datetime | None = None, vence: str = "2027-06-15") -> int:
    """Una tarea con el evento que la pasó a `estado`. La que está `pendiente`, recién creada."""
    with postgres.engine().begin() as con:
        tarea = con.execute(text(
            "INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado, motivo_escalado, fecha_confirmada) "
            "SELECT consorcio_id, id, proveedor_id, :v, :e, :m, :f FROM planes_mantenimiento "
            "WHERE consorcio_id = :c AND equipo = :q RETURNING id"),
            {"c": consorcio, "q": equipo, "v": vence, "e": estado, "m": motivo, "f": visita}).scalar()
    _evento(tarea, "cambio_estado", hace_horas, estado, motivo, None if estado == "pendiente" else "pendiente")
    return tarea


def _evento(tarea: int, tipo: str, hace_horas: float, destino: str | None = None, motivo: str | None = None,
            origen: str | None = None) -> None:
    with postgres.engine().begin() as con:
        con.execute(text(
            "INSERT INTO tareas_eventos (consorcio_id, tarea_id, tipo, estado_origen, estado_destino, actor, motivo, creado_en) "
            "SELECT consorcio_id, id, :t, :o, :d, 'sistema', :m, :f FROM tareas WHERE id = :i"),
            {"i": tarea, "t": tipo, "o": origen, "d": destino, "m": motivo, "f": _hace(hace_horas)})


def _pregunta(consorcio: str, equipo: str, hace_horas: float = 1, vence: str = "2027-06-15") -> int:
    """Una tarea esperando al proveedor, con una pregunta que el agente le derivó a la administración."""
    tarea = _tarea(consorcio, equipo, "esperando_proveedor", hace_horas, vence=vence)
    _evento(tarea, "pregunta_derivada", hace_horas)
    return tarea


def _contenido(html: str) -> str:
    return html.split("<main", 1)[1]


def _selector(html: str) -> str:
    return re.search(r'<details class="contexto-menu">.*?</details>', html, re.S).group(0)


def _bloque(html: str, titulo: str) -> str:
    """El bloque del panel con ese título."""
    return re.search(rf"<h2>{titulo}</h2>.*?</section>", html, re.S).group(0)


def test_lo_que_espera_a_la_administracion_suma_al_menu_y_al_selector():
    _tarea(PALMERAS, "Ascensor", "escalada", motivo="sin_fecha_confirmada")
    _pregunta(PALMERAS, "Matafuegos")
    _tarea(PALMERAS, "Espacios comunes", "fecha_propuesta")
    _tarea(PALMERAS, "Tanque de agua", "confirmada", visita=_hace(-24))
    _pregunta(ROBLES, "Ascensor")
    html = cliente_como(DOS, PALMERAS).get("/documentos").text
    assert '<span class="aviso-numero">3</span>' in html
    assert "3 pendientes<" in _selector(html) and "1 pendiente<" in _selector(html)
    # Una que espera al proveedor suma solo con un recordatorio posterior a esa espera
    esperando = _tarea(ROBLES, "Matafuegos", "esperando_proveedor", hace_horas=50)
    _evento(esperando, "recordatorio", 60)
    admin = cliente_como(DOS, ROBLES)
    assert '<span class="aviso-numero">1</span>' in admin.get("/documentos").text
    _evento(esperando, "recordatorio", 1)
    assert '<span class="aviso-numero">2</span>' in admin.get("/documentos").text
    assert "El proveedor no responde" in _contenido(admin.get("/bandeja").text)


def test_la_bandeja_muestra_la_seccion_mantenimiento_solo_si_hay_algo():
    admin = cliente_como(ADMIN, PALMERAS)
    html = admin.get("/bandeja").text
    assert "<h2>Mantenimiento</h2>" not in html and "No hay nada pendiente." in html
    confirmada = _tarea(PALMERAS, "Tanque de agua", "confirmada", visita=_hace(-24))
    tardia = _pregunta(PALMERAS, "Matafuegos", vence="2027-08-01")
    cercana = _tarea(PALMERAS, "Espacios comunes", "fecha_propuesta", vence="2027-07-01")
    escalada = _tarea(PALMERAS, "Ascensor", "escalada", motivo="sin_fecha_confirmada", vence="2027-09-01")
    html = _contenido(admin.get("/bandeja").text)
    assert "<h2>Mantenimiento</h2>" in html and "No hay nada pendiente." not in html
    # Las escaladas primero y después por vencimiento
    # cada una lleva a la lista con su panel abierto: el chat con el proveedor
    assert re.findall(r'href="/mantenimiento/tareas\?tarea=(\d+)"', html) == [str(t) for t in (escalada, cercana, tardia)]
    for esperado in ("Escalada: Sin fecha confirmada a tiempo", "Aprobar la fecha propuesta", "Responder una pregunta del proveedor",
                     "Ascensores Inventados (demo)", "01/09/2027", f"{_hace(1).astimezone(ZONA):%d/%m/%Y}"):
        assert esperado in html
    assert f"tarea={confirmada}" not in html
    resueltas = admin.get("/bandeja?ver=resueltas").text
    assert "<h2>Mantenimiento</h2>" not in resueltas
    # La pestaña cuenta lo mismo que el menú, en las dos vistas y sumada a los reclamos y derivaciones
    assert "Pendientes · 3<" in html and "Pendientes · 3<" in resueltas
    pedido_directo(resolver_identidad(PROP, PALMERAS), "Consulta inventada", "Un mensaje inventado para la prueba")
    html = admin.get("/bandeja").text
    assert "Pendientes · 4<" in html and '<span class="aviso-numero">4</span>' in html


def test_el_panel_muestra_las_tareas_las_visitas_y_las_novedades():
    pendiente = _pregunta(PALMERAS, "Matafuegos", hace_horas=2)
    escalada = _tarea(PALMERAS, "Ascensor", "escalada", hace_horas=5, motivo="sin_fecha_confirmada")
    _evento(escalada, "recordatorio", 24 * 8)  # de hace más de 7 días: no es novedad
    en_robles = _tarea(ROBLES, "Ascensor", "fecha_propuesta", hace_horas=3)
    visita = _hace(-48)
    confirmada = _tarea(PALMERAS, "Espacios comunes", "confirmada", hace_horas=1, visita=visita)
    _tarea(PALMERAS, "Tanque de agua", "confirmada", hace_horas=24 * 10, visita=_hace(-24 * 8))  # dentro de 8 días
    admin = cliente_como(DOS)
    html = admin.get("/panel").text
    assert "<strong>3</strong><small>reclamos, derivaciones y mantenimiento; el más viejo espera hace 5 h</small>" in html

    def destinos(bloque):
        return re.findall(r'name="consorcio_id" value="([^"]+)">\s*<input type="hidden" name="destino" '
                          r'value="/mantenimiento/tareas\?tarea=(\d+)"', bloque)

    atender = _bloque(html, "Para atender")
    assert destinos(atender) == [(PALMERAS, str(escalada)), (ROBLES, str(en_robles)), (PALMERAS, str(pendiente))]
    assert "Ascensor: Escalada: Sin fecha confirmada a tiempo" in atender and "Matafuegos: Responder una pregunta del proveedor" in atender
    visitas = _bloque(html, "Próximas visitas")
    assert destinos(visitas) == [(PALMERAS, str(confirmada))]
    assert f"Espacios comunes · {visita.astimezone(ZONA):%d/%m %H:%M}" in visitas and "Las Palmeras" in visitas
    novedades = _bloque(html, "Novedades de mantenimiento")
    assert destinos(novedades) == [(PALMERAS, str(confirmada)), (PALMERAS, str(pendiente)), (ROBLES, str(en_robles)),
                                   (PALMERAS, str(escalada))]
    for esperado in ("Espacios comunes: Visita confirmada", "Matafuegos: Pregunta derivada a la administración", "Ascensor: Fecha propuesta",
                     "Ascensor: Escalada: Sin fecha confirmada a tiempo"):
        assert esperado in novedades
    tarjetas = html.split('class="panel-consorcios"', 1)[1]
    assert "<dt>Tareas abiertas</dt><dd>4</dd>" in tarjetas and "<dt>Tareas escaladas</dt><dd>1</dd>" in tarjetas
    vence = datetime.now(ZONA).date() + timedelta(days=5)  # el ascensor de la demo
    assert f"<dt>Próximo vencimiento</dt><dd>{vence:%d/%m/%y}</dd>" in tarjetas

    # El link entra al consorcio de la tarea y cae en ella
    r = admin.post("/consorcios", data={"consorcio_id": ROBLES, "destino": f"/mantenimiento/tareas?tarea={en_robles}",
                                        "csrf": admin.csrf}, follow_redirects=False)
    assert r.headers["location"] == f"/mantenimiento/tareas?tarea={en_robles}"
    r = cliente_como(DOS, ROBLES).get(r.headers["location"], follow_redirects=False)
    # la lista, con el panel de esa tarea abierto al cargar
    assert r.status_code == 200
    assert f'hx-get="/mantenimiento/tareas/{en_robles}/panel" hx-target="#panel-tarea-cuerpo" hx-trigger="load"' in r.text
    assert cliente_como(DOS, ROBLES).get("/mantenimiento/tareas?tarea=abc").status_code == 404


def test_quien_administra_un_consorcio_no_ve_lo_de_otro():
    ajenas = [_tarea(ROBLES, "Ascensor", "pendiente"), _tarea(ROBLES, "Matafuegos", "confirmada", visita=_hace(-24)),
              _tarea(ROBLES, "Tanque de agua", "escalada", motivo="sin_acceso")]
    admin = cliente_como(ADMIN, PALMERAS)  # no administra Robles
    paginas = [_contenido(admin.get(ruta).text) for ruta in ("/bandeja", "/panel")]
    for html in paginas:
        for tarea in ajenas:
            assert f"tarea={tarea}" not in html and f"/mantenimiento/tareas/{tarea}" not in html
        assert "Los Robles" not in html
    assert "<h2>Mantenimiento</h2>" not in paginas[0]
    assert "No hay visitas confirmadas." in paginas[1] and "No hay novedades." in paginas[1]
    assert "aviso-numero" not in admin.get("/documentos").text


def test_un_vecino_no_ve_nada_de_esto():
    _tarea(PALMERAS, "Ascensor", "escalada", motivo="sin_acceso")
    _tarea(PALMERAS, "Matafuegos", "confirmada", visita=_hace(-24))
    vecino = cliente_como(PROP, PALMERAS)
    assert vecino.get("/bandeja").status_code == 403 and vecino.get("/panel").status_code == 403
    html = vecino.get("/chat").text
    assert "aviso-numero" not in html and "pendiente<" not in html and "/mantenimiento" not in html
    # Vecina en Palmeras y administración en Robles: de Palmeras no ve nada
    multi = cliente_como(MULTI, PALMERAS)
    assert "aviso-numero" not in multi.get("/chat").text
    assert not re.search(r"\d+ pendientes?<", _selector(multi.get("/chat").text))
    panel = _contenido(multi.get("/panel").text)
    assert "tarea=" not in panel and "No hay novedades." in panel
