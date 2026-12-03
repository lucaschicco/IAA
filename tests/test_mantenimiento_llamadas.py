"""Llamada al proveedor con Twilio y el pedido por SMS, con el cliente simulado y las firmas calculadas como las calcula
Twilio. Datos de `sembrar-demo`: la tarea es la del ascensor de Las Palmeras, esperando al proveedor."""
from __future__ import annotations

import html
import re
import threading
import time
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import text
from sqlalchemy.orm import Session
from twilio.base.exceptions import TwilioRestException
from twilio.request_validator import RequestValidator

from consorcio.agente.semilla import PALMERAS
from consorcio.almacen import postgres
from consorcio.config import config
from consorcio.identidad import resolver_identidad
from consorcio.mantenimiento import (
    agenda,
    avisos,
    conversacion,
    coordinador,
    demo,
    integracion,
    llamadas,
    portal,
)
from consorcio.mantenimiento.tareas import ZONA
from consorcio.web.app import crear_app

EN_SEGUNDO_PLANO = llamadas._en_segundo_plano  # el de verdad: el fixture lo cambia por uno que corre en el momento

ADMIN, TOKEN_TWILIO, PUBLICA = "demo-admin-palmeras", "secreto-de-prueba", "https://demo.example"
TELEFONO = "+5491112345678"
AHORA = datetime.now(ZONA)


class TwilioFalso:
    def __init__(self):
        self.llamadas, self.sms = [], []
        self.calls = SimpleNamespace(create=lambda **datos: self.llamadas.append(datos) or SimpleNamespace(sid="CA-prueba"))
        self.messages = SimpleNamespace(create=lambda **datos: self.sms.append(datos) or SimpleNamespace(sid="SM-prueba"))


class Modelo:
    """El modelo del agente, simulado: contesta, en orden, lo que se le guionó, y guarda lo que recibió."""

    def __init__(self):
        self.respuestas, self.recibidos, self.falla = [], [], None

    def bind_tools(self, herramientas, **opciones):
        self.opciones = opciones  # por teléfono, sin pensamiento
        return self

    def invoke(self, mensajes):
        if self.falla:
            raise self.falla
        self.recibidos.append(mensajes)
        return self.respuestas.pop(0)


def _ai(texto: str = "", *llamadas_: tuple[str, dict]) -> AIMessage:
    return AIMessage(content=texto, tool_calls=[{"name": n, "args": a, "id": f"l{i}"} for i, (n, a) in enumerate(llamadas_)],
                     usage_metadata={"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100})


@pytest.fixture
def modelo(monkeypatch) -> Modelo:
    m = Modelo()
    monkeypatch.setattr(coordinador, "obtener_llm", lambda *a, **k: m)
    monkeypatch.setattr(coordinador, "tope_excedido", lambda: False)
    monkeypatch.setattr(config, "mantenimiento_llm_provider", "anthropic")  # con el simulado iría por la demo
    return m


@pytest.fixture
def twilio(monkeypatch) -> TwilioFalso:
    vaciar_y_sembrar()
    for clave, valor in {"twilio_account_sid": "AC-prueba", "twilio_auth_token": TOKEN_TWILIO,
                         "twilio_numero": "+5491100000000", "url_publica": PUBLICA}.items():
        monkeypatch.setattr(config, clave, valor)
    falso = TwilioFalso()
    monkeypatch.setattr(llamadas, "_cliente", lambda: falso)
    monkeypatch.setattr(llamadas, "_en_segundo_plano", lambda funcion, *argumentos: funcion(*argumentos))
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


def _responder(token: str, turno: int = 1, silencios: int = 0, **datos):
    return _twilio(f"/twilio/llamadas/{token}/respuesta?turno={turno}&silencios={silencios}", datos)


def _decir(token: str, habla: str, turno: int = 1):
    """Lo que dice el proveedor, siguiendo los `Redirect` como Twilio: devuelve el último pedido."""
    return _seguir(_responder(token, turno, SpeechResult=habla))[0]


def _seguir(respuesta) -> tuple:
    """Sigue los `Redirect` como Twilio, con pedidos firmados. Devuelve el último pedido y cuántas vueltas dio."""
    vueltas = 0
    while (volver := re.search(r"<Redirect[^>]*>([^<]+)</Redirect>", respuesta.text)):
        respuesta, vueltas = _twilio(html.unescape(volver.group(1)).removeprefix(PUBLICA)), vueltas + 1
    return respuesta, vueltas


def _callar(token: str):
    """El segundo silencio seguido: la llamada termina."""
    return _responder(token, 1, 1)


def _chat(tarea: int) -> list[dict]:
    with Session(postgres.engine()) as s:
        return conversacion.mensajes(s, tarea)


def _estado(tarea: int) -> tuple:
    return _sql("SELECT estado, fecha_confirmada, fecha_propuesta FROM tareas WHERE id = :t", t=tarea).one()


def _eventos_llamada(tarea: int) -> list[str]:
    return list(_sql("SELECT texto FROM tareas_eventos WHERE tarea_id = :t AND tipo = 'llamada' ORDER BY id", t=tarea).scalars())


# ------------------------------------------------------------------ el botón y la llamada


def test_el_boton_aparece_solo_con_telefono_twilio_configurado_y_esperando_al_proveedor(twilio, monkeypatch):
    admin = cliente_como(ADMIN, PALMERAS)
    tarea = _tarea()
    panel = f"/mantenimiento/tareas/{tarea}/panel"  # el botón está en el panel lateral de la lista
    assert "/llamar" in admin.get(panel).text
    monkeypatch.setattr(config, "url_publica", "")
    assert "/llamar" not in admin.get(panel).text
    monkeypatch.setattr(config, "url_publica", PUBLICA)
    _sql("UPDATE proveedores SET telefono = NULL")
    assert "/llamar" not in admin.get(panel).text
    _sql("UPDATE proveedores SET telefono = :t", t=TELEFONO)
    _sql("UPDATE tareas SET estado = 'escalada', motivo_escalado = 'agresivo' WHERE id = :t", t=tarea)
    assert "/llamar" not in admin.get(panel).text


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
            f"Tenemos lugar {dicha}. ¿Te sirve, o qué día y hora te queda bien?") in twiml
    assert 'voice="Polly.Lupe-Neural"' in twiml and 'language="es-US"' in twiml  # la voz que habla
    assert 'input="speech"' in twiml and 'language="es-AR"' in twiml and "jueves" in twiml  # lo que escucha, con pistas
    assert "presioná" not in twiml and "numDigits" not in twiml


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
    assert respuesta.text.startswith("<?xml") and "<Gather" in respuesta.text and "¿Te sirve" in respuesta.text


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
    assert voz.status_code == 200 and "¿Te sirve" in voz.text
    # el estado llega firmado: sin firma no se acepta, ni con el CallSid
    assert _sin_firma(f"/twilio/llamadas/{token}/estado", {**de_twilio, "CallStatus": "completed"}).status_code == 403
    assert llamadas.AL_PORTAL in _sin_firma(f"/twilio/llamadas/{token}/respuesta?turno=1&silencios=1", de_twilio).text
    assert _uno("SELECT estado FROM llamadas_proveedor") == "sin_respuesta" and len(twilio.sms) == 1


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


@pytest.mark.parametrize("ruta", ["voz", "respuesta?turno=1&silencios=0", "estado"])
def test_sin_firma_valida_da_403_con_una_twiml_que_corta(twilio, ruta, caplog):
    token, _ = _llamar(twilio, _tarea())
    # con la cabecera, la firma tiene que ser válida aunque el CallSid sea el de la llamada
    rechazo = _twilio(f"/twilio/llamadas/{token}/{ruta}", {"AccountSid": "AC-prueba", "CallSid": "CA-prueba"}, firma="falsa")
    assert rechazo.status_code == 403 and rechazo.headers["content-type"].startswith("text/xml")
    assert "<Hangup/>" in rechazo.text and "<html" not in rechazo.text
    registro = next(r.getMessage() for r in caplog.records if "firma de Twilio rechazada" in r.getMessage())
    assert f"url_validada={PUBLICA}/twilio/llamadas/<token>/{ruta}" in registro and token not in registro
    assert _sin_firma(f"/twilio/llamadas/{token}/{ruta}", {"SpeechResult": "sí"}).status_code == 403
    assert _uno("SELECT estado FROM llamadas_proveedor") == "iniciada"


# ------------------------------------------------------------------ la conversación por voz


@pytest.mark.parametrize(("aprobar", "linea", "estado"), [(False, "Visita confirmada", "confirmada"),
                                                        (True, "Fecha propuesta, la administración la confirma", "fecha_propuesta")])
def test_si_acepta_por_voz_el_agente_guarda_la_fecha_y_la_dice_hablada(twilio, modelo, aprobar, linea, estado):
    conversacion.cambiar_aprobar_fechas(_admin(), aprobar)
    tarea = _tarea()
    token, inicio = _llamar(twilio, tarea)
    modelo.respuestas = [_ai("", ("confirmar_visita", {"inicio": f"{inicio:%Y-%m-%d %H:%M}"})), _ai("¡Genial, gracias!")]
    twiml = _decir(token, "Sí, me sirve").text
    assert "¡Genial, gracias!" in twiml and f"{linea}: {llamadas.fecha_hablada(inicio)}." in twiml
    assert "<Hangup" in twiml and "<Gather" not in twiml
    assert _estado(tarea)[0] == estado and _uno("SELECT estado FROM llamadas_proveedor") == "aceptada" and twilio.sms == []
    # el agente supo que era por teléfono y vio el horario que se ofreció
    assert "<canal>" in modelo.recibidos[0][1].content and "se ofreció" in modelo.recibidos[0][2].content
    # por teléfono, sin pensamiento y con los horarios libres en los datos, por día y en franjas, como se dicen
    assert modelo.opciones == coordinador.PENSAMIENTO_POR_TELEFONO
    assert re.search(r"<horarios_libres>\nLas horas en que se puede empezar[^\n]+\n\w+ \d{1,2} de \w+ \(\d{4}-\d\d-\d\d\): "
                     r"(?:de|a) las? \d", modelo.recibidos[0][1].content)
    # cada turno queda en la conversación, marcado por teléfono, y la administración lo ve en el detalle
    dicho, contestado = _chat(tarea)[-2:]
    assert (dicho["clase"], dicho["texto"], dicho["telefono"]) == ("proveedor", "Sí, me sirve", True)
    assert contestado["clase"] == "asistente" and contestado["telefono"] and linea in contestado["texto"]
    assert "· por teléfono" in cliente_como(ADMIN, PALMERAS).get(f"/mantenimiento/tareas/{tarea}/panel").text


def test_si_no_le_sirve_el_agente_repregunta_por_voz_y_despues_confirma(twilio, modelo):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    modelo.respuestas = [_ai("Dale. ¿Te queda bien el jueves a las 10 o el viernes a las 9?")]
    twiml = _decir(token, "Ese día no puedo").text
    assert "¿Te queda bien el jueves a las 10" in twiml and "<Gather" in twiml and "turno=2&amp;silencios=0" in twiml
    assert _estado(tarea)[0] == "esperando_proveedor" and _uno("SELECT estado FROM llamadas_proveedor") == "iniciada"
    with Session(postgres.engine()) as s:
        otro = agenda.horarios_libres(s, PALMERAS, tarea, AHORA)[-1]
    modelo.respuestas = [_ai("", ("confirmar_visita", {"inicio": f"{otro:%Y-%m-%d %H:%M}"})), _ai("Perfecto.")]
    twiml = _decir(token, "Mejor más adelante", turno=2).text
    assert f"Visita confirmada: {llamadas.fecha_hablada(otro)}." in twiml and "<Hangup" in twiml
    assert _estado(tarea)[:2] == ("confirmada", otro)
    assert "Ese día no puedo" in [m.content for m in modelo.recibidos[-1]]  # el agente ve el turno anterior


def test_con_dos_silencios_seguidos_lo_manda_al_link_y_se_intenta_el_sms(twilio, modelo):
    tarea = _tarea()
    proveedor = _uno("SELECT proveedor_id FROM tareas WHERE id = :t", t=tarea)
    viejo = portal.generar_link(_admin(), proveedor)
    token, _ = _llamar(twilio, tarea)
    twiml = _responder(token).text
    assert llamadas.NO_TE_ESCUCHE in twiml and "silencios=1" in twiml and twilio.sms == []
    twiml = _callar(token).text
    # no promete un SMS: el SMS es un intento extra
    assert llamadas.AL_PORTAL in twiml and "<Hangup" in twiml and "SMS" not in twiml and "mensaje" not in twiml
    assert modelo.recibidos == []  # sin nada que decir, no se llama al modelo
    sms = twilio.sms[0]
    assert sms["to"] == TELEFONO and sms["body"].startswith(
        "Hola, te escribimos de la administración del Edificio Las Palmeras por la revisión mensual del ascensor.")
    assert portal.pedido_del_link(_link_del_sms(sms))[1] == tarea
    # el link permanente sigue andando
    assert portal.proveedor_del_link(viejo) is not None and TestClient(crear_app()).get(f"/proveedor/{viejo}").status_code == 200
    assert _eventos_llamada(tarea)[-2:] == ["No respondió: se le pidió que coordine por el portal",
                                            "Se le mandó un SMS con el link al chat de este pedido"]


def test_al_llegar_al_maximo_de_turnos_lo_manda_al_link(twilio, modelo):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    modelo.respuestas = [_ai("¿Y qué otro día podrías?") for _ in range(llamadas.MAX_TURNOS)]
    for turno in range(1, llamadas.MAX_TURNOS + 1):
        twiml = _decir(token, f"No sé, déjame ver ({turno})", turno).text
        assert ("<Gather" in twiml) == (turno < llamadas.MAX_TURNOS)
    assert llamadas.AL_PORTAL in twiml and "<Hangup" in twiml
    assert _eventos_llamada(tarea)[-2:] == [llamadas.SIN_CONFIRMAR["sin_acuerdo"], llamadas.SMS_ENVIADO]
    assert "Llamada sin acuerdo" in [n["que"] for n in integracion.novedades([_admin()], datetime.now(ZONA))]


@pytest.mark.parametrize(("herramienta", "respuesta"), [
    (("pasar_a_administracion", {"resumen": "Pregunta cuánto se paga"}), "Eso te lo responde la administración por el link."),
    (("escalar", {"motivo": "proveedor_rechaza"}), "Entendido, la administración te responde por el link que te compartió."),
    (("pasar_a_administracion", {"resumen": "Pregunta cuánto se paga"}), ""),  # vacía: la frase fija
])
def test_si_queda_para_la_administracion_se_dice_la_respuesta_del_agente(twilio, modelo, herramienta, respuesta):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    modelo.respuestas = [_ai("", herramienta), _ai(respuesta)]
    twiml = _decir(token, "¿Cuánto me pagan?").text
    dicho = respuesta or coordinador.ESCALADA_POR_TELEFONO
    assert dicho in twiml and "<Hangup" in twiml and llamadas.AL_PORTAL not in twiml
    # lo mismo que queda en el chat
    assert _uno("SELECT texto FROM tareas_eventos WHERE tarea_id = :t AND tipo = 'mensaje_agente' ORDER BY id DESC LIMIT 1",
                t=tarea) == dicho
    # no dice que se le pidió coordinar por el portal: no se le dijo
    assert _eventos_llamada(tarea)[-2:] == ["La llamada quedó para la administración", llamadas.SMS_ENVIADO]



def test_si_pide_que_no_lo_llamen_mas_escala_y_la_llamada_corta_con_la_respuesta_del_agente(twilio, modelo):
    """El modelo está guionado: lo que se prueba es que el skill le llega por teléfono con la instrucción, y que al
    escalar la tarea queda escalada y la llamada corta diciendo la despedida del agente."""
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    despedida = "Entendido, la administración te responde por el link que te compartió. ¡Gracias!"
    modelo.respuestas = [_ai("", ("escalar", {"motivo": "proveedor_rechaza"})), _ai(despedida)]
    twiml = _decir(token, "No me llame más a este teléfono, por favor").text
    assert "no lo llamen o no lo contacten más" in modelo.recibidos[0][0].content
    assert despedida in twiml and "<Hangup" in twiml and llamadas.AL_PORTAL not in twiml
    assert _uno("SELECT estado || ':' || motivo_escalado FROM tareas WHERE id = :t", t=tarea) == "escalada:proveedor_rechaza"



def test_si_promete_a_la_administracion_sin_la_herramienta_queda_la_pregunta_y_la_llamada_corta(twilio, modelo):
    """El caso de la demo: el agente dijo que la administración le respondía sin usar `pasar_a_administracion`."""
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    dicho = "Esa fecha la tiene que aprobar la administración, que te responde por el link."
    modelo.respuestas = [_ai(dicho)]
    twiml = _decir(token, "Recién me desocupo a partir del 11").text
    assert dicho in twiml and "<Hangup" in twiml
    assert _uno("SELECT tipo FROM tareas_eventos WHERE tarea_id = :t AND tipo IN ('respuesta_proveedor', 'pregunta_derivada') "
                "ORDER BY id DESC LIMIT 1", t=tarea) == "pregunta_derivada"
    assert _eventos_llamada(tarea)[-2:] == ["La llamada quedó para la administración", llamadas.SMS_ENVIADO]


def test_si_el_proveedor_se_despide_el_agente_corta_la_llamada(twilio, modelo):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    modelo.respuestas = [_ai("", ("cortar_llamada", {})), _ai("Dale, gracias. ¡Que andes bien!")]
    twiml = _decir(token, "Bueno, listo, chau").text
    assert "Dale, gracias. ¡Que andes bien!" in twiml and "<Hangup" in twiml and llamadas.AL_PORTAL not in twiml
    assert _eventos_llamada(tarea)[-2:] == [llamadas.SIN_CONFIRMAR["despedida"], llamadas.SMS_ENVIADO]
    assert _estado(tarea)[0] == "esperando_proveedor"


@pytest.mark.parametrize("falla", ["modelo", "proceso"])
def test_si_el_agente_falla_termina_con_el_link_y_queda_para_la_administracion(twilio, modelo, monkeypatch, falla):
    if falla == "modelo":  # el agente responde con su texto fijo y una pregunta para la administración
        modelo.falla = TimeoutError()
    else:  # se deshace todo y el mensaje se guarda aparte, como en el portal
        monkeypatch.setattr(coordinador, "atender", lambda *a, **k: 1 / 0)
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    twiml = _decir(token, "Sí, me sirve").text
    assert llamadas.AL_PORTAL in twiml and "<Hangup" in twiml and "error" not in twiml.lower()
    with Session(postgres.engine()) as s:
        assert conversacion.pregunta_pendiente(s, tarea)
    assert any(m["derivada"] and m["telefono"] and m["texto"] == "Sí, me sirve" for m in _chat(tarea))
    assert _eventos_llamada(tarea)[-2:] == [llamadas.SIN_CONFIRMAR["derivada"], llamadas.SMS_ENVIADO]


def test_si_el_turno_no_responde_a_tiempo_termina_con_el_link_y_se_cierra_solo(twilio, monkeypatch):
    liberar = threading.Event()

    def lento(*_, **__):
        liberar.wait(10)
        raise RuntimeError("el modelo no respondió")

    monkeypatch.setattr(coordinador, "atender", lento)
    monkeypatch.setattr(llamadas, "ESPERA_POR_PEDIDO", 0.1)
    monkeypatch.setattr(llamadas, "ESPERA_TURNO", 0.3)
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    final, vueltas = _seguir(_responder(token, SpeechResult="Sí, me sirve"))
    assert llamadas.AL_PORTAL in final.text and "<Hangup" in final.text and vueltas >= 1  # nunca el error de Twilio
    liberar.set()
    for _ in range(100):  # el turno termina aparte: la pregunta para la administración, el cierre y el SMS
        if llamadas.SMS_ENVIADO in _eventos_llamada(tarea):
            break
        time.sleep(0.1)
    assert _eventos_llamada(tarea)[-2:] == [llamadas.SIN_CONFIRMAR["derivada"], llamadas.SMS_ENVIADO]


def test_un_turno_mas_largo_que_un_pedido_de_twilio_se_contesta_en_la_vuelta_siguiente(twilio, modelo, monkeypatch):
    """Lo que pasó en la prueba real: Twilio corta cada pedido a los ~5 segundos y el agente tardó 6 o 7. El primer pedido
    dice "Dame un segundo." y contesta con un Redirect; un pedido siguiente trae la respuesta."""

    class Lento(Modelo):
        def invoke(self, mensajes):
            time.sleep(0.3)
            return super().invoke(mensajes)

    lento = Lento()
    monkeypatch.setattr(coordinador, "obtener_llm", lambda *a, **k: lento)
    monkeypatch.setattr(llamadas, "ESPERA_POR_PEDIDO", 0.2)
    tarea = _tarea()
    token, inicio = _llamar(twilio, tarea)
    lento.respuestas = [_ai("", ("confirmar_visita", {"inicio": f"{inicio:%Y-%m-%d %H:%M}"})), _ai("¡Gracias!")]
    respuesta = _responder(token, SpeechResult="Sí, me sirve")
    assert "<Redirect" in respuesta.text and "vuelta=1" in respuesta.text
    dichos = [respuesta.text]
    while (volver := re.search(r"<Redirect[^>]*>([^<]+)</Redirect>", respuesta.text)):
        respuesta = _twilio(html.unescape(volver.group(1)).removeprefix(PUBLICA))
        dichos.append(respuesta.text)
    assert f"Visita confirmada: {llamadas.fecha_hablada(inicio)}." in dichos[-1] and "<Hangup" in dichos[-1]
    # "Dame un segundo." una sola vez por turno: en el primer pedido; las otras vueltas esperan en silencio
    assert len(dichos) >= 3 and llamadas.UN_SEGUNDO in dichos[0]
    assert not any(llamadas.UN_SEGUNDO in d or "<Say" in d for d in dichos[1:-1])
    assert _estado(tarea)[:2] == ("confirmada", inicio) and twilio.sms == []


def _esperar(condicion, segundos: float = 10) -> bool:
    for _ in range(int(segundos * 10)):
        if condicion():
            return True
        time.sleep(0.1)
    return False


def test_la_respuesta_no_espera_el_texto_del_aviso_a_los_vecinos(twilio, modelo, monkeypatch):
    """El aviso nace con la plantilla y sin publicar; el texto del modelo y la publicación van después."""
    monkeypatch.setattr(llamadas, "_en_segundo_plano", EN_SEGUNDO_PLANO)
    liberar = threading.Event()

    def redactar_lento(plan, contador):
        liberar.wait(10)
        return "Texto del modelo para los vecinos."

    monkeypatch.setattr(avisos, "redactar", redactar_lento)
    tarea = _tarea()
    token, inicio = _llamar(twilio, tarea)
    modelo.respuestas = [_ai("", ("confirmar_visita", {"inicio": f"{inicio:%Y-%m-%d %H:%M}"})), _ai("¡Gracias!")]
    antes = time.perf_counter()
    twiml = _decir(token, "Sí, me sirve").text
    assert time.perf_counter() - antes < 5 and f"Visita confirmada: {llamadas.fecha_hablada(inicio)}." in twiml
    texto, estado = _sql("SELECT texto, estado FROM avisos WHERE tarea_id = :t", t=tarea).one()
    assert texto.startswith("Va a venir un proveedor") and estado != "publicado"  # la plantilla, mientras tanto
    liberar.set()
    assert _esperar(lambda: _uno("SELECT texto FROM avisos WHERE tarea_id = :t", t=tarea) == "Texto del modelo para los vecinos.")


def test_la_respuesta_no_espera_el_sms(twilio, monkeypatch):
    monkeypatch.setattr(llamadas, "_en_segundo_plano", EN_SEGUNDO_PLANO)
    liberar, mandar = threading.Event(), llamadas._mandar_sms
    monkeypatch.setattr(llamadas, "_mandar_sms", lambda telefono, texto: liberar.wait(10) and mandar(telefono, texto))
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    antes = time.perf_counter()
    twiml = _callar(token).text
    assert time.perf_counter() - antes < 5 and llamadas.AL_PORTAL in twiml and twilio.sms == []
    liberar.set()
    assert _esperar(lambda: llamadas.SMS_ENVIADO in _eventos_llamada(tarea)) and len(twilio.sms) == 1


@pytest.mark.parametrize("estado", ["confirmada", "fecha_propuesta"])
def test_si_al_cortar_la_tarea_ya_tiene_fecha_no_se_registra_el_corte_ni_va_el_sms(twilio, estado):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    _sql("UPDATE tareas SET estado = :e WHERE id = :t", e=estado, t=tarea)  # se guardó mientras tanto
    eventos = _eventos_llamada(tarea)
    assert _twilio(f"/twilio/llamadas/{token}/estado", {"CallStatus": "completed"}).status_code == 200
    assert (_eventos_llamada(tarea), twilio.sms, _uno("SELECT estado FROM llamadas_proveedor")) == (eventos, [], "aceptada")


def test_si_el_turno_que_se_paso_del_tiempo_guarda_la_fecha_no_va_el_sms(twilio, modelo, monkeypatch):
    liberar = threading.Event()

    class Lento(Modelo):
        def invoke(self, mensajes):
            liberar.wait(10)
            return super().invoke(mensajes)

    lento = Lento()
    monkeypatch.setattr(coordinador, "obtener_llm", lambda *a, **k: lento)
    monkeypatch.setattr(llamadas, "ESPERA_POR_PEDIDO", 0.1)
    monkeypatch.setattr(llamadas, "ESPERA_TURNO", 0.2)
    tarea = _tarea()
    token, inicio = _llamar(twilio, tarea)
    lento.respuestas = [_ai("", ("confirmar_visita", {"inicio": f"{inicio:%Y-%m-%d %H:%M}"})), _ai("¡Gracias!")]
    assert llamadas.AL_PORTAL in _decir(token, "Sí, me sirve").text
    # Twilio corta con el link y avisa el estado mientras el turno sigue: el statusCallback espera a que termine
    corte = threading.Thread(target=lambda: _twilio(f"/twilio/llamadas/{token}/estado", {"CallStatus": "completed"}))
    corte.start()
    liberar.set()
    corte.join(10)
    for _ in range(100):  # en cualquier orden, la llamada termina aceptada
        if _uno("SELECT estado FROM llamadas_proveedor") != "iniciada":
            break
        time.sleep(0.1)
    assert _estado(tarea)[:2] == ("confirmada", inicio) and _uno("SELECT estado FROM llamadas_proveedor") == "aceptada"
    assert twilio.sms == [] and llamadas.SIN_CONFIRMAR["completed"] not in _eventos_llamada(tarea)


def test_si_twilio_rechaza_el_sms_de_la_llamada_queda_solo_en_el_log_y_sigue(twilio, caplog):
    def rechaza(**_):  # la cuenta de prueba no deja mandar mensajes propios
        raise TwilioRestException(400, "/2010-04-01/Accounts/AC-prueba/Messages.json", code=572006,
                                  msg="Trial accounts can only send predefined messages")

    twilio.messages = SimpleNamespace(create=rechaza)
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    respuesta = _callar(token)
    assert respuesta.status_code == 200 and llamadas.AL_PORTAL in respuesta.text
    # la conversación la ve el proveedor: el SMS que no salió queda solo en el log
    assert _eventos_llamada(tarea)[-1] == "No respondió: se le pidió que coordine por el portal"
    assert "No se pudo mandar el SMS" not in _eventos_llamada(tarea)
    assert any("código=572006 http=400" in r.getMessage() for r in caplog.records)
    assert "Llamada sin respuesta" in [n["que"] for n in integracion.novedades([_admin()], datetime.now(ZONA))]


def test_el_edificio_se_dice_sin_lo_que_va_entre_parentesis(twilio):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    twiml = _twilio(f"/twilio/llamadas/{token}/voz").text
    assert "del Edificio Las Palmeras por" in twiml and "(demo)" not in twiml
    _callar(token)
    assert "del Edificio Las Palmeras por" in twilio.sms[0]["body"] and "(demo)" not in twilio.sms[0]["body"]


def test_una_llamada_ya_respondida_no_se_procesa_de_nuevo(twilio):
    tarea = _tarea()
    token, _ = _llamar(twilio, tarea)
    _callar(token)
    eventos = _eventos_llamada(tarea)
    assert "<Say" not in _decir(token, "Sí, me sirve").text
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
    assert _estado(tarea)[0] == "esperando_proveedor" and _eventos_llamada(tarea) == []
    assert any("código=572006 http=400 mensaje='Trial accounts can only send predefined messages'" in r.getMessage()
               for r in caplog.records)


def test_reiniciar_la_demo_borra_las_llamadas_y_los_links_de_tarea(twilio, monkeypatch):
    monkeypatch.setattr(config, "web_selector_usuarios", True)
    tarea = _tarea(estado="pendiente")
    conversacion.publicar_pedidos(PALMERAS, AHORA)
    _llamar(twilio, tarea)
    demo.reiniciar([PALMERAS])
    assert (_uno("SELECT count(*) FROM llamadas_proveedor"), _uno("SELECT count(*) FROM links_tarea")) == (0, 0)
