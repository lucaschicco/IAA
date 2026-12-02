"""Avisos de las visitas a los vecinos y al consejo. Datos de `sembrar-demo`: en Las Palmeras, Pablo es propietario de la
UF 3 (2-A) y Marta de la UF 5 (3-A); las dos administradoras no son vecinas. La visita es de la desinfección de los
espacios comunes (90 minutos, el acceso lo da el encargado, avisa a los vecinos). Modelo simulado: el texto sale con la
plantilla, salvo donde se prueba el modelo."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from consorcio.agente.semilla import PALMERAS, ROBLES
from consorcio.almacen import postgres
from consorcio.config import config
from consorcio.identidad import resolver_identidad
from consorcio.mantenimiento import agenda, avisos, conversacion, integracion
from consorcio.mantenimiento.revision_diaria import revisar_consorcio
from consorcio.mantenimiento.tareas import ZONA

ADMIN, PABLO, MARTA, RITA = "demo-admin-palmeras", "demo-prop-palmeras", "demo-multi", "demo-prop-robles"
CONSEJO = "prueba-consejo-palmeras"
AHORA = datetime.now(ZONA)


@pytest.fixture(autouse=True)
def base():
    vaciar_y_sembrar()


def _sql(sql: str, **parametros):
    with postgres.engine().begin() as con:
        return con.execute(text(sql), parametros)


def _uno(sql: str, **parametros):
    return _sql(sql, **parametros).scalar()


def _uf(numero: int, consorcio: str = PALMERAS) -> int:
    return _uno("SELECT id FROM unidades_funcionales WHERE consorcio_id = :c AND uf = :n", c=consorcio, n=numero)


def _sumar_personas() -> None:
    """Un miembro del consejo, y la administradora además propietaria de la UF 4: igual no recibe avisos."""
    consejo = _uno("INSERT INTO usuarios (sujeto_externo, nombre) VALUES (:s, 'Consejo (prueba)') RETURNING id", s=CONSEJO)
    _sql("INSERT INTO membresias (usuario_id, consorcio_id, rol) VALUES (:u, :c, 'consejo')", u=consejo, c=PALMERAS)
    admin = _uno("SELECT id FROM usuarios WHERE sujeto_externo = :s", s=ADMIN)
    _sql("INSERT INTO membresias (usuario_id, consorcio_id, unidad_id, rol) VALUES (:u, :c, :uf, 'propietario')",
         u=admin, c=PALMERAS, uf=_uf(4))


def _tarea(consorcio: str = PALMERAS, unidades: tuple[int, ...] = (), **plan) -> int:
    """La tarea de la desinfección, esperando al proveedor. Vence en 20 días y con 10 de tolerancia."""
    plan_id = _uno("SELECT id FROM planes_mantenimiento WHERE consorcio_id = :c AND equipo = 'Espacios comunes'", c=consorcio)
    valores = {"dias_tolerancia": 10, **plan}
    _sql(f"UPDATE planes_mantenimiento SET {', '.join(f'{k} = :{k}' for k in valores)} WHERE id = :p", p=plan_id, **valores)
    for numero in unidades:
        _sql("INSERT INTO planes_unidades (plan_id, unidad_id, consorcio_id) VALUES (:p, :u, :c)", p=plan_id,
             u=_uf(numero, consorcio), c=consorcio)
    return _uno("INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado) SELECT consorcio_id, id, "
                "proveedor_id, proximo_vencimiento, 'esperando_proveedor' FROM planes_mantenimiento WHERE id = :p RETURNING id",
                p=plan_id)


def _libre(tarea: int, desde: datetime, consorcio: str = PALMERAS) -> datetime:
    with Session(postgres.engine()) as s:
        return next(h for h in agenda.horarios_libres(s, consorcio, tarea, AHORA) if h >= desde)


def _admin(consorcio: str = PALMERAS):
    return resolver_identidad(ADMIN if consorcio == PALMERAS else "demo-admin-dos", consorcio)


def _confirmar(tarea: int, inicio: datetime, ahora: datetime = AHORA, consorcio: str = PALMERAS) -> None:
    """La administración carga la fecha a mano: el mismo camino que una fecha confirmada por el agente."""
    conversacion.cargar_fecha(_admin(consorcio), tarea, f"{inicio:%Y-%m-%d}", f"{inicio:%H:%M}", ahora)


def _avisos(tarea: int) -> list[tuple]:
    return _sql("SELECT tipo, estado FROM avisos WHERE tarea_id = :t ORDER BY id", t=tarea).all()


def _destinatarios(tarea: int) -> set[str]:
    return set(_sql("SELECT u.sujeto_externo FROM avisos_lecturas l JOIN usuarios u ON u.id = l.usuario_id "
                    "JOIN avisos a ON a.id = l.aviso_id WHERE a.tarea_id = :t", t=tarea).scalars())


def _cercana(tarea: int) -> datetime:
    """Un horario a menos de 48 horas: se confirma el día anterior a la visita."""
    return _libre(tarea, AHORA + timedelta(days=3))


# ------------------------------------------------------------------ cuándo nace y a quién llega


@pytest.mark.parametrize("plan, unidades, esperados", [
    ({}, (), {PABLO, MARTA}),
    ({}, (3, 4), {PABLO}),
    ({"avisar_vecinos": False, "avisar_consejo": True}, (), {CONSEJO}),
    ({"avisar_consejo": True}, (), {PABLO, MARTA, CONSEJO}),
])
def test_al_confirmar_la_visita_nace_el_aviso_con_sus_destinatarios(plan, unidades, esperados):
    _sumar_personas()
    tarea = _tarea(unidades=unidades, **plan)
    _confirmar(tarea, _libre(tarea, AHORA + timedelta(days=4)))
    assert _avisos(tarea) == [("visita", "aprobado")]
    assert _destinatarios(tarea) == esperados  # nunca la administración, aunque sea propietaria; nunca otro consorcio
    assert _uno("SELECT count(*) FROM avisos_lecturas WHERE leido_en IS NOT NULL") == 0


def test_sin_destinatarios_en_el_plan_no_nace_ningun_aviso():
    tarea = _tarea(avisar_vecinos=False, avisar_consejo=False)
    _confirmar(tarea, _libre(tarea, AHORA + timedelta(days=4)))
    assert _avisos(tarea) == []


def test_el_bloque_fijo_tiene_dia_horario_y_acceso_aunque_el_modelo_falle(monkeypatch):
    monkeypatch.setattr(config, "mantenimiento_llm_provider", "anthropic")
    nodos = []

    def falla(contador, nodo, *args, **kwargs):
        nodos.append(nodo)
        raise RuntimeError("modelo caído")

    monkeypatch.setattr(avisos, "invocar_texto", falla)
    tarea = _tarea()
    inicio = _libre(tarea, AHORA + timedelta(days=4))
    _confirmar(tarea, inicio)
    texto, bloque = _sql("SELECT texto, bloque FROM avisos WHERE tarea_id = :t", t=tarea).one()
    assert nodos == ["mantenimiento_aviso"]
    assert texto == "Va a venir un proveedor a hacer desinfección trimestral (Espacios comunes). Gracias por tu colaboración."
    fin = inicio + timedelta(minutes=90)
    assert bloque == (f"Trabajo: Desinfección trimestral (Espacios comunes)\nDía: {agenda.DIAS[inicio.weekday()].lower()} "
                      f"{inicio:%d/%m/%Y}\nHorario: de {inicio:%H:%M} a {fin:%H:%M}\nAcceso: lo da el encargado")


@pytest.mark.parametrize("respuesta, usa_el_modelo", [
    ("Se va a desinfectar los espacios comunes. Si tenés mascotas, mantenelas adentro.", True),
    ("Se desinfecta el jueves a las 10.", False),  # un día y una hora que no están en los datos: plantilla
])
def test_el_texto_del_modelo_no_puede_traer_dias_ni_numeros(monkeypatch, respuesta, usa_el_modelo):
    monkeypatch.setattr(config, "mantenimiento_llm_provider", "anthropic")
    monkeypatch.setattr(avisos, "invocar_texto", lambda *args, **kwargs: respuesta)
    tarea = _tarea()
    _confirmar(tarea, _libre(tarea, AHORA + timedelta(days=4)))
    texto = _uno("SELECT texto FROM avisos WHERE tarea_id = :t", t=tarea)
    assert (texto == respuesta) == usa_el_modelo


# ------------------------------------------------------------------ cuándo se publica


def test_se_publica_al_llegar_el_plazo_y_no_antes():
    tarea = _tarea()
    inicio = _libre(tarea, AHORA + timedelta(days=4))
    _confirmar(tarea, inicio)
    assert revisar_consorcio(PALMERAS, inicio - timedelta(hours=48, minutes=1))["avisos_publicados"] == 0
    assert _avisos(tarea) == [("visita", "aprobado")]
    assert revisar_consorcio(PALMERAS, inicio - timedelta(hours=47))["avisos_publicados"] == 1
    assert _avisos(tarea) == [("visita", "publicado")]
    assert revisar_consorcio(PALMERAS, inicio - timedelta(hours=46))["avisos_publicados"] == 0  # no se duplica
    assert _uno("SELECT texto FROM tareas_eventos WHERE tipo = 'aviso_publicado'") == "Aviso publicado a 2 personas"


def test_con_menos_anticipacion_se_publica_al_confirmar():
    tarea = _tarea()
    inicio = _cercana(tarea)
    _confirmar(tarea, inicio, inicio - timedelta(hours=20))
    assert _avisos(tarea) == [("visita", "publicado")]


def test_con_el_interruptor_queda_en_borrador_y_la_administracion_lo_aprueba_editado():
    conversacion.cambiar_aprobar_fechas(_admin(), True)
    tarea = _tarea()
    inicio = _libre(tarea, AHORA + timedelta(days=4))
    _confirmar(tarea, inicio)
    assert _avisos(tarea) == [("visita", "borrador")]
    assert [t["espera"] for t in integracion.para_atender(_admin())] == ["Aprobar aviso"]
    admin = cliente_como(ADMIN, PALMERAS)
    aviso = _uno("SELECT id FROM avisos WHERE tarea_id = :t", t=tarea)
    assert "Aprobar el aviso" in admin.get(f"/mantenimiento/tareas/{tarea}").text
    r = admin.post(f"/mantenimiento/tareas/{tarea}/avisos/{aviso}/aprobar",
                   data={"csrf": admin.csrf, "texto": "Texto editado por la administración."}, follow_redirects=False)
    assert r.status_code == 303
    assert _avisos(tarea) == [("visita", "aprobado")]
    assert integracion.para_atender(_admin()) == []
    revisar_consorcio(PALMERAS, inicio - timedelta(hours=47))
    assert _sql("SELECT estado, texto_final FROM avisos WHERE id = :a", a=aviso).one() == (
        "publicado", "Texto editado por la administración.")
    assert _uno("SELECT estado FROM tareas WHERE id = :t", t=tarea) == "confirmada"


def test_con_el_interruptor_sin_aprobar_a_tiempo_la_tarea_escala():
    conversacion.cambiar_aprobar_fechas(_admin(), True)
    tarea = _tarea()
    inicio = _libre(tarea, AHORA + timedelta(days=4))
    _confirmar(tarea, inicio)
    resumen = revisar_consorcio(PALMERAS, inicio - timedelta(hours=47))
    assert resumen["escalados"]["aviso_sin_aprobar"] == 1  # el ascensor, que crea la revisión, escala por lo suyo
    assert _sql("SELECT estado, motivo_escalado FROM tareas WHERE id = :t", t=tarea).one() == ("escalada", "aviso_sin_aprobar")
    assert _avisos(tarea) == [("visita", "borrador")]  # no se publica
    assert "desinfección" not in cliente_como(PABLO, PALMERAS).get("/avisos").text


# ------------------------------------------------------------------ cambios de la visita


def test_cambiar_la_fecha_de_un_aviso_sin_publicar_lo_actualiza():
    tarea = _tarea()
    primera = _libre(tarea, AHORA + timedelta(days=4))
    segunda = _libre(tarea, primera + timedelta(days=1))
    _confirmar(tarea, primera)
    _confirmar(tarea, segunda)
    assert _avisos(tarea) == [("visita", "aprobado")]
    assert _uno("SELECT inicio FROM avisos WHERE tarea_id = :t", t=tarea) == segunda
    assert f"{segunda:%d/%m/%Y}" in _uno("SELECT bloque FROM avisos WHERE tarea_id = :t", t=tarea)


def test_cambiar_la_fecha_de_un_aviso_publicado_publica_una_reprogramacion():
    tarea = _tarea()
    primera = _cercana(tarea)
    _confirmar(tarea, primera, primera - timedelta(hours=20))
    cliente_como(PABLO, PALMERAS).get("/avisos")  # Pablo ya lo leyó
    segunda = _libre(tarea, primera + timedelta(days=1))
    _confirmar(tarea, segunda, primera - timedelta(hours=19))
    assert _avisos(tarea) == [("visita", "publicado"), ("reprogramacion", "publicado")]
    reprogramacion = _uno("SELECT id FROM avisos WHERE tipo = 'reprogramacion'")
    lecturas = _sql("SELECT u.sujeto_externo, l.leido_en FROM avisos_lecturas l JOIN usuarios u ON u.id = l.usuario_id "
                    "WHERE l.aviso_id = :a", a=reprogramacion).all()
    assert {(sujeto, leido) for sujeto, leido in lecturas} == {(PABLO, None), (MARTA, None)}
    assert "Cambió la fecha de la visita" in cliente_como(PABLO, PALMERAS).get("/avisos").text


def test_cancelar_la_visita_publicada_publica_una_cancelacion_y_la_sin_publicar_se_retira():
    publicada, sin_publicar = _tarea(), _tarea(ROBLES)
    inicio = _cercana(publicada)
    _confirmar(publicada, inicio, inicio - timedelta(hours=20))
    _confirmar(sin_publicar, _libre(sin_publicar, AHORA + timedelta(days=4), ROBLES), consorcio=ROBLES)
    conversacion.cancelar(_admin(), publicada, inicio - timedelta(hours=10))
    conversacion.cancelar(_admin(ROBLES), sin_publicar, AHORA)
    assert _avisos(publicada) == [("visita", "publicado"), ("cancelacion", "publicado")]
    assert _avisos(sin_publicar) == [("visita", "retirado")]
    assert "Se canceló la visita" in cliente_como(PABLO, PALMERAS).get("/avisos").text


def test_la_cancelacion_del_proveedor_tambien_avisa():
    tarea = _tarea()
    inicio = _cercana(tarea)
    _confirmar(tarea, inicio, inicio - timedelta(hours=20))
    with Session(postgres.engine()) as s, s.begin():
        conversacion.AlmacenBase(s, s.get(postgres.Tarea, tarea), inicio - timedelta(hours=10)).cancelar()
    assert _avisos(tarea) == [("visita", "publicado"), ("cancelacion", "publicado")]


# ------------------------------------------------------------------ lo que ven los vecinos


def test_cada_vecino_ve_solo_sus_avisos_y_el_numero_del_menu_baja_al_verlos():
    _sumar_personas()
    tarea = _tarea()
    inicio = _cercana(tarea)
    _confirmar(tarea, inicio, inicio - timedelta(hours=20))
    pablo = cliente_como(PABLO, PALMERAS)
    assert 'title="Avisos"' in (documentos := pablo.get("/documentos").text)
    assert '<span class="aviso-numero">1</span>' in documentos
    pagina = pablo.get("/avisos").text
    assert "desinfección trimestral" in pagina and "Nuevo" in pagina and "Acceso: lo da el encargado" in pagina
    assert '<span class="aviso-numero">' not in pablo.get("/documentos").text
    assert "Nuevo" not in pablo.get("/avisos").text
    for sujeto, consorcio in ((CONSEJO, PALMERAS), (RITA, ROBLES)):  # no es destinatario; otro consorcio
        assert "desinfección" not in cliente_como(sujeto, consorcio).get("/avisos").text
    admin = cliente_como(ADMIN, PALMERAS)
    assert admin.get("/avisos").status_code == 403
    assert 'title="Avisos"' not in admin.get("/documentos").text


def test_el_recuadro_del_chat_muestra_los_avisos_de_los_proximos_7_dias():
    tarea = _tarea(plazo_aviso_horas=1)  # así no sale solo al confirmar
    inicio = _libre(tarea, AHORA)
    _confirmar(tarea, inicio, AHORA)
    pablo = cliente_como(PABLO, PALMERAS)
    assert "Próximas visitas en el edificio" not in pablo.get("/chat").text  # aprobado, todavía sin publicar
    with Session(postgres.engine()) as s, s.begin():
        avisos.publicar(s, s.scalars(select(postgres.Aviso)).one(), AHORA)
    chat = pablo.get("/chat").text
    assert "Próximas visitas en el edificio" in chat and f"Espacios comunes: {inicio:%d/%m a las %H:%M}" in chat
    assert 'href="/avisos"' in chat
    assert pablo.get("/documentos").text.count('<span class="aviso-numero">1</span>') == 1  # el recuadro no lo marca leído


def test_retirar_un_aviso_lo_saca_de_la_vista_de_los_vecinos():
    tarea = _tarea()
    inicio = _cercana(tarea)
    _confirmar(tarea, inicio, inicio - timedelta(hours=20))
    aviso = _uno("SELECT id FROM avisos WHERE tarea_id = :t", t=tarea)
    admin = cliente_como(ADMIN, PALMERAS)
    detalle = admin.get(f"/mantenimiento/tareas/{tarea}").text
    assert "Llegó a 2 personas" in detalle and "lo leyeron 0" in detalle
    r = admin.post(f"/mantenimiento/tareas/{tarea}/avisos/{aviso}/retirar", data={"csrf": admin.csrf}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("#avisos")
    assert _avisos(tarea) == [("visita", "retirado")]
    assert "desinfección" not in cliente_como(PABLO, PALMERAS).get("/avisos").text
    otra = cliente_como("demo-admin-dos", ROBLES)  # un aviso de otro consorcio da 404
    assert otra.post(f"/mantenimiento/tareas/{tarea}/avisos/{aviso}/retirar", data={"csrf": otra.csrf}).status_code == 404


# ------------------------------------------------------------------ panel


def test_el_panel_lista_las_unidades_afectadas_sin_usuario_y_las_novedades():
    tarea = _tarea(unidades=(3, 4))
    inicio = _cercana(tarea)
    _confirmar(tarea, inicio, inicio - timedelta(hours=20))
    admin = _admin()
    sin_usuario = integracion.unidades_sin_usuario([admin], inicio - timedelta(hours=20))
    assert [(u["tarea_id"], u["unidades"]) for u in sin_usuario] == [(tarea, ["2-B"])]  # la UF 3 tiene a Pablo
    novedades = [n["que"] for n in integracion.novedades([admin], inicio)]
    assert "Aviso publicado a 1 persona" in novedades
    todos = _tarea(ROBLES)  # sin unidades elegidas: todas las del consorcio sin usuario
    _confirmar(todos, _libre(todos, AHORA + timedelta(days=2), ROBLES), consorcio=ROBLES)
    assert integracion.unidades_sin_usuario([_admin(ROBLES)], AHORA)[0]["unidades"] == ["1-A", "1-B"]  # Rita es de PB-A
