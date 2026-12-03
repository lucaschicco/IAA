"""La fecha límite frena al asistente, no a la administración; el vencimiento siguiente frena a los dos. El caso de la
demo: el ascensor de Palmeras (mensual) vence el lunes 07/12/2026, el proveedor no puede antes, la administración le
propone en el chat el jueves 10 y él acepta. Datos de `sembrar-demo`, con un `ahora` fijo."""
from __future__ import annotations

from datetime import datetime

import pytest
from apoyo_web import vaciar_y_sembrar
from sqlalchemy import text
from sqlalchemy.orm import Session

from consorcio.agente.semilla import PALMERAS
from consorcio.almacen import postgres
from consorcio.identidad import resolver_identidad
from consorcio.mantenimiento import conversacion
from consorcio.mantenimiento.configuracion import DatosInvalidos
from consorcio.mantenimiento.herramientas import AlmacenEnMemoria, Herramientas
from consorcio.mantenimiento.tareas import ZONA, cambiar_estado

AHORA = datetime(2026, 12, 2, 13, tzinfo=ZONA)  # miércoles; la fecha límite es el lunes 07/12
FUERA_DEL_PLAZO = datetime(2026, 12, 10, 14, tzinfo=ZONA)  # jueves


@pytest.fixture
def tarea() -> int:
    vaciar_y_sembrar()
    with postgres.engine().begin() as con:
        plan = con.execute(text("UPDATE planes_mantenimiento SET dias_tolerancia = 0, frecuencia_meses = 1 WHERE consorcio_id = :c "
                                "AND equipo = 'Ascensor' RETURNING id"), {"c": PALMERAS}).scalar()
        return con.execute(text("INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado) "
                                "SELECT consorcio_id, id, proveedor_id, DATE '2026-12-07', 'esperando_proveedor' "
                                "FROM planes_mantenimiento WHERE id = :p RETURNING id"), {"p": plan}).scalar()


def _admin():
    return resolver_identidad("demo-admin-palmeras", PALMERAS)


def _chat(tarea: int, *mensajes: tuple[str, str]) -> None:
    with Session(postgres.engine()) as s, s.begin():
        t = s.get(postgres.Tarea, tarea)
        for tipo, texto in mensajes:
            conversacion._evento(s, t, tipo, "proveedor" if tipo == "pregunta_derivada" else "administracion", texto, AHORA)


def _herramientas(tarea: int) -> Herramientas:
    with Session(postgres.engine()) as s:
        contexto = conversacion.contexto_de_tarea(s, s.get(postgres.Tarea, tarea), AHORA)
    return Herramientas(contexto, AlmacenEnMemoria())


def _confirmar(tarea: int, inicio: str) -> str:
    return _herramientas(tarea).confirmar_visita(inicio)


def _estado(tarea: int) -> tuple:
    with postgres.engine().connect() as con:
        return tuple(con.execute(text("SELECT estado, fecha_confirmada FROM tareas WHERE id = :t"), {"t": tarea}).one())


def test_el_agente_confirma_una_fecha_fuera_del_plazo_si_la_administracion_la_nombro_despues_de_la_derivada(tarea):
    _chat(tarea, ("pregunta_derivada", "No puedo antes del 07/12"), ("mensaje_administracion", "El 10 podrías?"))
    assert _confirmar(tarea, "2026-12-10 14:00") == "Visita confirmada para el jueves 10/12 a las 14:00."
    # Los demás motivos se validan igual
    assert _confirmar(tarea, "2026-12-10 19:00") == "No se guardó. El trabajo no entra en el horario de ese día."
    # Otro día fuera del plazo, que la administración no nombró
    assert _confirmar(tarea, "2026-12-11 14:00") == "No se guardó. Es posterior a la fecha límite para la visita."


def test_el_agente_no_confirma_una_fecha_fuera_del_plazo_si_la_administracion_no_la_propuso(tarea):
    _chat(tarea, ("pregunta_derivada", "No puedo antes del 07/12"), ("mensaje_administracion", "¿Podrías otro día?"))
    assert _confirmar(tarea, "2026-12-10 14:00") == "No se guardó. Es posterior a la fecha límite para la visita."


@pytest.mark.parametrize("mensajes", [
    [("mensaje_administracion", "El 10 podrías?"), ("pregunta_derivada", "No puedo antes del 07/12")],  # antes de la derivada
    [("mensaje_administracion", "El 10 podrías?")],  # sin pregunta derivada
])
def test_cuenta_cualquier_mensaje_de_la_administracion_de_la_conversacion(tarea, mensajes):
    _chat(tarea, *mensajes)
    assert _confirmar(tarea, "2026-12-10 14:00") == "Visita confirmada para el jueves 10/12 a las 14:00."


def test_cargar_fecha_acepta_una_fecha_fuera_del_plazo_y_sigue_rechazando_feriado_y_fuera_de_horario(tarea):
    for fecha, hora, motivo in (("2026-12-08", "10:00", "Ese día es feriado."),
                                ("2026-12-10", "19:00", "El trabajo no entra en el horario de ese día."),
                                ("2026-12-02", "15:00", "Tiene que ser a partir de mañana.")):
        with pytest.raises(DatosInvalidos, match=motivo):
            conversacion.cargar_fecha(_admin(), tarea, fecha, hora, AHORA)
    conversacion.cargar_fecha(_admin(), tarea, "2026-12-10", "14:00", AHORA)
    assert _estado(tarea) == ("confirmada", FUERA_DEL_PLAZO)


def test_aprobar_una_fecha_propuesta_fuera_del_plazo(tarea):
    """Con el interruptor, la que guardó el agente queda propuesta y la aprueba la administración."""
    with postgres.engine().begin() as con:
        con.execute(text("UPDATE tareas SET estado = 'fecha_propuesta', fecha_propuesta = :f WHERE id = :t"),
                    {"f": FUERA_DEL_PLAZO, "t": tarea})
    conversacion.aprobar_fecha(_admin(), tarea, AHORA)
    assert _estado(tarea) == ("confirmada", FUERA_DEL_PLAZO)


def test_el_dia_de_la_semana_tambien_nombra_el_dia(tarea):
    _chat(tarea, ("pregunta_derivada", "No puedo antes del 07/12"), ("mensaje_administracion", "¿El jueves podrías?"))
    assert _confirmar(tarea, "2026-12-10 14:00") == "Visita confirmada para el jueves 10/12 a las 14:00."
    assert _confirmar(tarea, "2026-12-11 14:00") == "No se guardó. Es posterior a la fecha límite para la visita."



@pytest.mark.parametrize("texto", ["¿Puede ser para la próxima semana?", "Y la semana que viene?", "la semana siguiente"])
def test_la_semana_que_viene_nombra_los_dias_de_la_semana_siguiente_al_mensaje(tarea, texto):
    """El mensaje es del miércoles 02/12: la semana siguiente va del lunes 07/12 al domingo 13/12."""
    _chat(tarea, ("pregunta_derivada", "No puedo antes del 07/12"), ("mensaje_administracion", texto))
    assert _confirmar(tarea, "2026-12-10 14:00") == "Visita confirmada para el jueves 10/12 a las 14:00."
    # Dos semanas después, no
    assert _confirmar(tarea, "2026-12-17 14:00") == "No se guardó. Es posterior a la fecha límite para la visita."



def test_el_caso_de_la_demo_la_semana_que_viene_despues_de_pasar_a_la_administracion(tarea):
    """Palmeras, destapación: en la llamada el agente le pasó la consulta a la administración (pregunta derivada), la
    administración contestó "puede ser para la semana que viene" y el proveedor dijo "Ok, para el 11 puedo"."""
    _chat(tarea, ("pregunta_derivada", "No imposible esos días."),
          ("mensaje_administracion", "puede ser para la semana que viene"))
    h = _herramientas(tarea)
    assert h.verificar_horario("2026-12-11 10:00") == "Sirve: viernes 11/12 a las 10:00."
    assert h.confirmar_visita("2026-12-11 10:00") == "Visita confirmada para el viernes 11/12 a las 10:00."



def _escalar_y_retomar(tarea: int) -> None:
    """El agente escaló en la llamada (sin pregunta derivada) y la administración retomó la coordinación."""
    with Session(postgres.engine()) as s, s.begin():
        cambiar_estado(s, tarea, ["esperando_proveedor"], "escalada", "proveedor", motivo="proveedor_rechaza", ahora=AHORA)
        cambiar_estado(s, tarea, ["escalada"], "esperando_proveedor", "administracion", ahora=AHORA)


@pytest.mark.parametrize("despues", [True, False])
def test_cuenta_un_mensaje_de_la_administracion_anterior_o_posterior_al_ultimo_escalado(tarea, despues):
    if despues:
        _escalar_y_retomar(tarea)
    _chat(tarea, ("mensaje_administracion", "puede ser para la semana que viene"))
    if not despues:
        _escalar_y_retomar(tarea)
    assert _confirmar(tarea, "2026-12-11 10:00") == "Visita confirmada para el viernes 11/12 a las 10:00."


def test_un_pase_a_la_administracion_despues_de_la_habilitacion_no_la_anula(tarea):
    """El caso de g02 (guiones): la administración habilitó "la semana que viene", el agente igual le pasó el 11 a la
    administración, y en el mensaje siguiente el 11 tiene que seguir sirviendo."""
    _chat(tarea, ("pregunta_derivada", "No puedo antes del 07/12"),
          ("mensaje_administracion", "puede ser para la semana que viene"),
          ("pregunta_derivada", "Ok, para el 11 puedo"))
    h = _herramientas(tarea)
    assert h.verificar_horario("2026-12-11 10:00") == "Sirve: viernes 11/12 a las 10:00."
    assert h.confirmar_visita("2026-12-11 10:00") == "Visita confirmada para el viernes 11/12 a las 10:00."


def test_ver_horarios_libres_de_dias_posteriores_a_la_fecha_limite(tarea):
    """Cada día del rango: habilitado por la administración, sus horarios; si no, el motivo y no una lista vacía. "La
    próxima semana", escrita el miércoles 2, habilita del lunes 7 al domingo 13."""
    fuera = "Es posterior a la fecha límite para la visita."
    assert _herramientas(tarea).ver_horarios_libres(desde="2026-12-10", hasta="2026-12-10") == (
        f"Sin horarios libres (jueves 10 de diciembre (2026-12-10)): {fuera}")
    _chat(tarea, ("pregunta_derivada", "No puedo antes del 07/12"),
          ("mensaje_administracion", "¿Puede ser para la próxima semana?"))
    lineas = _herramientas(tarea).ver_horarios_libres(desde="2026-12-10", hasta="2026-12-15").splitlines()
    # El domingo 13 no tiene horario de visitas: no aparece
    assert [linea.split(":")[0] for linea in lineas[1:4]] == [
        "jueves 10 de diciembre (2026-12-10)", "viernes 11 de diciembre (2026-12-11)", "sábado 12 de diciembre (2026-12-12)"]
    assert lineas[4:] == [f"Sin horarios libres (lunes 14 de diciembre (2026-12-14), martes 15 de diciembre (2026-12-15)): {fuera}"]


SIGUIENTE = "Es posterior al vencimiento siguiente: corresponde al próximo mantenimiento."


def test_despues_del_vencimiento_siguiente_no_se_puede_ni_para_el_asistente_ni_para_la_administracion(tarea):
    """El siguiente es el 07/01/2027: hasta ese día vale, después es la visita de la próxima tarea."""
    _chat(tarea, ("pregunta_derivada", "No puedo en diciembre"), ("mensaje_administracion", "¿El 8 de enero podrías?"))
    assert _confirmar(tarea, "2027-01-08 10:00") == f"No se guardó. {SIGUIENTE}"
    with pytest.raises(DatosInvalidos, match=SIGUIENTE):
        conversacion.cargar_fecha(_admin(), tarea, "2027-01-08", "10:00", AHORA)
    conversacion.cargar_fecha(_admin(), tarea, "2027-01-07", "10:00", AHORA)
    assert _estado(tarea) == ("confirmada", datetime(2027, 1, 7, 10, tzinfo=ZONA))
