"""Cálculo de los horarios libres de una tarea (`mantenimiento/agenda.py`), con `ahora` simulado. Datos inventados.

La semana de los tests es la del lunes 12/4/2027, sin feriados. La fixture borra el schema entero: solo corre contra
una base descartable."""
from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from consorcio.almacen import postgres
from consorcio.almacen.postgres import HorarioVisitas, PlanMantenimiento, Tarea
from consorcio.config import config
from consorcio.identidad import Identidad
from consorcio.mantenimiento import agenda
from consorcio.mantenimiento.tareas import ZONA

BASES_DESCARTABLES = {"consorcio_test"}
LUNES, MARTES, MIERCOLES = date(2027, 4, 12), date(2027, 4, 13), date(2027, 4, 14)
NAVIDAD = date(2026, 12, 25)  # viernes
ADMIN = Identidad(usuario_id=1, consorcio_id="a", rol="administracion", unidades=())


@pytest.fixture(autouse=True)
def base():
    """Dos consorcios, cada uno con su proveedor; cada test crea su horario y sus tareas."""
    if make_url(config.postgres_url).database not in BASES_DESCARTABLES:
        pytest.skip("la base configurada no es descartable: este test borra el schema")
    postgres.engine().dispose()
    with postgres.engine().begin() as con:
        con.execute(text("DROP SCHEMA public CASCADE"))
        con.execute(text("CREATE SCHEMA public"))
    postgres.crear_tablas.cache_clear()  # el esquema que verificó ya no existe
    postgres.crear_tablas()
    with postgres.engine().begin() as con:
        con.execute(text("INSERT INTO consorcios (id, nombre, creado_en) VALUES "
                         "('a', 'Edificio A', now()), ('b', 'Edificio B', now())"))
        con.execute(text("INSERT INTO proveedores (id, consorcio_id, nombre, rubro) VALUES "
                         "(1, 'a', 'Prov A', 'x'), (2, 'b', 'Prov B', 'x')"))


def _en(dia: date, hora: int, minuto: int = 0) -> datetime:
    return datetime.combine(dia, time(hora, minuto), ZONA)


AHORA = _en(LUNES, 8)


def _horario(dia: int, desde: int, hasta: int) -> None:
    with Session(postgres.engine()) as s, s.begin():
        s.add(HorarioVisitas(consorcio_id="a", dia_semana=dia, desde=time(desde), hasta=time(hasta)))


def _tarea(vence: date = MARTES, minutos: int = 60, confirmada: datetime | None = None, consorcio: str = "a",
           tolerancia: int = 0) -> int:
    proveedor = {"a": 1, "b": 2}[consorcio]
    with Session(postgres.engine()) as s, s.begin():
        plan = PlanMantenimiento(consorcio_id=consorcio, equipo="Ascensor", tipo="Mensual", frecuencia_meses=1,
                                 proximo_vencimiento=vence, proveedor_id=proveedor, duracion_minutos=minutos,
                                 requiere_acceso=False, dias_tolerancia=tolerancia)
        s.add(plan)
        s.flush()
        tarea = Tarea(consorcio_id=consorcio, plan_id=plan.id, proveedor_id=proveedor, vencimiento=vence,
                      estado="confirmada" if confirmada else "esperando_proveedor", fecha_confirmada=confirmada)
        s.add(tarea)
        s.flush()
        return tarea.id


def _libres(tarea: int, ahora: datetime = AHORA) -> list[datetime]:
    with Session(postgres.engine()) as s:
        return agenda.horarios_libres(s, "a", tarea, ahora)


def _codigo(tarea: int, inicio: datetime, ahora: datetime = AHORA) -> str | None:
    with Session(postgres.engine()) as s:
        motivo = agenda.validar_horario(s, "a", tarea, inicio, ahora)
    if motivo is None:
        return None
    codigo, texto = motivo
    assert texto == agenda.MOTIVOS_HORARIO[codigo]
    return codigo


def test_los_inicios_salen_cada_30_minutos_y_el_ultimo_deja_lugar_a_la_duracion():
    _horario(1, 9, 12)
    esperados = [_en(MARTES, 9), _en(MARTES, 9, 30), _en(MARTES, 10), _en(MARTES, 10, 30)]
    assert _libres(_tarea(minutos=90)) == esperados


def test_un_trabajo_mas_largo_que_el_horario_no_entra_ese_dia():
    _horario(1, 9, 12)
    _horario(2, 9, 14)
    assert _libres(_tarea(vence=MIERCOLES, minutos=240)) == [_en(MIERCOLES, 9), _en(MIERCOLES, 9, 30), _en(MIERCOLES, 10)]


def test_una_visita_confirmada_bloquea_su_horario():
    _horario(1, 9, 12)
    tarea = _tarea()
    _tarea(confirmada=_en(MARTES, 10))
    _tarea(confirmada=_en(MARTES, 9), consorcio="b")  # de otro consorcio: no cuenta
    assert _libres(tarea) == [_en(MARTES, 9), _en(MARTES, 11)]


def test_la_visita_de_la_propia_tarea_no_bloquea():
    _horario(1, 9, 11)
    tarea = _tarea(confirmada=_en(MARTES, 9, 30))
    assert _libres(tarea) == [_en(MARTES, 9), _en(MARTES, 9, 30), _en(MARTES, 10)]


def test_una_tarea_que_ya_no_esta_confirmada_no_bloquea():
    _horario(1, 9, 10)
    otra, tarea = _tarea(confirmada=_en(MARTES, 9)), _tarea()
    with postgres.engine().begin() as con:
        con.execute(text("UPDATE tareas SET estado = 'escalada', motivo_escalado = 'sin_acceso' WHERE id = :t"), {"t": otra})
    assert _libres(tarea) == [_en(MARTES, 9)]


def test_no_se_ofrece_nada_de_hoy_ni_despues_del_vencimiento():
    for dia in range(7):
        _horario(dia, 9, 10)
    assert _libres(_tarea(vence=MIERCOLES)) == [_en(MARTES, 9), _en(MIERCOLES, 9)]
    assert _libres(_tarea(vence=LUNES)) == []


@pytest.mark.parametrize("tolerancia", [0, 3])
def test_la_tolerancia_extiende_la_fecha_limite(tolerancia):
    for dia in range(7):
        _horario(dia, 9, 10)
    tarea = _tarea(vence=MARTES, tolerancia=tolerancia)
    dias = [MARTES + timedelta(days=n) for n in range(tolerancia + 1)]
    assert _libres(tarea) == [_en(dia, 9) for dia in dias]
    assert _codigo(tarea, _en(dias[-1], 9)) is None
    assert _codigo(tarea, _en(dias[-1] + timedelta(days=1), 9)) == "despues_del_vencimiento"


def test_un_feriado_no_se_ofrece():
    _horario(4, 9, 10)
    tarea = _tarea(vence=NAVIDAD)
    ahora = _en(NAVIDAD - timedelta(days=1), 8)
    assert _libres(tarea, ahora) == []
    assert _codigo(tarea, _en(NAVIDAD, 9), ahora) == "feriado"


def test_validar_horario_da_el_codigo_de_cada_caso():
    _horario(1, 9, 12)
    tarea = _tarea(vence=LUNES + timedelta(days=3))
    _tarea(confirmada=_en(MARTES, 11))
    for inicio, esperado in (
        (_en(LUNES, 9), "pasado"),  # hoy
        (_en(LUNES - timedelta(days=6), 9), "pasado"),
        (_en(LUNES + timedelta(days=8), 9), "despues_del_vencimiento"),
        (_en(MARTES, 8, 30), "fuera_de_horario"),
        (_en(MARTES, 11, 30), "fuera_de_horario"),  # no entra la duración
        (_en(MIERCOLES, 9), "fuera_de_horario"),  # un día sin visitas
        (_en(MARTES, 10, 30), "choca_con_visita"),
        (_en(MARTES, 10), None),
        (_en(MARTES, 9, 15), None),  # fuera de la grilla, pero entra
    ):
        assert _codigo(tarea, inicio) == esperado, inicio


def test_todo_lo_que_se_ofrece_es_valido():
    _horario(1, 9, 12)
    tarea = _tarea()
    libres = _libres(tarea)
    assert libres and all(_codigo(tarea, inicio) is None for inicio in libres)


def test_un_dia_que_en_utc_ya_es_el_siguiente_se_calcula_en_hora_de_buenos_aires():
    _horario(1, 22, 23)
    tarea = _tarea()
    inicio = datetime(2027, 4, 14, 1, 0, tzinfo=UTC)  # martes 13 a las 22:00
    assert _libres(tarea) == [inicio] and _codigo(tarea, inicio) is None
    # El lunes a las 22:30 en UTC ya es martes: "mañana" sigue siendo el martes
    assert _libres(tarea, datetime(2027, 4, 13, 1, 30, tzinfo=UTC)) == [inicio]
    otra = _tarea()
    with postgres.engine().begin() as con:  # una visita guardada en UTC bloquea el martes a las 22:00
        con.execute(text("UPDATE tareas SET estado = 'confirmada', fecha_confirmada = :f WHERE id = :t"),
                    {"f": inicio, "t": otra})
    assert _libres(tarea) == [] and _codigo(tarea, inicio) == "choca_con_visita"


def test_una_tarea_vencida_tiene_horarios_en_los_14_dias_siguientes():
    _horario(1, 9, 10)  # los martes
    tarea = _tarea(vence=LUNES - timedelta(days=3))
    assert _libres(tarea) == [_en(MARTES, 9), _en(MARTES + timedelta(days=7), 9)]
    assert _codigo(tarea, _en(MARTES + timedelta(days=7), 9)) is None
    assert _codigo(tarea, _en(MARTES + timedelta(days=14), 9)) == "despues_del_vencimiento"  # 15 días después de hoy
    # El último día del rango cuenta: si hoy es martes, el martes a los 14 días
    ahora = _en(MARTES, 8)
    assert _libres(tarea, ahora) == [_en(MARTES + timedelta(days=7), 9), _en(MARTES + timedelta(days=14), 9)]
    assert _codigo(tarea, _en(MARTES + timedelta(days=14), 9), ahora) is None


def test_el_calendario_marca_cada_casilla():
    _horario(0, 9, 12)
    _horario(1, 9, 12)
    _horario(2, 10, 11)
    _horario(3, 9, 12)
    visita = _tarea(confirmada=_en(MARTES, 10))
    _tarea(confirmada=_en(MARTES, 11), consorcio="b")
    datos = agenda.calendario(ADMIN, LUNES, AHORA)
    assert datos["dias"] == [LUNES + timedelta(days=n) for n in range(7)]
    assert [f"{f['hora']:%H:%M}" for f in datos["filas"]] == ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]
    columnas = list(zip(*[[c["estado"] for c in f["casillas"]] for f in datos["filas"]], strict=True))
    assert set(columnas[0]) == {"pasado"}  # hoy
    assert columnas[1] == ("disponible", "disponible", "visita", "visita", "disponible", "disponible")
    assert columnas[2] == ("fuera_de_horario", "fuera_de_horario", "disponible", "disponible", "fuera_de_horario",
                           "fuera_de_horario")
    assert set(columnas[6]) == {"fuera_de_horario"}  # domingo, sin horario
    casilla = datos["filas"][2]["casillas"][1]["visita"]
    assert (casilla["tarea_id"], casilla["equipo"], casilla["proveedor"]) == (visita, "Ascensor", "Prov A")


def test_el_calendario_marca_un_feriado_con_su_nombre():
    _horario(4, 9, 10)
    lunes = NAVIDAD - timedelta(days=4)
    viernes = agenda.calendario(ADMIN, lunes, _en(lunes, 8))["filas"][0]["casillas"][4]
    assert viernes == {"estado": "feriado", "feriado": "Navidad"}


def test_el_calendario_se_estira_para_mostrar_las_visitas_fuera_del_horario():
    _horario(1, 9, 12)

    def horas() -> tuple[str, str, int]:
        filas = agenda.calendario(ADMIN, LUNES, AHORA)["filas"]
        return f"{filas[0]['hora']:%H:%M}", f"{filas[-1]['hora']:%H:%M}", len(filas)

    _tarea(confirmada=_en(MARTES + timedelta(days=7), 6))  # de otra semana: no estira
    assert horas() == ("09:00", "11:30", 6)
    _tarea(confirmada=_en(MARTES, 7, 15))
    _tarea(confirmada=_en(MIERCOLES, 18, 15))  # hasta las 19:15
    assert horas() == ("07:00", "19:00", 25)
    datos = agenda.calendario(ADMIN, LUNES, AHORA)["filas"]
    assert [f["casillas"][1]["estado"] for f in datos[:4]] == ["visita", "visita", "visita", "fuera_de_horario"]
    assert [f["casillas"][2]["estado"] for f in datos[-4:]] == ["fuera_de_horario", "visita", "visita", "visita"]
    _tarea(confirmada=_en(MIERCOLES, 23, 30))  # termina el jueves a las 0:30
    assert horas() == ("00:00", "23:30", 48)
