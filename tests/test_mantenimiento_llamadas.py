"""Llamada al proveedor con Twilio y el pedido por SMS, con el cliente simulado y las firmas calculadas como las calcula
Twilio. Datos de `sembrar-demo`: la tarea es la del ascensor de Las Palmeras, esperando al proveedor."""
from __future__ import annotations

import re
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session
from twilio.base.exceptions import TwilioRestException
from twilio.request_validator import RequestValidator

from consorcio.agente.semilla import PALMERAS
from consorcio.almacen import postgres
from consorcio.config import config
from consorcio.identidad import resolver_identidad
from consorcio.mantenimiento import agenda, conversacion, demo, integracion, llamadas, portal
from consorcio.mantenimiento.tareas import ZONA
from consorcio.web.app import crear_app

ADMIN, TOKEN_TWILIO, PUBLICA = "demo-admin-palmeras", "secreto-de-prueba", "https://demo.example"
TELEFONO = "+5491112345678"
AHORA = datetime.now(ZONA)


class TwilioFalso:
    def __init__(self):
        self.llamadas, self.sms = [], []
        self.calls = SimpleNamespace(create=lambda **datos: self.llamadas.append(datos) or SimpleNamespace(sid="CA-prueba"))
        self.messages = SimpleNamespace(create=lambda **datos: self.sms.append(datos) or SimpleNamespace(sid="SM-prueba"))


@pytest.fixture
def twilio(monkeypatch) -> TwilioFalso:
    vaciar_y_sembrar()
    for clave, valor in {"twilio_account_sid": "AC-prueba", "twilio_auth_token": TOKEN_TWILIO,
                         "twilio_numero": "+5491100000000", "url_publica": PUBLICA}.items():
        monkeypatch.setattr(config, clave, valor)
    falso = TwilioFalso()
    monkeypatch.setattr(llamadas, "_cliente", lambda: falso)
    return falso


def _sql(sql: str, **parametros):
    with postgres.engine().begin() as con:
        return con.execute(text(sql), parametros)


def _uno(sql: str, **parametros):
    return _sql(sql, **parametros).scalar()


def _admin():
    return resolver_identidad(ADMIN, PALMERAS)


def _tarea(telefono: str | None = TELEFONO, estado: str = "esperando_proveedor") -> int:
    plan = _uno("SELECT id FROM planes_mantenimiento WHERE consorcio_id = :c AND equipo = 'Ascensor'", c=PALMERAS)
    _sql("UPDATE planes_mantenimiento SET dias_tolerancia = 30 WHERE id = :p", p=plan)
    _sql("UPDATE proveedores SET telefono = :t WHERE id = (SELECT proveedor_id FROM planes_mantenimiento WHERE id = :p)",
         t=telefono, p=plan)
    return _uno("INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado) SELECT consorcio_id, id, "
                "proveedor_id, proximo_vencimiento, :e FROM planes_mantenimiento WHERE id = :p RETURNING id", p=plan, e=estado)


def _otra_tarea(tarea: int) -> int:
    """Otra tarea abierta del mismo proveedor, de otro mantenimiento programado."""
    plan = _uno("SELECT id FROM planes_mantenimiento WHERE consorcio_id = :c AND equipo <> 'Ascensor' ORDER BY id LIMIT 1",
                c=PALMERAS)
    _sql("UPDATE planes_mantenimiento SET proveedor_id = (SELECT proveedor_id FROM tareas WHERE id = :t) WHERE id = :p",
         t=tarea, p=plan)
    return _uno("INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado) SELECT consorcio_id, id, "
                "proveedor_id, proximo_vencimiento, 'esperando_proveedor' FROM planes_mantenimiento WHERE id = :p "
                "RETURNING id", p=plan)


def _link_del_sms(sms: dict) -> str:
    return re.search(rf"{PUBLICA}/proveedor/pedido/(\S+)$", sms["body"]).group(1)


def _llamar(twilio: TwilioFalso, tarea: int) -> tuple[str, datetime]:
    """Aprieta el botón. Devuelve el token de la llamada (sale de la URL que se le pasó a Twilio) y el horario ofrecido."""
    with Session(postgres.engine()) as s:
        primero = llamadas.horario_a_ofrecer(agenda.horarios_libres(s, PALMERAS, tarea, AHORA), AHORA)
    admin = cliente_como(ADMIN, PALMERAS)
    assert admin.post(f"/mantenimiento/tareas/{tarea}/llamar", data={"csrf": admin.csrf}, follow_redirects=False).status_code == 303
    token = re.search(r"/twilio/llamadas/([^/]+)/voz$", twilio.llamadas[-1]["url"]).group(1)
    return token, primero


def _twilio(ruta: str, datos: dict | None = None, firma: str | None = None):
    """Un pedido como lo manda Twilio: firmado sobre la URL pública."""
    datos = datos or {}
    firma = RequestValidator(TOKEN_TWILIO).compute_signature(PUBLICA + ruta, datos) if firma is None else firma
    return TestClient(crear_app()).post(ruta, data=datos, headers={"X-Twilio-Signature": firma})


def _responder(token: str, intento: int = 1, **datos):
    return _twilio(f"/twilio/llamadas/{token}/respuesta?intento={intento}", datos)


def _estado(tarea: int) -> tuple:
    return _sql("SELECT estado, fecha_confirmada, fecha_propuesta FROM tareas WHERE id = :t", t=tarea).one()


def _eventos_llamada(tarea: int) -> list[str]:
    return list(_sql("SELECT texto FROM tareas_eventos WHERE tarea_id = :t AND tipo = 'llamada' ORDER BY id", t=tarea).scalars())


# ------------------------------------------------------------------ el botón y la llamada


def test_el_boton_aparece_solo_con_telefono_twilio_configurado_y_esperando_al_proveedor(twilio, monkeypatch):
    admin = cliente_como(ADMIN, PALMERAS)
    tarea = _tarea()
    assert "/llamar" in admin.get(f"/mantenimiento/tareas/{tarea}").text
    monkeypatch.setattr(config, "url_publica", "")
    assert "/llamar" not in admin.get(f"/mantenimiento/tareas/{tarea}").text
    monkeypatch.setattr(config, "url_publica", PUBLICA)
    _sql("UPDATE proveedores SET telefono = NULL")
    assert "/llamar" not in admin.get(f"/mantenimiento/tareas/{tarea}").text
    _sql("UPDATE proveedores SET telefono = :t", t=TELEFONO)
    _sql("UPDATE tareas SET estado = 'escalada', motivo_escalado = 'agresivo' WHERE id = :t", t=tarea)
    assert "/llamar" not in admin.get(f"/mantenimiento/tareas/{tarea}").text


def test_la_llamada_ofrece_el_primer_horario_libre_y_lo_dice_en_castellano(twilio):
    tarea = _tarea()
    token, inicio = _llamar(twilio, tarea)
    llamada = twilio.llamadas[0]
    # solo estos cuatro: una cuenta de prueba rechaza otros
    assert llamada == {"to": TELEFONO, "from_": "+5491100000000", "url": f"{PUBLICA}/twilio/llamadas/{token}/voz",
                       "status_callback": f"{PUBLICA}/twilio/llamadas/{token}/estado"}
    assert _eventos_llamada(tarea) == [f"Llamada: se ofreció el {llamadas.fecha_texto(inicio)}"]
    assert _uno("SELECT token_hash FROM llamadas_proveedor") != token  # se guarda el hash
    respuesta = _twilio(f"/twilio/llamadas/{token}/voz")
    assert respuesta.headers["content-type"].startswith("text/xml")
    twiml = respuesta.text
    dicha = llamadas.fecha_hablada(inicio)
    assert re.fullmatch(r"el \w+ \d{1,2} de \w+ a las? \d{1,2}( y (cuarto|media|\d+))? (de la mañana|del mediodía|de la tarde)", dicha)
    assert ("Hola, te llamamos de la administración del Edificio Las Palmeras por la revisión mensual del ascensor. "
            f"¿Podés venir {dicha}?") in twiml
    assert 'voice="Polly.Lupe-Neural"' in twiml and 'language="es-US"' in twiml and 'numDigits="1"' in twiml


def test_si_twilio_rechaza_la_llamada_el_log_tiene_el_codigo_y_la_pantalla_el_motivo(twilio, caplog):
    def rechaza(**_):
        raise TwilioRestException(400, "/2010-04-01/Accounts/AC-prueba/Calls.json", code=21219,
                                  msg=f"The number {TELEFONO} is unverified. Trial accounts may only make calls to verified numbers.")

    twilio.calls = SimpleNamespace(create=rechaza)
    tarea, admin = _tarea(), cliente_como(ADMIN, PALMERAS)
    pantalla = admin.post(f"/mantenimiento/tareas/{tarea}/llamar", data={"csrf": admin.csrf})
    assert pantalla.status_code == 422 and "solo llama a números verificados" in pantalla.text
    registro = next(r.getMessage() for r in caplog.records if "no se pudo llamar" in r.getMessage())
    assert "código=21219 http=400" in registro and "is unverified" in registro
    assert TELEFONO not in registro and "AC-prueba" not in registro
    assert _eventos_llamada(tarea)[-1] == "No se pudo hacer la llamada"


def test_la_voz_con_firma_valida_y_sin_sesion_da_200_con_twiml(twilio):
    token, _ = _llamar(twilio, _tarea())
    respuesta = _twilio(f"/twilio/llamadas/{token}/voz", {"CallSid": "CA-prueba", "CallStatus": "in-progress"})
    assert respuesta.status_code == 200 and respuesta.headers["content-type"].startswith("text/xml")
    assert respuesta.text.startswith("<?xml") and "<Gather" in respuesta.text and "¿Podés venir" in respuesta.text


def _sin_firma(ruta: str, datos: dict):
    """Como pide Twilio la TwiML en una cuenta de prueba: sin la cabecera de la firma."""
    return TestClient(crear_app()).post(ruta, data=datos)


def test_sin_firma_la_voz_y_la_respuesta_se_aceptan_solo_con_el_callsid_de_la_llamada(twilio):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    de_twilio = {"AccountSid": "AC-prueba", "CallSid": "CA-prueba", "CallStatus": "in-progress"}
    for ajeno in ({**de_twilio, "CallSid": "CA-otra"}, {**de_twilio, "AccountSid": "AC-otra"}, {}):
        assert _sin_firma(f"/twilio/llamadas/{token}/voz", ajeno).status_code == 403
    assert _sin_firma("/twilio/llamadas/token-que-no-existe/voz", de_twilio).status_code == 403
    voz = _sin_firma(f"/twilio/llamadas/{token}/voz", de_twilio)
    assert voz.status_code == 200 and "¿Podés venir" in voz.text
    # el estado llega firmado: sin firma no se acepta, ni con el CallSid
    assert _sin_firma(f"/twilio/llamadas/{token}/estado", {**de_twilio, "CallStatus": "completed"}).status_code == 403
    assert llamadas.AL_PORTAL in _sin_firma(f"/twilio/llamadas/{token}/respuesta?intento=1", {**de_twilio, "Digits": "2"}).text
    assert _uno("SELECT estado FROM llamadas_proveedor") == "rechazada" and len(twilio.sms) == 1


def _ofrecido_el(tarea: int, ahora: datetime, limite: date) -> datetime:
    """Llama con `ahora` fijo y la fecha límite en `limite` (sin tolerancia). Devuelve el horario ofrecido."""
    _sql("UPDATE tareas SET vencimiento = :v WHERE id = :t", v=limite, t=tarea)
    _sql("UPDATE planes_mantenimiento SET dias_tolerancia = 0 WHERE id = (SELECT plan_id FROM tareas WHERE id = :t)", t=tarea)
    llamadas.iniciar(_admin(), tarea, ahora)
    return _uno("SELECT inicio_ofrecido FROM llamadas_proveedor WHERE tarea_id = :t", t=tarea)


def test_se_ofrece_desde_el_segundo_dia_habil_y_las_10(twilio):
    # lunes 1/3/2027: no el martes a las 9 (el primero libre) sino el miércoles a las 10
    assert _ofrecido_el(_tarea(), datetime(2027, 3, 1, 9, tzinfo=ZONA), date(2027, 3, 31)) == datetime(2027, 3, 3, 10, tzinfo=ZONA)


def test_los_dias_habiles_no_cuentan_feriados_ni_fin_de_semana(twilio):
    # lunes 22/3/2027: martes 23 es el primero; del 24 al 26 son feriados y después viene el fin de semana
    assert _ofrecido_el(_tarea(), datetime(2027, 3, 22, 9, tzinfo=ZONA), date(2027, 4, 15)) == datetime(2027, 3, 29, 10, tzinfo=ZONA)


def test_si_la_fecha_limite_no_deja_anticipacion_se_ofrece_el_primero_libre(twilio):
    # con la fecha límite el martes 2/3/2027, no hay nada desde el miércoles: el martes a las 9
    assert _ofrecido_el(_tarea(), datetime(2027, 3, 1, 9, tzinfo=ZONA), date(2027, 3, 2)) == datetime(2027, 3, 2, 9, tzinfo=ZONA)


@pytest.mark.parametrize("ruta", ["voz", "respuesta?intento=1", "estado"])
def test_sin_firma_valida_da_403_con_una_twiml_que_corta(twilio, ruta, caplog):
    token, _ = _llamar(twilio, _tarea())
    # con la cabecera, la firma tiene que ser válida aunque el CallSid sea el de la llamada
    rechazo = _twilio(f"/twilio/llamadas/{token}/{ruta}", {"AccountSid": "AC-prueba", "CallSid": "CA-prueba"}, firma="falsa")
    assert rechazo.status_code == 403 and rechazo.headers["content-type"].startswith("text/xml")
    assert "<Hangup/>" in rechazo.text and "<html" not in rechazo.text
    registro = next(r.getMessage() for r in caplog.records if "firma de Twilio rechazada" in r.getMessage())
    assert f"url_validada={PUBLICA}/twilio/llamadas/<token>/{ruta}" in registro and token not in registro
    assert _sin_firma(f"/twilio/llamadas/{token}/{ruta}", {"Digits": "1"}).status_code == 403
    assert _uno("SELECT estado FROM llamadas_proveedor") == "iniciada"


# ------------------------------------------------------------------ la respuesta


@pytest.mark.parametrize("datos", [{"Digits": "1"}, {"SpeechResult": "Sí, puedo."}])
def test_con_1_o_si_se_confirma_con_la_herramienta_del_agente(twilio, datos):
    tarea = _tarea()
    token, inicio = _llamar(twilio, tarea)
    twiml = _responder(token, **datos).text
    assert f"Listo, quedó confirmado {llamadas.fecha_hablada(inicio)}. ¡Gracias!" in twiml
    assert _estado(tarea)[:2] == ("confirmada", inicio)
    assert _eventos_llamada(tarea)[-1] == "Aceptó por teléfono"
    assert _uno("SELECT count(*) FROM avisos WHERE tarea_id = :t", t=tarea) == 1  # como cualquier confirmación
    assert twilio.sms == []


def test_con_el_interruptor_prendido_queda_propuesta(twilio):
    conversacion.cambiar_aprobar_fechas(_admin(), True)
    tarea = _tarea()
    token, inicio = _llamar(twilio, tarea)
    assert "a la administración, que lo confirma por el chat" in _responder(token, Digits="1").text
    assert _estado(tarea) == ("fecha_propuesta", None, inicio)


def test_si_el_horario_ya_no_sirve_no_confirma_y_lo_manda_al_portal(twilio):
    tarea = _tarea()
    token, inicio = _llamar(twilio, tarea)
    _sql("DELETE FROM horarios_visitas WHERE consorcio_id = :c AND dia_semana = :d", c=PALMERAS, d=inicio.weekday())
    twiml = _responder(token, Digits="1").text
    assert ("Ese horario ya no está disponible. Entrá al link que te compartió la administración: ahí podés elegir otro "
            "horario o escribirnos. ¡Gracias!") in twiml and "SMS" not in twiml and "mensaje" not in twiml
    assert _estado(tarea)[0] == "esperando_proveedor"
    assert _eventos_llamada(tarea)[-2] == "Aceptó, pero el horario ya no estaba libre: se le pidió que coordine por el portal"
    assert len(twilio.sms) == 1 and _uno("SELECT estado FROM llamadas_proveedor") == "rechazada"


@pytest.mark.parametrize(("respuestas", "registrado"), [
    ([{"Digits": "2"}], "No aceptó por teléfono: se le pidió que coordine por el portal"),
    ([{"SpeechResult": "no, esa semana no"}], "No aceptó por teléfono: se le pidió que coordine por el portal"),
    ([{}, {}], "No respondió: se le pidió que coordine por el portal"),
])
def test_2_no_o_sin_respuesta_lo_mandan_al_portal_y_se_intenta_el_sms(twilio, respuestas, registrado):
    tarea = _tarea()
    proveedor = _uno("SELECT proveedor_id FROM tareas WHERE id = :t", t=tarea)
    viejo = portal.generar_link(_admin(), proveedor)
    token, _ = _llamar(twilio, tarea)
    for intento, datos in enumerate(respuestas, start=1):
        twiml = _responder(token, intento, **datos).text
        if intento < len(respuestas):  # sin respuesta, la primera vez repite la pregunta
            assert "¿Podés venir" in twiml and "intento=2" in twiml and twilio.sms == []
    # no promete un SMS: el SMS es un intento extra
    assert ("No hay problema. Entrá al link que te compartió la administración: ahí podés elegir otro horario o "
            "escribirnos. ¡Gracias!") in twiml and "SMS" not in twiml and "mensaje" not in twiml
    sms = twilio.sms[0]
    assert sms["to"] == TELEFONO and sms["body"].startswith(
        "Hola, te escribimos de la administración del Edificio Las Palmeras por la revisión mensual del ascensor.")
    assert portal.pedido_del_link(_link_del_sms(sms))[1] == tarea
    # el link permanente sigue andando
    assert portal.proveedor_del_link(viejo) is not None and TestClient(crear_app()).get(f"/proveedor/{viejo}").status_code == 200
    assert _estado(tarea)[0] == "esperando_proveedor"
    assert _eventos_llamada(tarea)[-2:] == [registrado, "Se le mandó un SMS con el link al chat de este pedido"]


def test_si_twilio_rechaza_el_sms_de_la_llamada_queda_registrado_y_sigue(twilio, caplog):
    def rechaza(**_):  # la cuenta de prueba no deja mandar mensajes propios
        raise TwilioRestException(400, "/2010-04-01/Accounts/AC-prueba/Messages.json", code=572006,
                                  msg="Trial accounts can only send predefined messages")

    twilio.messages = SimpleNamespace(create=rechaza)
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    respuesta = _responder(token, Digits="2")
    assert respuesta.status_code == 200 and llamadas.AL_PORTAL in respuesta.text
    assert _eventos_llamada(tarea)[-2:] == ["No aceptó por teléfono: se le pidió que coordine por el portal",
                                            "No se pudo mandar el SMS"]
    assert any("código=572006 http=400" in r.getMessage() for r in caplog.records)
    assert "No aceptó por teléfono" in [n["que"] for n in integracion.novedades([_admin()], datetime.now(ZONA))]


def test_el_edificio_se_dice_sin_lo_que_va_entre_parentesis(twilio):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    twiml = _twilio(f"/twilio/llamadas/{token}/voz").text
    assert "del Edificio Las Palmeras por" in twiml and "(demo)" not in twiml
    _responder(token, Digits="2")
    assert "del Edificio Las Palmeras por" in twilio.sms[0]["body"] and "(demo)" not in twilio.sms[0]["body"]


def test_una_llamada_ya_respondida_no_se_procesa_de_nuevo(twilio):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    _responder(token, Digits="2")
    eventos = _eventos_llamada(tarea)
    assert "<Say" not in _responder(token, Digits="1").text
    _twilio(f"/twilio/llamadas/{token}/estado", {"CallStatus": "completed"})
    assert (_estado(tarea)[0], len(twilio.sms), _eventos_llamada(tarea)) == ("esperando_proveedor", 1, eventos)


def test_si_no_atiende_el_status_callback_registra_el_evento_y_manda_el_sms(twilio):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    assert _twilio(f"/twilio/llamadas/{token}/estado", {"CallStatus": "no-answer"}).status_code == 200
    assert _eventos_llamada(tarea)[-2:] == ["No atendió", "Se le mandó un SMS con el link al chat de este pedido"]
    assert len(twilio.sms) == 1 and _uno("SELECT estado FROM llamadas_proveedor") == "sin_respuesta"
    assert "Llamada sin respuesta" in [n["que"] for n in integracion.novedades([_admin()], datetime.now(ZONA))]
    desconocido = _twilio("/twilio/llamadas/token-que-no-existe/estado", {"CallStatus": "no-answer"})
    assert desconocido.status_code == 404 and "<Hangup/>" in desconocido.text


# ------------------------------------------------------------------ el pedido por SMS y el link de la tarea


def test_al_publicar_el_pedido_le_llega_un_sms_con_el_link_de_esa_tarea(twilio):
    tarea = _tarea(estado="pendiente")
    otra = _otra_tarea(tarea)
    assert conversacion.publicar_pedidos(PALMERAS, AHORA) == 1
    assert len(twilio.sms) == 1 and twilio.sms[0]["to"] == TELEFONO
    assert re.fullmatch(r"Hola, te escribimos de la administración del Edificio Las Palmeras por la revisión mensual "
                        rf"del ascensor\. Se puede hacer hasta el \d\d/\d\d/\d{{4}}\. Coordiná el día y la hora por acá: "
                        rf"{PUBLICA}/proveedor/pedido/\S+", twilio.sms[0]["body"])
    assert _eventos_llamada(tarea) == ["Pedido enviado por SMS"]
    token, web = _link_del_sms(twilio.sms[0]), TestClient(crear_app())
    pagina = web.get(f"/proveedor/pedido/{token}")
    # abre directo el chat de esa tarea, sin "Mis pedidos", y se puede escribir ahí
    assert pagina.status_code == 200 and "<h1>Ascensor</h1>" in pagina.text and "Mis pedidos" not in pagina.text
    csrf = re.search(r'name="csrf" value="([^"]+)"', pagina.text).group(1)
    escrito = web.post(f"/proveedor/pedido/{token}", data={"csrf": csrf, "mensaje": "Hola"}, follow_redirects=False)
    assert (escrito.status_code, escrito.headers["location"]) == (303, f"/proveedor/pedido/{token}#ultimo")
    assert web.post(f"/proveedor/pedido/{token}", data={"csrf": "otro", "mensaje": "Hola"}).status_code == 403
    # y no las otras del mismo proveedor: no sirve como link permanente
    for ruta in (f"/proveedor/{token}", f"/proveedor/{token}/tareas/{otra}", f"/proveedor/{token}/tareas/{tarea}"):
        assert web.get(ruta).status_code == 404


@pytest.mark.parametrize("cierre", ["realizada", "cancelada"])
def test_el_link_de_la_tarea_deja_de_servir_al_cerrarla(twilio, cierre):
    tarea = _tarea(estado="pendiente")
    conversacion.publicar_pedidos(PALMERAS, AHORA)
    token, web = _link_del_sms(twilio.sms[0]), TestClient(crear_app())
    pagina = web.get(f"/proveedor/pedido/{token}")
    csrf = re.search(r'name="csrf" value="([^"]+)"', pagina.text).group(1)
    _sql("UPDATE tareas SET estado = :e WHERE id = :t", e=cierre, t=tarea)
    assert web.get(f"/proveedor/pedido/{token}").status_code == 404
    assert web.post(f"/proveedor/pedido/{token}", data={"csrf": csrf, "mensaje": "Hola"}).status_code == 404
    assert portal.pedido_del_link(token) is None


def test_si_el_sms_del_pedido_falla_el_pedido_se_publica_igual(twilio, caplog):
    def falla(**_):
        raise TwilioRestException(400, "/2010-04-01/Accounts/AC-prueba/Messages.json", code=572006,
                                  msg="Trial accounts can only send predefined messages")

    twilio.messages = SimpleNamespace(create=falla)
    tarea = _tarea(estado="pendiente")
    assert conversacion.publicar_pedidos(PALMERAS, AHORA) == 1
    assert _estado(tarea)[0] == "esperando_proveedor" and _eventos_llamada(tarea) == ["No se pudo mandar el SMS"]
    assert any("código=572006 http=400 mensaje='Trial accounts can only send predefined messages'" in r.getMessage()
               for r in caplog.records)


def test_reiniciar_la_demo_borra_las_llamadas_y_los_links_de_tarea(twilio, monkeypatch):
    monkeypatch.setattr(config, "web_selector_usuarios", True)
    tarea = _tarea(estado="pendiente")
    conversacion.publicar_pedidos(PALMERAS, AHORA)
    _llamar(twilio, tarea)
    demo.reiniciar([PALMERAS])
    assert (_uno("SELECT count(*) FROM llamadas_proveedor"), _uno("SELECT count(*) FROM links_tarea")) == (0, 0)
