"""Agente coordinador con herramientas, con un modelo simulado que pide las herramientas que se le guionan. Los primeros
corren con el almacén en memoria; los que necesitan la conversación guardada, contra la base y el portal."""
from __future__ import annotations

import inspect
import json
import re
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import text
from sqlalchemy.orm import Session

from consorcio import llm
from consorcio.agente.semilla import PALMERAS
from consorcio.almacen import postgres
from consorcio.cli import main
from consorcio.config import config
from consorcio.llm import Contador
from consorcio.mantenimiento import avisos, coordinador, evaluar
from consorcio.mantenimiento.agenda import horarios_libres
from consorcio.mantenimiento.coordinador import ContextoCoordinador, Trabajo, atender
from consorcio.mantenimiento.herramientas import FRANJAS, AlmacenEnMemoria, Herramientas
from consorcio.mantenimiento.interpretacion import Contexto, InterpretacionCierre
from consorcio.mantenimiento.revision_diaria import revisar_consorcio
from consorcio.mantenimiento.tareas import ZONA
from consorcio.web.app import crear_app

USO = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}
LIBRE = datetime(2026, 12, 10, 10, tzinfo=ZONA)  # jueves
CONTEXTO = ContextoCoordinador(
    consorcio_id="a",
    agenda=Contexto(ahora=datetime(2026, 12, 3, 9, tzinfo=ZONA), limite=date(2026, 12, 18), duracion=timedelta(minutes=60),
                    horario={dia: (time(9), time(18)) for dia in range(5)}),
    trabajo=Trabajo("Ascensor", "Mantenimiento mensual", "Edificio Inventado", acceso_lo_da="encargado"),
    historial=[("nosotros", "¿Qué día y a qué hora podés venir?")],
)


def _ai(texto: str = "", *llamadas: tuple[str, dict]) -> AIMessage:
    return AIMessage(content=texto, tool_calls=[{"name": n, "args": a, "id": f"l{i}"} for i, (n, a) in enumerate(llamadas)],
                     usage_metadata=USO)


class Modelo:
    """Contesta, en orden, lo que se le guionó. Guarda los mensajes que recibió en cada llamada."""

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


@pytest.fixture
def modelo(monkeypatch):
    m = Modelo()
    monkeypatch.setattr(coordinador, "obtener_llm", lambda *a, **k: m)
    monkeypatch.setattr(coordinador, "tope_excedido", lambda: False)
    monkeypatch.setattr(config, "mantenimiento_llm_provider", "anthropic")  # con el simulado iría por la demo
    return m


def _atender(modelo, *respuestas, contexto=CONTEXTO, mensaje="un mensaje"):
    modelo.respuestas = list(respuestas)
    almacen = AlmacenEnMemoria()
    return atender(mensaje, contexto, almacen), almacen


def test_confirmar_una_fecha_valida_guarda_y_una_invalida_no(modelo):
    r, almacen = _atender(modelo, _ai("", ("confirmar_visita", {"inicio": "2026-12-10 10:00"})), _ai("¡Genial, gracias!"))
    # en el chat, lo evaluado: el modelo como siempre, sin los datos del teléfono
    assert modelo.opciones == {} and "<canal>" not in modelo.recibidos[0][1].content
    assert "<horarios_libres>" in modelo.recibidos[0][1].content  # en los dos canales
    assert almacen.hechos == [("guardar_fecha", LIBRE, False)]
    assert r.respuesta == "¡Genial, gracias!\n\nVisita confirmada: jueves 10/12 a las 10:00."
    r, almacen = _atender(modelo, _ai("", ("confirmar_visita", {"inicio": "2026-12-08 10:00"})), _ai("Ese día es feriado, ¿otro?"))
    assert almacen.hechos == [] and r.guardado is None and r.respuesta == "Ese día es feriado, ¿otro?"
    assert modelo.recibidos[-1][-1].content == "No se guardó. Ese día es feriado."  # lo que le devolvió la herramienta


def test_con_el_interruptor_la_fecha_queda_propuesta(modelo):
    r, almacen = _atender(modelo, _ai("", ("confirmar_visita", {"inicio": "2026-12-10 10:00"})), _ai("Gracias."),
                          contexto=replace(CONTEXTO, aprobar_fechas=True))
    assert almacen.hechos == [("guardar_fecha", LIBRE, True)]
    assert r.respuesta.endswith("Fecha propuesta, la administración la confirma: jueves 10/12 a las 10:00.")


def test_escalar_por_rechazo_escala_de_inmediato(modelo):
    r, almacen = _atender(modelo, _ai("", ("escalar", {"motivo": "proveedor_rechaza"})), _ai("Entendido, gracias por avisar."))
    assert almacen.hechos == [("escalar", "proveedor_rechaza")] and r.motivo == "proveedor_rechaza"


def test_mas_de_diez_herramientas_deja_una_respuesta_fija_y_una_pregunta_pendiente(modelo):
    ver = ("ver_horarios_libres", {})
    r, almacen = _atender(modelo, *[_ai("", ver, ver) for _ in range(6)])  # la sexta pasaría de 10
    assert len(r.usadas) == 10 and almacen.hechos == []
    assert (r.respuesta, r.error) == (coordinador.ESCALADA, True) and r.resumen


def test_con_el_modelo_caido_respuesta_fija_y_pregunta_pendiente(modelo):
    modelo.falla = TimeoutError()
    r, almacen = _atender(modelo)
    assert (r.respuesta, r.error, r.motivo) == (coordinador.ESCALADA, True, None) and r.resumen and almacen.hechos == []


def test_por_telefono_la_respuesta_fija_ofrece_los_dos_primeros_dias_sin_horarios(modelo):
    """El lunes 7 y el martes 8 son feriados: los dos primeros días con horarios libres son el viernes 4 y el miércoles 9."""
    r, _ = _atender(modelo, _ai("¡Listo! Quedó confirmado el jueves a las 10."), contexto=replace(CONTEXTO, canal="telefono"))
    assert r.respuesta == "¿Qué día podés venir? Tengo el viernes 4 o el miércoles 9."


def test_si_habla_de_confirmar_sin_haber_guardado_se_reemplaza_la_respuesta(modelo):
    r, almacen = _atender(modelo, _ai("¡Listo! Quedó CONFIRMADO el jueves a las 10."))
    assert r.respuesta == ("¿Qué día y a qué hora podés venir? Estos horarios están libres: viernes 04/12 a las 09:00, "
                           "viernes 04/12 a las 13:00, miércoles 09/12 a las 09:00.")  # como mucho tres
    assert almacen.hechos == [] and "CONFIRMADO" not in r.respuesta
    # Con una visita confirmada vigente, "sigue confirmada" es verdad: se deja pasar
    con_visita = replace(CONTEXTO, visita_confirmada=LIBRE)
    r, _ = _atender(modelo, _ai("Tu visita sigue confirmada para el jueves a las 10."), contexto=con_visita)
    assert r.respuesta == "Tu visita sigue confirmada para el jueves a las 10."
    # Si en el mismo mensaje la canceló, ya no está vigente
    r, _ = _atender(modelo, _ai("", ("registrar_cancelacion", {})), _ai("Listo, queda confirmada la cancelación."),
                    contexto=con_visita)
    assert r.respuesta.startswith(coordinador.PEDIR_DIA_Y_HORA)


@pytest.mark.parametrize("respuesta, reemplaza", [
    ("Decime el horario y lo verifico para dejarlo confirmado.", False),  # el caso de la prueba en el navegador
    ("¿Te confirmo el jueves a las 10?", False),
    ("¿Confirmamos el viernes a las 9?", False),
    ("Listo, quedó agendado el jueves a las 10.", True),
    ("Te esperamos el jueves a las 10.", True),
    ("Perfecto. Visita confirmada para el jueves.", True),
])
def test_el_control_reemplaza_solo_afirmaciones_de_algo_confirmado(modelo, respuesta, reemplaza):
    r, _ = _atender(modelo, _ai(respuesta))
    assert (r.respuesta != respuesta) == reemplaza
    assert r.respuesta.startswith(coordinador.PEDIR_DIA_Y_HORA) == reemplaza


def test_con_la_duracion_registrada_en_180_minutos_el_sabado_sirve_a_las_9_y_no_a_las_10(modelo):
    con_sabado = replace(CONTEXTO, agenda=replace(CONTEXTO.agenda, horario={**CONTEXTO.agenda.horario, 5: (time(9), time(12))}))
    r, almacen = _atender(modelo, _ai("", ("registrar_duracion", {"minutos": 180})),
                          _ai("", ("verificar_horario", {"inicio": "2026-12-05 10:00"}), ("verificar_horario", {"inicio": "2026-12-05 09:00"})),
                          _ai("El sábado podés a las 9."), contexto=con_sabado)
    assert almacen.hechos == [("registrar_duracion", 180)]
    assert [u["resultado"] for u in r.usadas[1:]] == ["El trabajo no entra en el horario de ese día.", "Sirve: sábado 05/12 a las 09:00."]
    r, almacen = _atender(modelo, _ai("", ("registrar_duracion", {"minutos": 600})), _ai("Se lo paso a la administración."))
    assert almacen.hechos == [] and r.resumen  # más de 8 horas: a la administración


# ------------------------------------------------------------------ con la base y el portal


@pytest.fixture
def portal(modelo):
    """La tarea del ascensor de la demo, con el pedido publicado, y su link."""
    vaciar_y_sembrar()
    with postgres.engine().begin() as con:
        con.execute(text("UPDATE planes_mantenimiento SET dias_tolerancia = 30 WHERE consorcio_id = :c"), {"c": PALMERAS})
    revisar_consorcio(PALMERAS, datetime.now(ZONA))
    with postgres.engine().connect() as con:
        tarea, proveedor = con.execute(text("SELECT id, proveedor_id FROM tareas")).one()
    admin = cliente_como("demo-admin-palmeras", PALMERAS)
    html = admin.post(f"/mantenimiento/proveedores/{proveedor}/link", data={"csrf": admin.csrf}).text
    return tarea, re.search(r'value="http://testserver/proveedor/([^"]+)"', html).group(1)


def _escribir(portal, modelo, mensaje: str, *respuestas):
    tarea, token = portal
    modelo.respuestas += list(respuestas)
    cliente = TestClient(crear_app())
    csrf = re.search(r'name="csrf" value="([^"]+)"', cliente.get(f"/proveedor/{token}/tareas/{tarea}").text).group(1)
    return cliente.post(f"/proveedor/{token}/tareas/{tarea}", data={"mensaje": mensaje, "csrf": csrf}, follow_redirects=False)


def _tarea(portal) -> tuple:
    with postgres.engine().connect() as con:
        return tuple(con.execute(text("SELECT estado, motivo_escalado FROM tareas WHERE id = :t"), {"t": portal[0]}).one())


def test_registrar_cancelacion_vuelve_a_esperar_y_la_segunda_escala(portal, modelo):
    with Session(postgres.engine()) as s:
        libre = horarios_libres(s, PALMERAS, portal[0], datetime.now(ZONA))[0]
    confirmar = ("confirmar_visita", {"inicio": f"{libre:%Y-%m-%d %H:%M}"})
    cancelar = ("registrar_cancelacion", {})
    _escribir(portal, modelo, f"puedo el {libre:%d/%m}", _ai("", confirmar), _ai("Gracias."))
    assert _tarea(portal) == ("confirmada", None)
    _escribir(portal, modelo, "no voy a poder ir", _ai("", cancelar), _ai("Gracias por avisar, ¿qué otro día?"))
    assert _tarea(portal) == ("esperando_proveedor", None)
    _escribir(portal, modelo, f"entonces el {libre:%d/%m}", _ai("", confirmar), _ai("Gracias."))
    _escribir(portal, modelo, "tampoco puedo", _ai("", cancelar), _ai("Gracias por avisar."))
    assert _tarea(portal) == ("escalada", "segunda_cancelacion")


@pytest.mark.parametrize("mensajes, escala", [
    (["¿viste el partido?", "¿y el clima?", "¿qué música te gusta?"], True),
    (["¿viste el partido?", "¿y el clima?", "bueno, ¿qué días hay?", "¿qué música te gusta?"], False),
])
def test_tres_mensajes_seguidos_fuera_de_tema_escalan(portal, modelo, mensajes, escala):
    for mensaje in mensajes:
        if mensaje.startswith("bueno"):  # uno que sí es de la visita: la cuenta vuelve a cero
            _escribir(portal, modelo, mensaje, _ai("Tenés el jueves y el viernes a la mañana."))
        else:
            _escribir(portal, modelo, mensaje, _ai("", ("marcar_fuera_de_tema", {})), _ai("Volvamos a la visita: ¿qué día podés?"))
    assert _tarea(portal) == (("escalada", "fuera_de_tema") if escala else ("esperando_proveedor", None))


def test_un_mensaje_repetido_dentro_de_60_segundos_no_se_procesa_dos_veces(portal, modelo):
    tarea, token = portal
    primero = _escribir(portal, modelo, "¿qué días tenés?", _ai("Tengo el jueves y el viernes."))
    assert primero.status_code == 303 and primero.headers["location"] == f"/proveedor/{token}/tareas/{tarea}#ultimo"
    with postgres.engine().connect() as con:
        eventos = con.execute(text("SELECT count(*) FROM tareas_eventos WHERE tarea_id = :t"), {"t": tarea}).scalar()
    segundo = _escribir(portal, modelo, "¿qué días tenés?")  # sin respuesta guionada: si llamara al modelo, fallaría
    assert segundo.status_code == 303 and len(modelo.recibidos) == 1
    with postgres.engine().connect() as con:
        assert con.execute(text("SELECT count(*) FROM tareas_eventos WHERE tarea_id = :t"), {"t": tarea}).scalar() == eventos


def test_evaluar_con_el_agente_corre_dev_con_el_modelo_simulado_y_escribe_el_json_fake(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evaluar, "DIR_EVALUACIONES", tmp_path)
    assert main(["evaluar-mantenimiento", "--metodo", "agente"]) == 0
    assert "agente en dev" in capsys.readouterr().out
    (archivo,) = tmp_path.iterdir()
    assert archivo.name.endswith("-mantenimiento-agente-dev-fake.json")
    salida = json.loads(archivo.read_text(encoding="utf-8"))
    assert (salida["n"], salida["modelo"], salida["skill_version"]) == (33, "fake", "0.6.3")
    assert salida["tipos"]["proveedor"]["etiqueta"]["n"] == 0  # el agente no clasifica: su etiqueta no se mide
    assert salida["tipos"]["proveedor"]["paso"]["n"] == 21 and salida["tipos"]["proveedor"]["errores_del_modelo"] == 0


def test_con_javascript_el_portal_y_la_administracion_contestan_un_fragmento(portal, modelo):
    tarea, token = portal
    cliente = TestClient(crear_app())
    pagina = cliente.get(f"/proveedor/{token}/tareas/{tarea}").text
    csrf = re.search(r'name="csrf" value="([^"]+)"', pagina).group(1)
    assert 'src="/estaticos/conversacion.js"' in pagina and 'data-conversacion="conversacion"' in pagina
    modelo.respuestas = [_ai("Tengo el jueves y el viernes.")]
    r = cliente.post(f"/proveedor/{token}/tareas/{tarea}", data={"mensaje": "¿qué días tenés?", "csrf": csrf},
                     headers={"X-Fragmento": "1"})  # la página mostraba un mensaje: el pedido
    assert r.status_code == 200 and r.headers["X-Fragmento"] == "1" and "<html" not in r.text
    assert r.text.count('class="conv-mensaje') == 2 and "¿qué días tenés?" in r.text and "Tengo el jueves" in r.text
    r = cliente.post(f"/proveedor/{token}/tareas/{tarea}", data={"mensaje": "", "csrf": csrf}, headers={"X-Fragmento": "3"})
    assert r.status_code == 422 and "Escribí un mensaje." in r.text and r.headers["X-Fragmento"] == "1"
    admin = cliente_como("demo-admin-palmeras", PALMERAS)
    r = admin.post(f"/mantenimiento/tareas/{tarea}/responder", data={"mensaje": "Hola, soy la administración", "csrf": admin.csrf},
                   headers={"X-Fragmento": "3"})
    assert r.status_code == 200 and r.text.count('class="conv-mensaje conv-administracion"') == 1 and "<html" not in r.text


@pytest.mark.parametrize("minutos, sirve", [(120, True), (240, False)])
def test_cambiar_la_duracion_vuelve_a_validar_la_visita_confirmada_sin_tocarla(modelo, minutos, sirve):
    sabado = replace(CONTEXTO.agenda, horario={**CONTEXTO.agenda.horario, 5: (time(9), time(12))})
    con_visita = replace(CONTEXTO, agenda=sabado, visita_confirmada=datetime(2026, 12, 5, 9, tzinfo=ZONA))
    r, almacen = _atender(modelo, _ai("", ("registrar_duracion", {"minutos": minutos})), _ai("Lo vemos."), contexto=con_visita)
    assert almacen.hechos == [("registrar_duracion", minutos)]  # la visita no se cambia sola
    resultado = r.usadas[0]["resultado"]
    if sirve:
        assert resultado.endswith("La visita del sábado 05/12 a las 09:00 sigue sirviendo.")
    else:
        assert "la visita del sábado 05/12 a las 09:00 ya no sirve: El trabajo no entra en el horario de ese día." in resultado


def test_confirmar_la_misma_fecha_ya_confirmada_no_guarda_ni_agrega_la_linea(modelo):
    con_visita = replace(CONTEXTO, visita_confirmada=LIBRE)
    r, almacen = _atender(modelo, _ai("", ("confirmar_visita", {"inicio": "2026-12-10 10:00"})), _ai("Perfecto, nos vemos."),
                          contexto=con_visita)
    assert almacen.hechos == [] and r.guardado is None and r.respuesta == "Perfecto, nos vemos."
    assert r.usadas[0]["resultado"].startswith("Ya estaba confirmada para el jueves 10/12 a las 10:00")


@pytest.mark.parametrize("administracion, guarda", [([(date(2026, 12, 3), "El 23 podrías?")], True),
                                                    ([(date(2026, 12, 3), "¿Podrías otro día?")], False), ([], False)])
def test_una_fecha_posterior_a_la_fecha_limite_se_confirma_solo_si_la_propuso_la_administracion(modelo, administracion, guarda):
    """La fecha límite de `CONTEXTO` es el 18/12. El caso de la demo: la administración propuso el día y el proveedor dio
    la hora. Se confirma directo, sin volver a consultar a la administración."""
    contexto = replace(CONTEXTO, respuestas_de_la_administracion=administracion)
    r, almacen = _atender(modelo, _ai("", ("confirmar_visita", {"inicio": "2026-12-23 14:00"})), _ai("¡Gracias!"),
                          contexto=contexto, mensaje="Sí, a las 14")
    inicio = datetime(2026, 12, 23, 14, tzinfo=ZONA)
    assert almacen.hechos == ([("guardar_fecha", inicio, False)] if guarda else [])
    assert r.resumen is None and r.respuesta.endswith("Visita confirmada: miércoles 23/12 a las 14:00.") == guarda



@pytest.mark.parametrize("texto", [
    "Esa fecha la tiene que aprobar la administración, que te responde por el link.",
    "Le dejé registrado a la administración que querés que te llamen.",
    "Ya le pasé tu consulta a la administración.",
])
def test_si_la_respuesta_promete_a_la_administracion_sin_la_herramienta_el_codigo_se_lo_pasa(modelo, texto):
    r, almacen = _atender(modelo, _ai(texto), mensaje="Recién me desocupo a partir del 11")
    assert (r.respuesta, r.resumen, almacen.hechos) == (texto, "Recién me desocupo a partir del 11", [])
    assert r.usadas[-1]["resultado"] == coordinador.RESULTADO_POR_EL_CODIGO


@pytest.mark.parametrize("texto", ["¿Querés que se lo pase a la administración?", "¿Qué día y a qué hora podés venir?"])
def test_una_pregunta_o_una_respuesta_sin_promesa_no_pasa_a_la_administracion(modelo, texto):
    r, _ = _atender(modelo, _ai(texto))
    assert r.resumen is None and r.usadas == []


def test_cortar_llamada_es_solo_del_telefono(modelo):
    r, _ = _atender(modelo, _ai("", ("cortar_llamada", {})), _ai("¡Chau!"))
    assert not r.cortar and r.usadas[0]["resultado"] == "No existe la herramienta cortar_llamada."
    r, _ = _atender(modelo, _ai("", ("cortar_llamada", {})), _ai("¡Chau!"), contexto=replace(CONTEXTO, canal="telefono"))
    assert r.cortar and r.respuesta == "¡Chau!"



# Una visita de 12 a 13 el viernes 4: con una hora de trabajo, ese día se puede empezar de 9 a 11 y de 13 a 17
OCUPADO = replace(CONTEXTO, agenda=replace(CONTEXTO.agenda, ocupados=[(datetime(2026, 12, 4, 12, tzinfo=ZONA),
                                                                       datetime(2026, 12, 4, 13, tzinfo=ZONA))]))
VIERNES = "viernes 4 de diciembre (2026-12-04): de las 9 a las 11 de la mañana, y de la 1 a las 5 de la tarde"


def test_por_telefono_los_horarios_libres_van_por_dia_en_franjas(modelo):
    telefono = replace(OCUPADO, canal="telefono")
    _atender(modelo, _ai("¿Qué día podés?"), contexto=telefono)
    datos = modelo.recibidos[0][1].content
    miercoles = "miércoles 9 de diciembre (2026-12-09): de las 9 de la mañana a las 5 de la tarde"  # 7 y 8: feriados
    assert f"<horarios_libres>\n{FRANJAS}{VIERNES}\n{miercoles}\n" in datos
    assert "09:00" not in datos.split("<horarios_libres>")[1]
    h = Herramientas(telefono, AlmacenEnMemoria())
    assert h.ver_horarios_libres(desde="2026-12-04", hasta="2026-12-04") == FRANJAS + VIERNES
    assert h.ver_horarios_libres(desde="2026-12-04", hasta="2026-12-04", desde_hora="16:00") == (
        FRANJAS + "viernes 4 de diciembre (2026-12-04): de las 4 a las 5 de la tarde")


def test_en_el_chat_los_horarios_libres_tambien_van_por_dia_en_franjas(modelo):
    _atender(modelo, _ai("¿Qué día podés?"), contexto=OCUPADO)
    assert f"<horarios_libres>\n{FRANJAS}{VIERNES}\n" in modelo.recibidos[0][1].content
    assert Herramientas(OCUPADO, AlmacenEnMemoria()).ver_horarios_libres(desde="2026-12-04", hasta="2026-12-04") == FRANJAS + VIERNES


def test_ver_horarios_libres_de_un_rango_en_una_sola_llamada(modelo):
    """La fecha límite es el viernes 18: del lunes 14 al martes 22, los días hasta el 18 tienen horarios y los posteriores
    van juntos, con el motivo."""
    h = Herramientas(CONTEXTO, AlmacenEnMemoria())
    lineas = h.ver_horarios_libres(desde="2026-12-14", hasta="2026-12-22").splitlines()
    assert lineas[0] == FRANJAS.strip() and [linea.split(" (")[0] for linea in lineas[1:6]] == [
        "lunes 14 de diciembre", "martes 15 de diciembre", "miércoles 16 de diciembre", "jueves 17 de diciembre",
        "viernes 18 de diciembre"]
    assert lineas[6:] == ["Sin horarios libres (sábado 19 de diciembre (2026-12-19), domingo 20 de diciembre (2026-12-20), "
                          "lunes 21 de diciembre (2026-12-21), martes 22 de diciembre (2026-12-22)): "
                          "Es posterior a la fecha límite para la visita."]
    # Sin rango, de mañana a la fecha límite, con los feriados; un rango al revés o muy largo, no
    assert h.ver_horarios_libres().splitlines()[-2:] == [
        "viernes 18 de diciembre (2026-12-18): de las 9 de la mañana a las 5 de la tarde",
        "Sin horarios libres (lunes 7 de diciembre (2026-12-07), martes 8 de diciembre (2026-12-08)): Ese día es feriado."]
    assert h.ver_horarios_libres(desde="2026-12-10", hasta="2026-12-09").startswith("`desde` tiene que ser")
    assert h.ver_horarios_libres(desde="2026-12-04", hasta="2027-01-04") == "Pedí como mucho 31 días por vez."
    assert h.ver_horarios_libres(desde="el lunes") == "Formato inválido: usá AAAA-MM-DD."


def test_una_respuesta_cortada_por_el_tope_de_tokens_no_se_publica(modelo):
    cortada = _ai("¿Tenés algún otro momento entre el jueves 03 y el sábado 05 en el que puedas venir? Si")
    cortada.response_metadata = {"stop_reason": "max_tokens", "normalized_finish_reason": "length"}
    r, _ = _atender(modelo, cortada)
    assert (r.respuesta, r.error) == (coordinador.ESCALADA, True) and r.resumen


def test_el_proveedor_del_mantenimiento_llega_a_cada_llamada_al_modelo(monkeypatch):
    """`invocar_texto` sumó `formato` antes de `proveedor`: pasado por posición, el proveedor caía en `formato` y regía
    LLM_PROVIDER (el pedido salía "[fake] respuesta"). Las falsas tienen la firma de las reales."""
    monkeypatch.setattr(config, "llm_provider", "fake")
    monkeypatch.setattr(config, "mantenimiento_llm_provider", "anthropic")
    monkeypatch.setattr(coordinador, "tope_excedido", lambda: False)
    recibidos = []

    def como(real, salida):
        firma = inspect.signature(real)

        def falsa(*args, **kwargs):
            recibidos.append(firma.bind(*args, **kwargs).arguments.get("proveedor"))
            return salida
        return falsa

    monkeypatch.setattr(coordinador, "invocar_texto", como(llm.invocar_texto, "Hola"))
    monkeypatch.setattr(avisos, "invocar_texto", como(llm.invocar_texto, "Aviso"))
    monkeypatch.setattr(coordinador, "invocar_estructurado",
                        como(llm.invocar_estructurado, InterpretacionCierre(resultado="realizada")))
    coordinador.redactar_pedido(CONTEXTO, Contador())
    avisos.redactar(SimpleNamespace(tipo="Revisión mensual", equipo="Ascensor", consorcio_id="a", id=1), Contador())
    coordinador.interpretar_cierre("Vino y lo hizo")
    assert recibidos == ["anthropic"] * 3
