"""Arreglos después de la prueba en el navegador: escalar no saca la visita, retomar vuelve a la visita que sigue en pie,
listas cerradas en los formularios, teléfono del proveedor y la siembra con los valores de las listas. Datos de
`sembrar-demo`."""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time, timedelta

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from sqlalchemy import text
from sqlalchemy.orm import Session

from consorcio.agente.semilla import PALMERAS, sembrar_demo
from consorcio.almacen import postgres
from consorcio.identidad import resolver_identidad
from consorcio.mantenimiento import agenda, configuracion, conversacion
from consorcio.mantenimiento.configuracion import DatosInvalidos, telefono_internacional
from consorcio.mantenimiento.coordinador import ContextoCoordinador, Trabajo
from consorcio.mantenimiento.herramientas import AlmacenEnMemoria, Herramientas
from consorcio.mantenimiento.interpretacion import Contexto
from consorcio.mantenimiento.tareas import ZONA

ADMIN = "demo-admin-palmeras"
AHORA = datetime.now(ZONA)
CONTEXTO = ContextoCoordinador(
    consorcio_id="a",
    agenda=Contexto(ahora=datetime(2026, 12, 3, 9, tzinfo=ZONA), limite=date(2026, 12, 18), duracion=timedelta(minutes=60),
                    horario={dia: (time(9), time(18)) for dia in range(5)}),
    trabajo=Trabajo("Ascensor", "Revisión mensual", "Edificio Inventado", acceso_lo_da="encargado"),
)
VISITA = datetime(2026, 12, 10, 10, tzinfo=ZONA)


@pytest.fixture
def base():
    vaciar_y_sembrar()


def _sql(sql: str, **parametros):
    with postgres.engine().begin() as con:
        return con.execute(text(sql), parametros)


def _uno(sql: str, **parametros):
    return _sql(sql, **parametros).scalar()


def _admin():
    return resolver_identidad(ADMIN, PALMERAS)


def _tarea_confirmada() -> tuple[int, datetime]:
    """La del ascensor (avisa a los vecinos), confirmada con menos anticipación que el plazo de aviso: el aviso sale."""
    plan = _uno("SELECT id FROM planes_mantenimiento WHERE consorcio_id = :c AND equipo = 'Ascensor'", c=PALMERAS)
    _sql("UPDATE planes_mantenimiento SET dias_tolerancia = 30, plazo_aviso_horas = 24 * 30 WHERE id = :p", p=plan)
    tarea = _uno("INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado) SELECT consorcio_id, id, "
                 "proveedor_id, proximo_vencimiento, 'esperando_proveedor' FROM planes_mantenimiento WHERE id = :p "
                 "RETURNING id", p=plan)
    with Session(postgres.engine()) as s:
        inicio = agenda.horarios_libres(s, PALMERAS, tarea, AHORA)[0]
    conversacion.cargar_fecha(_admin(), tarea, f"{inicio:%Y-%m-%d}", f"{inicio:%H:%M}", AHORA)
    return tarea, inicio


def _escalar(tarea: int, motivo: str) -> None:
    with Session(postgres.engine()) as s, s.begin():
        conversacion.AlmacenBase(s, s.get(postgres.Tarea, tarea), AHORA).escalar(motivo)


def _estado(tarea: int) -> tuple:
    return _sql("SELECT estado, motivo_escalado, fecha_confirmada FROM tareas WHERE id = :t", t=tarea).one()


def _avisos(tarea: int) -> list[tuple]:
    return _sql("SELECT tipo, estado FROM avisos WHERE tarea_id = :t ORDER BY id", t=tarea).all()


# ------------------------------------------------------------------ escalar no saca la visita


@pytest.mark.parametrize("herramienta, argumentos, previos", [
    ("escalar", {"motivo": "agresivo"}, 0),
    ("marcar_fuera_de_tema", {}, 2),  # el tercero seguido
])
def test_con_una_visita_confirmada_agresivo_y_fuera_de_tema_no_escalan(herramienta, argumentos, previos):
    for visita, escala in ((VISITA, False), (None, True)):
        contexto = replace(CONTEXTO, visita_confirmada=visita, fuera_de_tema_seguidos=previos)
        almacen = AlmacenEnMemoria()
        h = Herramientas(contexto, almacen)
        h.ejecutar(herramienta, argumentos)
        assert (h.motivo is not None, [x[0] for x in almacen.hechos]) == ((True, ["escalar"]) if escala else (False, []))
        assert (h.resumen is None) == escala  # sin escalar, queda como pregunta para la administración


def test_rechazar_con_una_visita_confirmada_si_la_escala(base):
    h = Herramientas(replace(CONTEXTO, visita_confirmada=VISITA), almacen := AlmacenEnMemoria())
    h.ejecutar("escalar", {"motivo": "proveedor_rechaza"})
    assert almacen.hechos == [("escalar", "proveedor_rechaza")]


def test_agresivo_deja_la_visita_en_pie_en_la_base(base):
    tarea, inicio = _tarea_confirmada()
    with Session(postgres.engine()) as s, s.begin():
        contexto = conversacion.contexto_de_tarea(s, s.get(postgres.Tarea, tarea), AHORA)
        h = Herramientas(contexto, conversacion.AlmacenBase(s, s.get(postgres.Tarea, tarea), AHORA))
        h.ejecutar("escalar", {"motivo": "agresivo"})
    assert _estado(tarea)[:2] == ("confirmada", None)
    assert [v["tarea_id"] for v in agenda.proximas_visitas(_admin(), AHORA)] == [tarea]
    assert _avisos(tarea) == [("visita", "publicado")]


def test_rechazar_saca_la_visita_y_avisa_la_cancelacion(base):
    tarea, _ = _tarea_confirmada()
    _escalar(tarea, "proveedor_rechaza")
    assert _estado(tarea) == ("escalada", "proveedor_rechaza", None)
    assert _avisos(tarea) == [("visita", "publicado"), ("cancelacion", "publicado")]


# ------------------------------------------------------------------ retomar


def test_retomar_vuelve_a_la_visita_que_sigue_en_pie_o_a_esperar_al_proveedor(base):
    tarea, inicio = _tarea_confirmada()
    _sql("UPDATE tareas SET estado = 'escalada', motivo_escalado = 'aviso_sin_aprobar' WHERE id = :t", t=tarea)
    conversacion.retomar(_admin(), tarea, "", AHORA)
    assert _estado(tarea) == ("confirmada", None, inicio)
    assert _avisos(tarea) == [("visita", "publicado")]  # la visita sigue con su aviso
    _sql("UPDATE tareas SET estado = 'escalada', motivo_escalado = 'sin_reporte' WHERE id = :t", t=tarea)
    conversacion.retomar(_admin(), tarea, "", inicio + timedelta(days=1))  # la visita ya pasó
    assert _estado(tarea) == ("esperando_proveedor", None, None)


@pytest.mark.parametrize("devolver, estado", [(True, "confirmada"), (False, "escalada")])
def test_responder_con_la_casilla_le_devuelve_la_conversacion_al_asistente(base, devolver, estado):
    tarea, _ = _tarea_confirmada()
    _sql("UPDATE tareas SET estado = 'escalada', motivo_escalado = 'requiere_seguimiento' WHERE id = :t", t=tarea)
    admin = cliente_como(ADMIN, PALMERAS)
    pagina = admin.get(f"/mantenimiento/tareas/{tarea}/panel").text  # la casilla está en el panel lateral
    assert 'name="devolver" value="si" checked' in pagina
    datos = {"csrf": admin.csrf, "mensaje": "Seguimos por acá", **({"devolver": "si"} if devolver else {})}
    r = admin.post(f"/mantenimiento/tareas/{tarea}/responder", data=datos, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, f"/mantenimiento/tareas?tarea={tarea}")  # con el panel abierto
    assert _estado(tarea)[0] == estado


# ------------------------------------------------------------------ listas cerradas y teléfono


def test_el_rubro_tiene_que_ser_de_la_lista_y_un_valor_viejo_se_ve_pero_hay_que_cambiarlo(base):
    admin = cliente_como(ADMIN, PALMERAS)
    r = admin.post("/mantenimiento/proveedores", data={"nombre": "Otro", "rubro": "Jardinería", "csrf": admin.csrf})
    assert r.status_code == 422 and "Elegí el rubro del proveedor de la lista." in r.text
    viejo = _uno("INSERT INTO proveedores (consorcio_id, nombre, rubro) VALUES (:c, 'Viejo', 'jardinería') RETURNING id",
                 c=PALMERAS)
    assert "jardinería" in admin.get("/mantenimiento/proveedores").text
    formulario = admin.get(f"/mantenimiento/proveedores/{viejo}").text
    assert '<option value="" selected disabled>jardinería (ya no está en la lista: elegí otro)</option>' in formulario


def test_los_proveedores_del_rubro_del_equipo_van_primero(base):
    _sql("INSERT INTO proveedores (consorcio_id, nombre, rubro) VALUES (:c, 'AAA Electricidad', 'Electricidad')", c=PALMERAS)
    admin = cliente_como(ADMIN, PALMERAS)
    plan = _uno("SELECT id FROM planes_mantenimiento WHERE consorcio_id = :c AND equipo = 'Matafuegos'", c=PALMERAS)
    pagina = admin.get(f"/mantenimiento/planes/{plan}").text
    nombres = [n for n in ("Matafuegos Inventados", "AAA Electricidad", "Ascensores Inventados") if n in pagina]
    assert sorted(nombres, key=pagina.index)[0] == "Matafuegos Inventados"  # el de su rubro, aunque no sea el primero por nombre
    assert 'data-rubro="Matafuegos y seguridad contra incendios"' in pagina


@pytest.mark.parametrize("escrito, guardado", [
    ("011 15 1234-5678", "+5491112345678"),
    ("+54 9 11 1234-5678", "+5491112345678"),
    ("(0351) 15 512-3456", "+5493515123456"),
    ("011 4123-4567", "+541141234567"),
    ("", None),
])
def test_el_telefono_queda_en_formato_internacional(escrito, guardado):
    assert telefono_internacional(escrito) == guardado


@pytest.mark.parametrize("escrito", ["123", "+1 212 555 0100", "no tengo"])
def test_un_telefono_que_no_es_argentino_se_rechaza(escrito):
    with pytest.raises(DatosInvalidos, match="no es un número argentino válido"):
        telefono_internacional(escrito)


def test_el_telefono_se_guarda_y_se_ve_como_link(base):
    admin = cliente_como(ADMIN, PALMERAS)
    r = admin.post("/mantenimiento/proveedores", data={"nombre": "Con teléfono", "rubro": "Electricidad",
                                                       "telefono": "011 15 1234-5678", "csrf": admin.csrf},
                   follow_redirects=False)
    assert r.status_code == 303
    assert _uno("SELECT telefono FROM proveedores WHERE nombre = 'Con teléfono'") == "+5491112345678"
    assert '<a href="tel:+5491112345678">+54 9 11 1234-5678</a>' in admin.get("/mantenimiento/proveedores").text
    r = admin.post("/mantenimiento/proveedores", data={"nombre": "Mal", "rubro": "Electricidad", "telefono": "123",
                                                       "csrf": admin.csrf})
    assert r.status_code == 422 and "no es un número argentino válido" in r.text


# ------------------------------------------------------------------ siembra


def test_la_siembra_usa_las_listas_avisa_por_el_ascensor_y_renombra_lo_sembrado_antes(base):
    filas = _sql("SELECT equipo, tipo, avisar_vecinos FROM planes_mantenimiento WHERE consorcio_id = :c", c=PALMERAS).all()
    assert all(e in configuracion.EQUIPOS and t in configuracion.TIPOS for e, t, _ in filas)
    assert ("Ascensor", "Revisión mensual", True) in filas
    rubros = _sql("SELECT rubro FROM proveedores WHERE consorcio_id = :c", c=PALMERAS).scalars().all()
    assert set(rubros) <= set(configuracion.RUBROS)
    # una base sembrada antes de las listas: los nombres viejos se pasan a los nuevos, sin duplicar
    _sql("UPDATE planes_mantenimiento SET equipo = 'Tanques de agua', tipo = 'Limpieza semestral' "
         "WHERE consorcio_id = :c AND equipo = 'Tanque de agua'", c=PALMERAS)
    _sql("UPDATE proveedores SET rubro = 'ascensores' WHERE consorcio_id = :c AND nombre LIKE 'Ascensores%'", c=PALMERAS)
    sembrar_demo()
    assert _uno("SELECT count(*) FROM planes_mantenimiento WHERE consorcio_id = :c", c=PALMERAS) == 4
    assert _uno("SELECT count(*) FROM planes_mantenimiento WHERE consorcio_id = :c AND equipo = 'Tanque de agua' "
                "AND tipo = 'Limpieza y desinfección'", c=PALMERAS) == 1
    assert _uno("SELECT rubro FROM proveedores WHERE consorcio_id = :c AND nombre LIKE 'Ascensores%'", c=PALMERAS) == "Ascensores"

