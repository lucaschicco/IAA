"""Tarea diaria del mantenimiento (`revisar`) y cambios de estado, con `ahora` simulado. Datos inventados.

La fixture borra el schema entero: solo corre contra una base descartable."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from consorcio.almacen import postgres
from consorcio.almacen.postgres import PlanMantenimiento, Tarea, TareaEvento
from consorcio.config import config
from consorcio.identidad import Identidad
from consorcio.mantenimiento import revision_diaria
from consorcio.mantenimiento.configuracion import cambiar_activo_plan
from consorcio.mantenimiento.revision_diaria import ZONA, revisar
from consorcio.mantenimiento.tareas import cambiar_estado, sumar_meses

BASES_DESCARTABLES = {"consorcio_test"}
ADMIN = Identidad(usuario_id=1, consorcio_id="a", rol="administracion", unidades=())
VENCE = date(2027, 3, 31)
PROVEEDOR = {"a": 1, "b": 2}


@pytest.fixture(autouse=True)
def base():
    """Dos consorcios, cada uno con su proveedor, y un usuario; cada test crea sus planes."""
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
        con.execute(text("INSERT INTO usuarios (id, sujeto_externo) VALUES (1, 'admin-inventado')"))
        con.execute(text("INSERT INTO proveedores (id, consorcio_id, nombre, rubro) VALUES "
                         "(1, 'a', 'Prov A', 'x'), (2, 'b', 'Prov B', 'x')"))


def _ahora(dia: date, hora: int = 8, minuto: int = 0) -> datetime:
    return datetime.combine(dia, time(hora, minuto), ZONA)


def _plan(vencimiento: date = VENCE, coordinacion: int = 7, frecuencia: int = 1, activo: bool = True,
          consorcio: str = "a") -> int:
    with Session(postgres.engine()) as s, s.begin():
        plan = PlanMantenimiento(consorcio_id=consorcio, equipo="Ascensor", tipo="Mensual", frecuencia_meses=frecuencia,
                                 proximo_vencimiento=vencimiento, proveedor_id=PROVEEDOR[consorcio], duracion_minutos=60,
                                 requiere_acceso=False, plazo_coordinacion_dias=coordinacion, activo=activo)
        s.add(plan)
        s.flush()
        return plan.id


def _tarea() -> Tarea:
    """La única tarea de la base."""
    with Session(postgres.engine()) as s:
        return s.scalars(select(Tarea)).one()


def _eventos(tipo: str) -> list[TareaEvento]:
    with Session(postgres.engine()) as s:
        return list(s.scalars(select(TareaEvento).where(TareaEvento.tipo == tipo).order_by(TareaEvento.id)).all())


def _contar(modelo) -> int:
    with Session(postgres.engine()) as s:
        return s.scalar(select(func.count()).select_from(modelo))


def _proximo(plan_id: int) -> date:
    with Session(postgres.engine()) as s:
        return s.get(PlanMantenimiento, plan_id).proximo_vencimiento


def _pasar_a(estado: str, ahora: datetime, **valores) -> None:
    """Pasa la única tarea a `estado` con el evento fechado en `ahora`, y fija las columnas extra."""
    with Session(postgres.engine()) as s, s.begin():
        tarea_id = s.scalar(select(Tarea.id))
        assert cambiar_estado(s, tarea_id, (s.get(Tarea, tarea_id).estado,), estado, "administracion", ahora=ahora)
        if valores:
            s.execute(update(Tarea).values(**valores))


def test_crea_la_tarea_el_primer_dia_del_plazo_de_coordinacion():
    _plan()  # vence el 31/3, coordinación de 7 días: desde el 24/3
    assert revisar(_ahora(date(2027, 3, 23), 23, 59))["tareas_creadas"] == 0
    ahora = _ahora(date(2027, 3, 24), 0, 0)
    assert revisar(ahora)["tareas_creadas"] == 1
    tarea, evento = _tarea(), _eventos("cambio_estado")[0]
    assert (tarea.estado, tarea.vencimiento) == ("esperando_proveedor", VENCE)  # con el pedido ya publicado
    assert (evento.estado_origen, evento.estado_destino, evento.actor, evento.motivo, evento.creado_en) == (
        None, "pendiente", "sistema", "vencimiento_proximo", ahora)


def test_no_crea_la_tarea_de_un_plan_inactivo_o_con_una_abierta():
    _plan(activo=False)
    abierto = _plan()
    with Session(postgres.engine()) as s, s.begin():  # una tarea abierta de un vencimiento anterior
        s.add(Tarea(consorcio_id="a", plan_id=abierto, proveedor_id=1, vencimiento=date(2027, 2, 28),
                    estado="confirmada"))
    assert revisar(_ahora(date(2027, 3, 24)))["tareas_creadas"] == 0
    assert _contar(Tarea) == 1


def test_recordatorio_a_las_48_h_y_escalado_48_h_despues():
    _plan(coordinacion=30)
    revisar(_ahora(date(2027, 3, 1)))
    inicio = _ahora(date(2027, 3, 1), 10)
    _pasar_a("esperando_proveedor", inicio)
    un_minuto = timedelta(minutes=1)
    dos_dias = timedelta(hours=48)

    assert revisar(inicio + dos_dias - un_minuto)["recordatorios"] == 0
    recordado = inicio + dos_dias
    assert revisar(recordado)["recordatorios"] == 1
    assert _eventos("recordatorio")[0].creado_en == recordado
    assert revisar(recordado + dos_dias - un_minuto)["escalados"] == {}
    assert revisar(recordado + dos_dias)["escalados"] == {"proveedor_sin_respuesta": 1}
    tarea = _tarea()
    assert (tarea.estado, tarea.motivo_escalado) == ("escalada", "proveedor_sin_respuesta")
    evento = _eventos("cambio_estado")[-1]
    assert (evento.motivo, evento.actor) == ("proveedor_sin_respuesta", "sistema")


def test_sin_fecha_confirmada_se_escala_tres_dias_antes_del_vencimiento():
    _plan()
    revisar(_ahora(date(2027, 3, 24)))
    assert revisar(_ahora(date(2027, 3, 27), 23, 59))["escalados"] == {}
    assert revisar(_ahora(date(2027, 3, 28), 0, 0))["escalados"] == {"sin_fecha_confirmada": 1}
    assert _tarea().motivo_escalado == "sin_fecha_confirmada"


def test_sin_reporte_se_escala_al_dia_siguiente_de_la_visita():
    _plan()
    revisar(_ahora(date(2027, 3, 24)))
    _pasar_a("confirmada", _ahora(date(2027, 3, 24), 10), fecha_confirmada=_ahora(date(2027, 3, 26), 15))
    assert revisar(_ahora(date(2027, 3, 26), 23, 59))["escalados"] == {}
    assert revisar(_ahora(date(2027, 3, 27), 0, 0))["escalados"] == {"sin_reporte": 1}
    tarea = _tarea()
    assert (tarea.estado, tarea.motivo_escalado, tarea.sin_reporte) == ("escalada", "sin_reporte", True)


def test_vencimiento_siguiente_se_escala_al_dia_siguiente():
    _plan(vencimiento=date(2027, 1, 31))
    revisar(_ahora(date(2027, 1, 24)))
    # Una confirmada sin fecha: ni el plazo de escalado ni el reporte la tocan antes
    _pasar_a("confirmada", _ahora(date(2027, 1, 24), 10))
    assert revisar(_ahora(date(2027, 2, 28), 23, 59))["escalados"] == {}  # 31/1 más un mes
    assert revisar(_ahora(date(2027, 3, 1), 0, 0))["escalados"] == {"vencimiento_siguiente": 1}


def test_correr_dos_veces_con_el_mismo_ahora_deja_lo_mismo():
    _plan(coordinacion=30)
    revisar(_ahora(date(2027, 3, 1)))
    _pasar_a("esperando_proveedor", _ahora(date(2027, 3, 1), 10))
    for dia in (date(2027, 3, 3), date(2027, 3, 5)):  # el recordatorio y el escalado
        ahora = _ahora(dia, 11)
        revisar(ahora)
        antes = (_contar(Tarea), _contar(TareaEvento), _tarea().estado)
        assert revisar(ahora) == {"tareas_creadas": 0, "pedidos_publicados": 0, "recordatorios": 0, "avisos_publicados": 0,
                                  "escalados": {}, "planes_salteados": [], "tareas_salteadas": [], "consorcios_con_error": []}
        assert (_contar(Tarea), _contar(TareaEvento), _tarea().estado) == antes
    assert _tarea().estado == "escalada"


@pytest.mark.parametrize("fecha, meses, esperado", [
    (date(2027, 3, 15), 1, date(2027, 4, 15)),
    (date(2027, 11, 10), 3, date(2028, 2, 10)),  # cruza el año
    (date(2027, 1, 31), 1, date(2027, 2, 28)),
    (date(2028, 1, 31), 1, date(2028, 2, 29)),  # bisiesto
])
def test_avanzar_el_vencimiento(fecha, meses, esperado):
    assert sumar_meses(fecha, meses) == esperado


def test_desactivar_un_plan_con_tarea_abierta_la_cancela_y_avanza_el_vencimiento():
    plan_id = _plan(vencimiento=date(2027, 1, 31))
    revisar(_ahora(date(2027, 1, 28)))  # crea la tarea y, en la misma corrida, la escala: faltan 3 días
    assert _tarea().estado == "escalada"
    assert cambiar_activo_plan(ADMIN, plan_id, False)
    tarea, evento = _tarea(), _eventos("cambio_estado")[-1]
    assert (tarea.estado, tarea.motivo_escalado) == ("cancelada", None)
    assert (evento.estado_origen, evento.estado_destino, evento.actor, evento.usuario_id, evento.motivo) == (
        "escalada", "cancelada", "administracion", 1, "plan_desactivado")
    assert _proximo(plan_id) == date(2027, 2, 28)


def test_desactivar_un_plan_sin_tarea_abierta_solo_lo_desactiva():
    plan_id = _plan()
    assert cambiar_activo_plan(ADMIN, plan_id, False)
    assert _contar(Tarea) == 0 and _contar(TareaEvento) == 0 and _proximo(plan_id) == VENCE
    with Session(postgres.engine()) as s:
        assert s.get(PlanMantenimiento, plan_id).activo is False


def test_el_cambio_de_estado_no_hace_nada_fuera_del_estado_de_origen():
    _plan()
    revisar(_ahora(date(2027, 3, 24)))
    eventos = _contar(TareaEvento)
    with Session(postgres.engine()) as s, s.begin():
        assert cambiar_estado(s, _tarea().id, ("confirmada",), "fecha_propuesta", "proveedor") is False
    assert _tarea().estado == "esperando_proveedor" and _contar(TareaEvento) == eventos


def test_con_un_reporte_posterior_a_la_confirmacion_no_se_escala_por_sin_reporte():
    _plan()
    revisar(_ahora(date(2027, 3, 24)))
    _pasar_a("confirmada", _ahora(date(2027, 3, 24), 10), fecha_confirmada=_ahora(date(2027, 3, 26), 15))
    with Session(postgres.engine()) as s, s.begin():
        s.add(TareaEvento(consorcio_id="a", tarea_id=s.scalar(select(Tarea.id)), tipo="reporte_visita",
                          actor="administracion", texto="Vinieron", creado_en=_ahora(date(2027, 3, 26), 16)))
    assert revisar(_ahora(date(2027, 3, 27)))["escalados"] == {}
    assert (_tarea().estado, _tarea().sin_reporte) == ("confirmada", False)


def test_un_plan_con_una_tarea_cerrada_del_mismo_vencimiento_se_saltea_y_los_demas_no():
    repetido, sano, de_otro = _plan(), _plan(), _plan(consorcio="b")
    with Session(postgres.engine()) as s, s.begin():
        s.add(Tarea(consorcio_id="a", plan_id=repetido, proveedor_id=1, vencimiento=VENCE, estado="realizada"))
    resumen = revisar(_ahora(date(2027, 3, 24)))
    assert resumen["planes_salteados"] == [{"consorcio": "a", "plan_id": repetido, "plan": "Ascensor (Mensual)"}]
    assert resumen["tareas_creadas"] == 2 and resumen["consorcios_con_error"] == []
    with Session(postgres.engine()) as s:
        nuevas = s.scalars(select(Tarea.plan_id).where(Tarea.estado == "esperando_proveedor").order_by(Tarea.plan_id)).all()
    assert nuevas == [sano, de_otro]


def test_si_falla_un_consorcio_los_otros_se_revisan_igual(monkeypatch):
    _plan(consorcio="a")
    plan_b = _plan(consorcio="b")
    ultimo_paso = revision_diaria._vencimiento_siguiente

    def falla_en_a(s, cid, *resto):  # en el último paso: la tarea de "a" ya se había creado
        if cid == "a":
            raise RuntimeError("falla forzada")
        ultimo_paso(s, cid, *resto)

    monkeypatch.setattr(revision_diaria, "_vencimiento_siguiente", falla_en_a)
    resumen = revisar(_ahora(date(2027, 3, 24)))
    assert resumen["consorcios_con_error"] == ["a"] and resumen["tareas_creadas"] == 1
    assert (_tarea().consorcio_id, _tarea().plan_id) == ("b", plan_b)  # lo de "a" se deshizo


def test_desactivar_un_plan_no_pisa_un_vencimiento_editado_a_mano():
    plan_id = _plan()
    revisar(_ahora(date(2027, 3, 24)))
    editado = date(2027, 5, 10)
    with Session(postgres.engine()) as s, s.begin():
        s.execute(update(PlanMantenimiento).values(proximo_vencimiento=editado))
    assert cambiar_activo_plan(ADMIN, plan_id, False)
    assert _tarea().estado == "cancelada" and _proximo(plan_id) == editado


@pytest.mark.parametrize("estado", ["esperando_proveedor", "confirmada"])
def test_una_tarea_sin_su_evento_se_saltea_y_el_resto_del_consorcio_se_revisa(estado):
    rota, sano = _plan(vencimiento=date(2027, 4, 30)), _plan()
    with Session(postgres.engine()) as s, s.begin():  # como cargada a mano: sin el evento de cambio de estado
        tarea = Tarea(consorcio_id="a", plan_id=rota, proveedor_id=1, vencimiento=date(2027, 4, 30), estado=estado,
                      fecha_confirmada=_ahora(date(2027, 3, 1)))
        s.add(tarea)
        s.flush()
        tarea_id = tarea.id
    resumen = revisar(_ahora(date(2027, 3, 24)))
    assert resumen["tareas_salteadas"] == [{"consorcio": "a", "tarea_id": tarea_id, "tarea": "Ascensor (Mensual)"}]
    assert resumen["tareas_creadas"] == 1 and resumen["consorcios_con_error"] == []
    with Session(postgres.engine()) as s:
        assert s.get(Tarea, tarea_id).estado == estado
        assert s.scalar(select(Tarea.plan_id).where(Tarea.estado == "esperando_proveedor", Tarea.plan_id != rota)) == sano
