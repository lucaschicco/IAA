"""Portal del proveedor, conversación de cada tarea y acciones de la administración. Datos de `sembrar-demo` y el modelo
simulado: el pedido sale con la plantilla y, en los recorridos completos, interpreta el baseline. Donde se prueba qué
hace cada paso, el agente se reemplaza por uno que devuelve lo que se le pide."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from consorcio.agente.semilla import PALMERAS, ROBLES
from consorcio.almacen import postgres
from consorcio.identidad import resolver_identidad
from consorcio.mantenimiento import agenda, coordinador, integracion, portal
from consorcio.mantenimiento.coordinador import Resultado
from consorcio.mantenimiento.revision_diaria import revisar_consorcio
from consorcio.mantenimiento.tareas import ZONA
from consorcio.web.app import crear_app

ADMIN, MULTI = "demo-admin-palmeras", "demo-multi"  # MULTI administra Robles


@pytest.fixture(autouse=True)
def base():
    vaciar_y_sembrar()


def _uno(sql: str, **parametros):
    with postgres.engine().connect() as con:
        return con.execute(text(sql), parametros).scalar()


def _tarea(consorcio: str = PALMERAS) -> int:
    """La del ascensor, que vence en 5 días: la revisión la crea y publica el pedido. Con 30 días de tolerancia siempre
    hay horarios libres."""
    with postgres.engine().begin() as con:
        con.execute(text("UPDATE planes_mantenimiento SET dias_tolerancia = 30 WHERE consorcio_id = :c"), {"c": consorcio})
    revisar_consorcio(consorcio, datetime.now(ZONA))
    return _uno("SELECT id FROM tareas WHERE consorcio_id = :c", c=consorcio)


def _estado(tarea: int) -> str:
    return _uno("SELECT estado FROM tareas WHERE id = :t", t=tarea)


def _eventos(tarea: int) -> list[str]:
    with postgres.engine().connect() as con:
        return list(con.execute(text("SELECT tipo FROM tareas_eventos WHERE tarea_id = :t ORDER BY id"), {"t": tarea}).scalars())


def _link(admin, tarea: int) -> str:
    proveedor = _uno("SELECT proveedor_id FROM tareas WHERE id = :t", t=tarea)
    html = admin.post(f"/mantenimiento/proveedores/{proveedor}/link", data={"csrf": admin.csrf}).text
    return re.search(r'value="http://testserver/proveedor/([^"]+)"', html).group(1)


def _escribir(token: str, tarea: int, mensaje: str, csrf: str | None = None):
    cliente = TestClient(crear_app())
    if csrf is None:
        csrf = re.search(r'name="csrf" value="([^"]+)"', cliente.get(f"/proveedor/{token}/tareas/{tarea}").text).group(1)
    return cliente.post(f"/proveedor/{token}/tareas/{tarea}", data={"mensaje": mensaje, "csrf": csrf}, follow_redirects=False)


def _libre(tarea: int) -> datetime:
    with Session(postgres.engine()) as s:
        return agenda.horarios_libres(s, PALMERAS, tarea, datetime.now(ZONA))[0]


def _agente(monkeypatch, paso: str, inicio: datetime | None = None, motivo: str | None = None) -> list:
    """El agente hace siempre lo mismo, con el almacén de la base, como lo harían sus herramientas. Devuelve la lista de
    mensajes que recibió."""
    recibidos = []

    def atender(mensaje, contexto, almacen):
        recibidos.append(mensaje)
        if paso == "confirmar":
            almacen.guardar_fecha(inicio, False)
        elif paso == "reprogramar":
            almacen.cancelar()
        elif paso == "escalar":
            almacen.escalar(motivo)
        return Resultado(respuesta=f"respuesta de {paso}", guardado=(inicio, False) if paso == "confirmar" else None,
                         cancelada=paso == "reprogramar", motivo=motivo, fuera_de_tema=False, usadas=[], error=False, costo={},
                         resumen="Una consulta" if paso == "derivar_a_administracion" else None)

    monkeypatch.setattr(coordinador, "atender", atender)
    return recibidos


def test_al_crear_la_tarea_el_pedido_es_el_primer_mensaje_y_queda_esperando_al_proveedor():
    tarea = _tarea()
    assert _estado(tarea) == "esperando_proveedor"
    assert _eventos(tarea) == ["cambio_estado", "pedido", "cambio_estado"]
    pedido = _uno("SELECT texto FROM tareas_eventos WHERE tipo = 'pedido'")
    assert pedido.startswith("Hola, te escribimos de Edificio Las Palmeras (demo) por revisión mensual (Ascensor).")
    token = _link(cliente_como(ADMIN, PALMERAS), tarea)
    assert pedido in TestClient(crear_app()).get(f"/proveedor/{token}/tareas/{tarea}").text


@pytest.mark.parametrize("paso, motivo, estado, tipo", [
    ("repreguntar", None, "esperando_proveedor", "respuesta_proveedor"),
    ("responder", None, "esperando_proveedor", "respuesta_proveedor"),
    ("derivar_a_administracion", None, "esperando_proveedor", "pregunta_derivada"),
    ("escalar", "proveedor_rechaza", "escalada", "respuesta_proveedor"),
    ("escalar", "modelo_no_disponible", "escalada", "respuesta_proveedor"),
])
def test_cada_paso_del_agente_cambia_o_no_la_tarea(monkeypatch, paso, motivo, estado, tipo):
    tarea = _tarea()
    token = _link(cliente_como(ADMIN, PALMERAS), tarea)
    _agente(monkeypatch, paso, motivo=motivo)
    assert _escribir(token, tarea, "un mensaje").status_code == 303
    assert (_estado(tarea), _uno("SELECT motivo_escalado FROM tareas WHERE id = :t", t=tarea)) == (estado, motivo)
    assert _eventos(tarea)[-2:] == [tipo, "mensaje_agente"] or _eventos(tarea)[-3:] == [tipo, "cambio_estado", "mensaje_agente"]
    assert f"respuesta de {paso}" in TestClient(crear_app()).get(f"/proveedor/{token}/tareas/{tarea}").text


def test_confirmar_reprogramar_y_cambiar_la_fecha_confirmada(monkeypatch):
    tarea = _tarea()
    token = _link(cliente_como(ADMIN, PALMERAS), tarea)
    primera, segunda = datetime(2030, 1, 7, 10, tzinfo=ZONA), datetime(2030, 1, 8, 11, tzinfo=ZONA)
    _agente(monkeypatch, "confirmar", primera)
    _escribir(token, tarea, "el lunes a las 10")
    assert (_estado(tarea), _uno("SELECT fecha_confirmada FROM tareas WHERE id = :t", t=tarea)) == ("confirmada", primera)
    _agente(monkeypatch, "confirmar", segunda)  # con la visita confirmada, una fecha nueva válida la cambia
    _escribir(token, tarea, "mejor el martes a las 11")
    assert (_estado(tarea), _uno("SELECT fecha_confirmada FROM tareas WHERE id = :t", t=tarea)) == ("confirmada", segunda)
    assert _uno("SELECT count(*) FROM tareas_eventos WHERE tarea_id = :t AND estado_origen = 'confirmada' "
                "AND estado_destino = 'confirmada'", t=tarea) == 1
    _agente(monkeypatch, "reprogramar")
    _escribir(token, tarea, "no voy a poder")
    assert (_estado(tarea), _uno("SELECT fecha_confirmada FROM tareas WHERE id = :t", t=tarea)) == ("esperando_proveedor", None)


def test_la_segunda_cancelacion_escala(monkeypatch):
    """Con el agente de la demo: interpreta el baseline y decide el coordinador, con el contexto que sale de la base."""
    tarea = _tarea()
    token = _link(cliente_como(ADMIN, PALMERAS), tarea)
    for vuelta in (1, 2):
        libre = _libre(tarea)
        _escribir(token, tarea, f"puedo el {libre:%d/%m} a las {libre:%H:%M}" + " de nuevo" * (vuelta - 1))
        assert _estado(tarea) == "confirmada"
        _escribir(token, tarea, "tengo que cancelar la visita, se me complico" + " otra vez" * (vuelta - 1))
        assert _estado(tarea) == ("esperando_proveedor" if vuelta == 1 else "escalada")
    assert _uno("SELECT motivo_escalado FROM tareas WHERE id = :t", t=tarea) == "segunda_cancelacion"


def test_con_el_interruptor_la_fecha_queda_propuesta_y_la_administracion_la_aprueba_o_no(monkeypatch):
    admin = cliente_como(ADMIN, PALMERAS)
    admin.post("/mantenimiento/tareas/aprobacion", data={"activo": "si", "csrf": admin.csrf})
    assert "Quiero aprobar las fechas y los avisos antes de que salgan:</strong> prendido" in admin.get("/mantenimiento/tareas").text
    tarea = _tarea()
    token = _link(admin, tarea)
    for aprobar in (False, True):
        libre = _libre(tarea)
        _escribir(token, tarea, f"puedo el {libre:%d/%m} a las {libre:%H:%M}" + " entonces" * aprobar)  # no repetido
        assert (_estado(tarea), _uno("SELECT fecha_propuesta FROM tareas WHERE id = :t", t=tarea)) == ("fecha_propuesta", libre)
        assert "Aprobar la fecha propuesta" in [t["espera"] for t in integracion.para_atender(resolver_identidad(ADMIN, PALMERAS))]
        accion = "aprobar-fecha" if aprobar else "no-aceptar-fecha"
        assert admin.post(f"/mantenimiento/tareas/{tarea}/{accion}", data={"csrf": admin.csrf}).status_code == 200
        ultimo = _uno("SELECT texto FROM tareas_eventos WHERE tarea_id = :t ORDER BY id DESC LIMIT 1", t=tarea)
        if aprobar:
            assert (_estado(tarea), _uno("SELECT fecha_confirmada FROM tareas WHERE id = :t", t=tarea)) == ("confirmada", libre)
            assert ultimo.startswith("La administración confirmó tu visita para el ")
        else:
            assert _estado(tarea) == "esperando_proveedor" and "Estos horarios están libres: " in ultimo


def test_una_pregunta_derivada_espera_hasta_que_la_administracion_responde(monkeypatch):
    admin = cliente_como(ADMIN, PALMERAS)
    tarea = _tarea()
    token = _link(admin, tarea)
    identidad = resolver_identidad(ADMIN, PALMERAS)
    assert integracion.para_atender(identidad) == []
    _agente(monkeypatch, "derivar_a_administracion")
    _escribir(token, tarea, "cuanto me pagan?")
    assert [t["espera"] for t in integracion.para_atender(identidad)] == [integracion.PREGUNTA]
    assert "contestala acá" in admin.get(f"/mantenimiento/tareas/{tarea}/panel").text
    r = admin.post(f"/mantenimiento/tareas/{tarea}/responder", data={"mensaje": "Te pagamos lo de siempre", "csrf": admin.csrf})
    assert r.status_code == 200 and integracion.para_atender(identidad) == []
    assert "Te pagamos lo de siempre" in TestClient(crear_app()).get(f"/proveedor/{token}/tareas/{tarea}").text


def test_el_link_solo_abre_los_pedidos_de_su_proveedor():
    admin = cliente_como(ADMIN, PALMERAS)
    tarea, de_robles = _tarea(), _tarea(ROBLES)
    viejo = _link(admin, tarea)
    nuevo = _link(admin, tarea)  # anula el anterior
    otro = re.search(r'value="http://testserver/proveedor/([^"]+)"', admin.post(
        f"/mantenimiento/proveedores/{_uno('SELECT min(id) FROM proveedores WHERE consorcio_id = :c AND rubro = :r', c=PALMERAS, r='Matafuegos y seguridad contra incendios')}/link",
        data={"csrf": admin.csrf}).text).group(1)
    de_robles_token = _link(cliente_como(MULTI, ROBLES), de_robles)
    cliente = TestClient(crear_app())
    assert cliente.get(f"/proveedor/{nuevo}").status_code == 200 and f"/tareas/{tarea}" in cliente.get(f"/proveedor/{nuevo}").text
    for token, pedido in ((viejo, tarea), ("inventado", tarea), ("a" * 5000, tarea), (otro, tarea), (de_robles_token, tarea),
                          (nuevo, de_robles), (nuevo, 999999), (nuevo, "abc")):
        assert cliente.get(f"/proveedor/{token}/tareas/{pedido}").status_code == 404
    r = cliente.get(f"/proveedor/{viejo}")
    assert r.status_code == 404 and "Este link no es válido o ya no está activo" in r.text
    assert "Preguntá lo que quieras" not in r.text  # no es la página de error de los vecinos
    assert _uno("SELECT count(*) FROM links_proveedor WHERE anulado_en IS NULL") == 3
    assert "Activo" in admin.get("/mantenimiento/proveedores").text


def test_el_csrf_del_portal_va_atado_al_link(monkeypatch):
    admin = cliente_como(ADMIN, PALMERAS)
    tarea = _tarea()
    token = _link(admin, tarea)
    recibidos = _agente(monkeypatch, "repreguntar")
    for csrf in ("", "inventado", admin.csrf):  # el de la sesión de la administración tampoco sirve
        assert _escribir(token, tarea, "hola", csrf).status_code == 403
    assert recibidos == [] and _escribir(token, tarea, "hola").status_code == 303 and recibidos == ["hola"]


def test_pasado_el_maximo_diario_no_se_guarda_ni_se_llama_al_modelo(monkeypatch):
    tarea = _tarea()
    token = _link(cliente_como(ADMIN, PALMERAS), tarea)
    recibidos = _agente(monkeypatch, "repreguntar")
    inicio_del_dia = datetime.now(ZONA).replace(hour=0, minute=0, second=0, microsecond=0)
    if datetime.now(ZONA) - inicio_del_dia < timedelta(minutes=2):
        pytest.skip("en el primer minuto del día los mensajes de las 00:00 cuentan también para el límite por minuto")
    with postgres.engine().begin() as con:  # 40 mensajes de hoy, a las 00:00
        con.execute(text("INSERT INTO tareas_eventos (consorcio_id, tarea_id, tipo, actor, texto, creado_en) "
                         "SELECT :c, :t, 'respuesta_proveedor', 'proveedor', 'viejo', :f FROM generate_series(1, :n)"),
                    {"c": PALMERAS, "t": tarea, "f": inicio_del_dia, "n": portal.MAX_POR_DIA})
    antes = len(_eventos(tarea))
    r = _escribir(token, tarea, "otro más")
    assert r.status_code == 429 and portal.SIN_CUPO_DIA in r.text and 'value="' not in r.text.split("<textarea")[0][-5:]
    assert recibidos == [] and len(_eventos(tarea)) == antes


def test_una_tarea_escalada_guarda_el_mensaje_sin_pasar_por_el_agente(monkeypatch):
    tarea = _tarea()
    token = _link(cliente_como(ADMIN, PALMERAS), tarea)
    with postgres.engine().begin() as con:
        con.execute(text("UPDATE tareas SET estado = 'escalada', motivo_escalado = 'proveedor_rechaza' WHERE id = :t"), {"t": tarea})
    recibidos = _agente(monkeypatch, "confirmar", datetime(2030, 1, 7, 10, tzinfo=ZONA))
    assert _escribir(token, tarea, "al final lo hago").status_code == 303
    assert recibidos == [] and _estado(tarea) == "escalada" and _eventos(tarea)[-2:] == ["respuesta_proveedor", "mensaje_agente"]
    assert coordinador.ESCALADA in TestClient(crear_app()).get(f"/proveedor/{token}/tareas/{tarea}").text


def test_cargar_fecha_retomar_y_cancelar_validan(monkeypatch):
    admin = cliente_como(ADMIN, PALMERAS)
    tarea = _tarea()

    def accion(nombre, **datos):
        return admin.post(f"/mantenimiento/tareas/{tarea}/{nombre}", data={**datos, "csrf": admin.csrf})

    hoy = datetime.now(ZONA)
    for fecha, hora in ((f"{hoy:%Y-%m-%d}", "10:00"), ("", "10:00"), ("2030-13-01", "10:00")):  # hoy no sirve
        r = accion("fecha", fecha=fecha, hora=hora)
        assert r.status_code == 422 and 'class="alerta"' in r.text and _estado(tarea) == "esperando_proveedor"
    assert accion("retomar").status_code == 422  # no está escalada
    libre = _libre(tarea)
    assert accion("fecha", fecha=f"{libre:%Y-%m-%d}", hora=f"{libre:%H:%M}").status_code == 200
    assert (_estado(tarea), _uno("SELECT fecha_confirmada FROM tareas WHERE id = :t", t=tarea)) == ("confirmada", libre)
    assert _uno("SELECT texto FROM tareas_eventos WHERE tarea_id = :t ORDER BY id DESC LIMIT 1", t=tarea).startswith(
        "La administración confirmó tu visita")
    with postgres.engine().begin() as con:
        con.execute(text("UPDATE tareas SET estado = 'escalada', motivo_escalado = 'sin_acceso' WHERE id = :t"), {"t": tarea})
    assert accion("retomar", mensaje="Probemos de nuevo").status_code == 200
    # la visita confirmada todavía no pasó: retomar vuelve a ella
    assert _estado(tarea) == "confirmada" and _eventos(tarea)[-1] == "mensaje_administracion"
    vence = _uno("SELECT proximo_vencimiento FROM planes_mantenimiento p JOIN tareas t ON t.plan_id = p.id WHERE t.id = :t", t=tarea)
    assert accion("cancelar").status_code == 200 and _estado(tarea) == "cancelada"
    assert _uno("SELECT proximo_vencimiento FROM planes_mantenimiento p JOIN tareas t ON t.plan_id = p.id WHERE t.id = :t",
                t=tarea) > vence
    assert accion("cancelar").status_code == 422 and accion("responder", mensaje="hola").status_code == 422


def test_otro_consorcio_no_ve_ni_actua_sobre_estas_tareas():
    tarea = _tarea()
    proveedor = _uno("SELECT proveedor_id FROM tareas WHERE id = :t", t=tarea)
    robles = cliente_como(MULTI, ROBLES)
    assert robles.get(f"/mantenimiento/tareas/{tarea}").status_code == 404
    for accion, datos in (("responder", {"mensaje": "hola"}), ("aprobar-fecha", {}), ("no-aceptar-fecha", {}),
                          ("fecha", {"fecha": "2030-01-07", "hora": "10:00"}), ("retomar", {}), ("cancelar", {})):
        assert robles.post(f"/mantenimiento/tareas/{tarea}/{accion}", data={**datos, "csrf": robles.csrf}).status_code == 404
    assert robles.post(f"/mantenimiento/proveedores/{proveedor}/link", data={"csrf": robles.csrf}).status_code == 404
    assert _estado(tarea) == "esperando_proveedor" and _uno("SELECT count(*) FROM links_proveedor") == 0


def test_con_el_interruptor_la_visita_confirmada_se_mantiene_mientras_la_nueva_esta_propuesta():
    admin = cliente_como(ADMIN, PALMERAS)
    admin.post("/mantenimiento/tareas/aprobacion", data={"activo": "si", "csrf": admin.csrf})
    tarea = _tarea()
    token = _link(admin, tarea)
    with Session(postgres.engine()) as s:
        libres = agenda.horarios_libres(s, PALMERAS, tarea, datetime.now(ZONA))
    vigente = libres[0]
    nueva = next(h for h in libres if h.date() != vigente.date())
    admin.post(f"/mantenimiento/tareas/{tarea}/fecha", data={"fecha": f"{vigente:%Y-%m-%d}", "hora": f"{vigente:%H:%M}",
                                                              "csrf": admin.csrf})
    identidad = resolver_identidad(ADMIN, PALMERAS)

    def fechas():
        return _estado(tarea), _uno("SELECT fecha_confirmada FROM tareas WHERE id = :t", t=tarea)

    for aprobar in (False, True):
        _escribir(token, tarea, f"puedo el {nueva:%d/%m} a las {nueva:%H:%M}" + " entonces" * aprobar)  # no repetido
        assert fechas() == ("fecha_propuesta", vigente)
        assert [v["inicio"] for v in agenda.proximas_visitas(identidad, datetime.now(ZONA))] == [vigente]  # sigue en pie
        admin.post(f"/mantenimiento/tareas/{tarea}/{'aprobar-fecha' if aprobar else 'no-aceptar-fecha'}", data={"csrf": admin.csrf})
        ultimo = _uno("SELECT texto FROM tareas_eventos WHERE tarea_id = :t ORDER BY id DESC LIMIT 1", t=tarea)
        if aprobar:
            assert fechas() == ("confirmada", nueva)
        else:
            assert fechas() == ("confirmada", vigente)
            assert ultimo.startswith("Se mantiene la visita del ") and "horarios" not in ultimo


def test_si_falla_el_proceso_el_mensaje_se_guarda_como_pregunta_pendiente(monkeypatch):
    tarea = _tarea()
    token = _link(cliente_como(ADMIN, PALMERAS), tarea)

    def falla(mensaje, contexto, almacen):
        raise RuntimeError("se cayó algo")

    monkeypatch.setattr(coordinador, "atender", falla)
    assert _escribir(token, tarea, "el jueves puedo").status_code == 303
    assert _estado(tarea) == "esperando_proveedor" and _eventos(tarea)[-2:] == ["pregunta_derivada", "mensaje_agente"]
    pagina = TestClient(crear_app()).get(f"/proveedor/{token}/tareas/{tarea}").text
    assert "el jueves puedo" in pagina and "No pudimos procesar tu mensaje; la administración lo va a ver por acá" in pagina
    assert [t["espera"] for t in integracion.para_atender(resolver_identidad(ADMIN, PALMERAS))] == [integracion.PREGUNTA]
