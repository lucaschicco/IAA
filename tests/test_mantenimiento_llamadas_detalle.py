"""Llamar al proveedor desde el detalle de la tarea: el botón que dice "Llamando…", el estado de la llamada en la
conversación y el detalle que se actualiza solo. Con el cliente de Twilio simulado; los avisos de Twilio van firmados como
los firma Twilio. Datos de `sembrar-demo`: demo-admin-palmeras administra Las Palmeras y demo-multi solo Los Robles (en
Las Palmeras es propietaria)."""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from apoyo_web import cliente_como, manda_a_entrar, vaciar_y_sembrar
from fastapi.testclient import TestClient
from sqlalchemy import text
from twilio.request_validator import RequestValidator

from consorcio.agente.semilla import PALMERAS, ROBLES
from consorcio.almacen import postgres
from consorcio.config import config
from consorcio.mantenimiento import llamadas
from consorcio.web.app import crear_app

ADMIN, MULTI = "demo-admin-palmeras", "demo-multi"
TOKEN_TWILIO, PUBLICA = "secreto-de-prueba", "https://demo.example"
ASCENSOR = "+5491111111111"


class TwilioFalso:
    def __init__(self):
        self.llamadas, self.sms = [], []
        self.calls = SimpleNamespace(create=lambda **datos: self.llamadas.append(datos) or SimpleNamespace(sid="CA1"))
        self.messages = SimpleNamespace(create=lambda **datos: self.sms.append(datos) or SimpleNamespace(sid="SM-prueba"))

    def token(self, numero: int) -> str:
        return re.search(r"/twilio/llamadas/([^/]+)/voz$", self.llamadas[numero]["url"]).group(1)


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


def _tarea(consorcio: str, equipo: str, telefono: str | None) -> int:
    """Una tarea esperando al proveedor, con el teléfono del proveedor del mantenimiento programado."""
    plan = _uno("SELECT id FROM planes_mantenimiento WHERE consorcio_id = :c AND equipo = :e", c=consorcio, e=equipo)
    _sql("UPDATE planes_mantenimiento SET dias_tolerancia = 30 WHERE id = :p", p=plan)
    _sql("UPDATE proveedores SET telefono = :t WHERE id = (SELECT proveedor_id FROM planes_mantenimiento WHERE id = :p)",
         t=telefono, p=plan)
    return _uno("INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado) SELECT consorcio_id, id, "
                "proveedor_id, proximo_vencimiento, 'esperando_proveedor' FROM planes_mantenimiento WHERE id = :p "
                "RETURNING id", p=plan)


def _twilio(ruta: str, datos: dict):
    """Un aviso de Twilio, firmado sobre la URL pública."""
    firma = RequestValidator(TOKEN_TWILIO).compute_signature(PUBLICA + ruta, datos)
    return TestClient(crear_app()).post(ruta, data=datos, headers={"X-Twilio-Signature": firma})


def _final(token: str, estado: str = "completed") -> None:
    assert _twilio(f"/twilio/llamadas/{token}/estado", {"CallStatus": estado}).status_code == 200


# ------------------------------------------------------------------ el botón de la tarea


def test_el_boton_dice_llamando_y_el_estado_de_la_llamada_aparece_en_la_conversacion(twilio):
    tarea, admin = _tarea(PALMERAS, "Ascensor", ASCENSOR), cliente_como(ADMIN, PALMERAS)
    detalle = f"/mantenimiento/tareas/{tarea}"
    pagina = admin.get(detalle).text
    # sin JavaScript es un formulario común; con conversacion.js el botón se desactiva y dice "Llamando…"
    assert f'action="{detalle}/llamar" data-llamando="Llamando…"' in pagina and "/estaticos/conversacion.js" in pagina
    assert admin.post(f"{detalle}/llamar", data={"csrf": admin.csrf}, follow_redirects=False).status_code == 303
    pagina = admin.get(detalle).text
    assert 'Llamando al proveedor… <span class="estado">llamando</span>' in pagina
    assert f"{detalle}/llamar" not in pagina and 'hx-trigger="every 3s"' in pagina  # sin botón y consultando seguido
    token = twilio.token(0)
    _twilio(f"/twilio/llamadas/{token}/voz", {"CallSid": "CA1"})  # atendió
    assert 'Llamando al proveedor… <span class="estado">en curso</span>' in admin.get(detalle).text
    _twilio(f"/twilio/llamadas/{token}/respuesta?turno=1&silencios=1", {})  # calló dos veces seguidas
    _final(token)
    pagina = admin.get(detalle).text
    assert 'Llamada al proveedor <span class="estado">terminada</span>' in pagina and "No respondió" in pagina
    assert f"{detalle}/llamar" in pagina and 'hx-trigger="every 10s"' in pagina  # vuelve el botón


# ------------------------------------------------------------------ el detalle que se actualiza solo


def test_el_detalle_se_actualiza_solo_si_cambio_y_respeta_permisos(twilio):
    tarea, admin = _tarea(PALMERAS, "Ascensor", ASCENSOR), cliente_como(ADMIN, PALMERAS)
    vivo = f"/mantenimiento/tareas/{tarea}/vivo"
    pagina = admin.get(f"/mantenimiento/tareas/{tarea}").text
    version = re.search(r'/vivo\?v=([0-9a-f]+)" hx-trigger="every 10s"', pagina).group(1)
    assert admin.get(f"{vivo}?v={version}").status_code == 204  # nada cambió: no se reemplaza
    _sql("INSERT INTO tareas_eventos (consorcio_id, tarea_id, tipo, actor, texto, creado_en) "
         "VALUES (:c, :t, 'respuesta_proveedor', 'proveedor', 'Puedo el martes a las 10', now())", c=PALMERAS, t=tarea)
    nuevo = admin.get(f"{vivo}?v={version}")
    assert nuevo.status_code == 200 and "Puedo el martes a las 10" in nuevo.text
    assert '<div class="conv-lista" id="conversacion" hx-swap-oob="true">' in nuevo.text
    assert 'id="tarea-estado" hx-swap-oob="true"' in nuevo.text
    assert 'name="mensaje"' not in nuevo.text  # el cuadro para responder no viene: no se pisa lo que se escribe
    # de otro consorcio, un vecino y sin sesión
    assert cliente_como(MULTI, ROBLES).get(vivo).status_code == 404
    assert cliente_como(MULTI, PALMERAS).get(vivo).status_code == 403
    assert manda_a_entrar(TestClient(crear_app()).get(vivo, follow_redirects=False))
    # cerrada: deja de consultar
    _sql("UPDATE tareas SET estado = 'cancelada' WHERE id = :t", t=tarea)
    cerrada = admin.get(f"{vivo}?v={version}").text
    assert '<div id="tarea-vivo" hidden></div>' in cerrada and 'class="estado">Cancelada' in cerrada


# ------------------------------------------------------------------ el panel lateral de la lista


def test_la_lista_abre_el_panel_con_la_conversacion_y_el_boton_de_llamar(twilio):
    tarea, admin = _tarea(PALMERAS, "Ascensor", ASCENSOR), cliente_como(ADMIN, PALMERAS)
    lista = admin.get("/mantenimiento/tareas").text
    # sin JavaScript es un link al detalle; con htmx trae el panel al <dialog>
    assert (f'href="/mantenimiento/tareas/{tarea}#ultimo" hx-get="/mantenimiento/tareas/{tarea}/panel"' in lista
            and "Chat y llamada" in lista and 'id="panel-tarea-cuerpo"' in lista and "/estaticos/panel_tarea.js" in lista)
    _sql("INSERT INTO tareas_eventos (consorcio_id, tarea_id, tipo, actor, texto, creado_en) "
         "VALUES (:c, :t, 'respuesta_proveedor', 'proveedor', 'Puedo el martes a las 10', now())", c=PALMERAS, t=tarea)
    panel = admin.get(f"/mantenimiento/tareas/{tarea}/panel")
    assert panel.status_code == 200 and "Puedo el martes a las 10" in panel.text
    assert f'action="/mantenimiento/tareas/{tarea}/responder"' in panel.text and 'name="csrf"' in panel.text
    assert f'action="/mantenimiento/tareas/{tarea}/llamar"' in panel.text and 'hx-trigger="every 10s"' in panel.text
    assert cliente_como(MULTI, ROBLES).get(f"/mantenimiento/tareas/{tarea}/panel").status_code == 404
