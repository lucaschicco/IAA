"""Cierre de la visita, comprobante, cumplimiento del proveedor y vista del consejo. Datos de `sembrar-demo`: la tarea es la
del ascensor de Las Palmeras. El modelo se reemplaza por uno que devuelve lo que se le pide, y el
bucket por uno en memoria."""
from __future__ import annotations

import hashlib
import html
import re
from datetime import date, datetime, timedelta

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from sqlalchemy import text
from sqlalchemy.orm import Session

from consorcio.agente.semilla import PALMERAS, ROBLES
from consorcio.almacen import crudos, postgres
from consorcio.config import config
from consorcio.identidad import resolver_identidad
from consorcio.mantenimiento import (
    agenda,
    cierre,
    consulta_tareas,
    conversacion,
    coordinador,
    integracion,
)
from consorcio.mantenimiento.interpretacion import InterpretacionCierre
from consorcio.mantenimiento.tareas import ZONA, sumar_meses

ADMIN, PABLO, CONSEJO = "demo-admin-palmeras", "demo-prop-palmeras", "demo-consejo"
AHORA = datetime.now(ZONA)
PDF = b"%PDF-1.4 comprobante de prueba"


@pytest.fixture(autouse=True)
def base(monkeypatch):
    vaciar_y_sembrar()
    monkeypatch.setattr(config, "s3_endpoint_url", "")  # sin bucket, salvo donde se simula


class BucketFalso:
    """Lo que usa `crudos` del cliente de S3, en memoria."""

    def __init__(self):
        self.objetos: dict[str, tuple[bytes, str]] = {}

    def head_bucket(self, Bucket):
        pass

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objetos[Key] = (Body, ContentType)

    def get_object(self, Bucket, Key):
        class Cuerpo:
            def read(_):
                return self.objetos[Key][0]
        return {"Body": Cuerpo()}


@pytest.fixture
def bucket(monkeypatch) -> BucketFalso:
    falso = BucketFalso()
    monkeypatch.setattr(config, "s3_endpoint_url", "http://bucket-falso")
    monkeypatch.setattr(crudos, "_cliente", lambda: falso)
    return falso


def _modelo(monkeypatch, resultado: str | None, observacion: str = "") -> None:
    """El modelo propone `resultado`; None: falla."""
    monkeypatch.setattr(config, "mantenimiento_llm_provider", "anthropic")

    def interpretar(texto, contador=None, **_):  # tarea_id y usuario_id van a MLflow (03/12)
        if resultado is None:
            raise RuntimeError("modelo caído")
        return InterpretacionCierre(resultado=resultado, observacion=observacion)

    monkeypatch.setattr(coordinador, "interpretar_cierre", interpretar)


def _sql(sql: str, **parametros):
    with postgres.engine().begin() as con:
        return con.execute(text(sql), parametros)


def _uno(sql: str, **parametros):
    return _sql(sql, **parametros).scalar()


def _admin(consorcio: str = PALMERAS):
    return resolver_identidad(ADMIN if consorcio == PALMERAS else "demo-admin-dos", consorcio)


def _confirmar(tarea: int) -> datetime:
    with Session(postgres.engine()) as s:
        inicio = agenda.horarios_libres(s, PALMERAS, tarea, AHORA)[0]
    conversacion.cargar_fecha(_admin(), tarea, f"{inicio:%Y-%m-%d}", f"{inicio:%H:%M}", AHORA)
    return inicio


def _tarea(consorcio: str = PALMERAS) -> int:
    """La del ascensor, confirmada. Con 30 días de tolerancia siempre hay horarios."""
    plan = _uno("SELECT id FROM planes_mantenimiento WHERE consorcio_id = :c AND equipo = 'Ascensor'", c=consorcio)
    _sql("UPDATE planes_mantenimiento SET dias_tolerancia = 30 WHERE id = :p", p=plan)
    tarea = _uno("INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado) SELECT consorcio_id, id, "
                 "proveedor_id, proximo_vencimiento, 'esperando_proveedor' FROM planes_mantenimiento WHERE id = :p "
                 "RETURNING id", p=plan)
    if consorcio == PALMERAS:
        _confirmar(tarea)
    return tarea


def _paso1(cliente, tarea: int, texto: str = "Vino y quedó todo bien", archivo: bytes | None = None):
    archivos = {"comprobante": ("comprobante.pdf", archivo, "application/pdf")} if archivo is not None else None
    return cliente.post(f"/mantenimiento/tareas/{tarea}/cierre", data={"csrf": cliente.csrf, "texto": texto}, files=archivos)


def _campos(pagina: str) -> dict[str, str]:
    """Los campos del segundo paso: los ocultos y la observación."""
    return {nombre: html.unescape(valor)
            for nombre, valor in re.findall(r'<input type="(?:hidden|text)" name="(\w+)" value="([^"]*)"', pagina)}


def _cerrar(cliente, tarea: int, resultado: str | None = None, archivo: bytes | None = None, texto: str = "Vino y quedó todo bien"):
    """Los dos pasos, como en el navegador. Sin `resultado`, confirma lo que propuso el modelo."""
    pagina = _paso1(cliente, tarea, texto, archivo).text
    campos = _campos(pagina)
    campos["resultado"] = resultado or campos["propuesto_resultado"]
    return cliente.post(f"/mantenimiento/tareas/{tarea}/cierre/confirmar", data=campos, follow_redirects=False)


def _tarea_fila(tarea: int):
    return _sql("SELECT estado, motivo_escalado, fecha_confirmada, sin_comprobante, comprobante_clave FROM tareas "
                "WHERE id = :t", t=tarea).one()


def _ultimo_mensaje(tarea: int) -> str:
    return _uno("SELECT texto FROM tareas_eventos WHERE tarea_id = :t AND tipo = 'mensaje_agente' ORDER BY id DESC LIMIT 1",
                t=tarea)


# ------------------------------------------------------------------ cierre


@pytest.mark.parametrize("resultado, estado, motivo, mensaje", [
    ("realizada", "realizada", None, cierre.GRACIAS),
    ("no_vino", "esperando_proveedor", None, cierre.NO_VINO),
    ("no_pudo_entrar", "escalada", "sin_acceso", None),
    ("parcial", "escalada", "parcial", None),
    ("requiere_seguimiento", "escalada", "requiere_seguimiento", None),
])
def test_cada_resultado_del_cierre_cambia_la_tarea(monkeypatch, resultado, estado, motivo, mensaje):
    tarea = _tarea()
    _modelo(monkeypatch, resultado, "una observación")
    admin = cliente_como(ADMIN, PALMERAS)
    pagina = _paso1(admin, tarea).text
    assert f"Entendimos: <strong>{cierre.RESULTADOS[resultado]}</strong> · una observación" in pagina
    assert _tarea_fila(tarea)[0] == "confirmada"  # el primer paso no toca la tarea
    previo = _ultimo_mensaje(tarea)
    assert _cerrar(admin, tarea).status_code == 303
    fila = _tarea_fila(tarea)
    assert (fila.estado, fila.motivo_escalado) == (estado, motivo)
    assert _ultimo_mensaje(tarea) == (mensaje or previo)  # al proveedor, solo con realizada y no_vino
    if resultado == "no_vino":
        assert fila.fecha_confirmada is None
        assert _uno("SELECT motivo FROM tareas_eventos WHERE tarea_id = :t AND estado_destino = 'esperando_proveedor' "
                    "ORDER BY id DESC LIMIT 1", t=tarea) == "no_vino"
    final = _uno("SELECT final FROM tareas_eventos WHERE tarea_id = :t AND tipo = 'reporte_visita'", t=tarea)
    assert final == {"resultado": resultado, "observacion": "una observación"}


def test_vale_el_resultado_que_corrige_la_administracion(monkeypatch):
    tarea = _tarea()
    _modelo(monkeypatch, "realizada", "cambió el cable")
    _cerrar(cliente_como(ADMIN, PALMERAS), tarea, "requiere_seguimiento")
    assert _tarea_fila(tarea)[:2] == ("escalada", "requiere_seguimiento")
    propuesto, final = _sql("SELECT propuesto, final FROM tareas_eventos WHERE tipo = 'reporte_visita'").one()
    assert (propuesto["resultado"], final["resultado"]) == ("realizada", "requiere_seguimiento")
    assert "Requiere seguimiento" in cliente_como(ADMIN, PALMERAS).get(f"/mantenimiento/tareas/{tarea}").text


def test_la_administracion_edita_la_observacion_que_vera_el_consejo(monkeypatch):
    tarea = _tarea()
    _modelo(monkeypatch, "realizada", "el del 4B no abrió")
    admin = cliente_como(ADMIN, PALMERAS)
    pagina = _paso1(admin, tarea).text
    assert 'name="observacion" value="el del 4B no abrió"' in pagina and "La verá el consejo." in pagina
    campos = {**_campos(pagina), "resultado": "realizada", "observacion": "Una unidad no abrió."}
    assert admin.post(f"/mantenimiento/tareas/{tarea}/cierre/confirmar", data=campos, follow_redirects=False).status_code == 303
    propuesto, final = _sql("SELECT propuesto, final FROM tareas_eventos WHERE tipo = 'reporte_visita'").one()
    assert (propuesto["observacion"], final["observacion"]) == ("el del 4B no abrió", "Una unidad no abrió.")
    pagina_consejo = cliente_como(CONSEJO, PALMERAS).get("/mantenimiento/consejo").text
    assert "Una unidad no abrió." in pagina_consejo and "4B" not in pagina_consejo


def test_con_el_modelo_caido_elige_la_administracion(monkeypatch):
    tarea = _tarea()
    _modelo(monkeypatch, None)
    admin = cliente_como(ADMIN, PALMERAS)
    pagina = _paso1(admin, tarea).text
    assert "no pudimos interpretarlo" in pagina and " selected" not in pagina
    campos = {**_campos(pagina), "resultado": ""}
    rechazo = admin.post(f"/mantenimiento/tareas/{tarea}/cierre/confirmar", data=campos)
    assert rechazo.status_code == 422 and "Elegí cómo salió la visita." in rechazo.text
    admin.post(f"/mantenimiento/tareas/{tarea}/cierre/confirmar", data={**campos, "resultado": "realizada"})
    assert _tarea_fila(tarea)[0] == "realizada"
    assert _uno("SELECT propuesto FROM tareas_eventos WHERE tipo = 'reporte_visita'") is None


def test_realizada_avanza_el_vencimiento_y_no_pisa_uno_editado():
    tarea, otra = _tarea(), _tarea(ROBLES)
    vencimiento = _uno("SELECT vencimiento FROM tareas WHERE id = :t", t=tarea)
    cierre.confirmar(_admin(), tarea, "listo", "realizada", None, "", AHORA)
    assert _uno("SELECT proximo_vencimiento FROM planes_mantenimiento p JOIN tareas t ON t.plan_id = p.id WHERE t.id = :t",
                t=tarea) == sumar_meses(vencimiento, 1)
    editado = date(2031, 1, 15)  # la administración lo editó con la tarea abierta
    _sql("UPDATE planes_mantenimiento SET proximo_vencimiento = :v WHERE id = (SELECT plan_id FROM tareas WHERE id = :t)",
         v=editado, t=otra)
    _sql("UPDATE tareas SET estado = 'escalada', motivo_escalado = 'sin_reporte', sin_reporte = true WHERE id = :t", t=otra)
    cierre.confirmar(_admin(ROBLES), otra, "listo", "realizada", None, "", AHORA)  # se cierra también desde sin_reporte
    assert _uno("SELECT proximo_vencimiento FROM planes_mantenimiento p JOIN tareas t ON t.plan_id = p.id WHERE t.id = :t",
                t=otra) == editado
    assert _sql("SELECT estado, sin_reporte FROM tareas WHERE id = :t", t=otra).one() == ("realizada", False)


def test_cerrar_como_realizada_desde_una_escalada():
    tarea = _tarea()
    cierre.confirmar(_admin(), tarea, "faltó un repuesto", "parcial", None, "", AHORA)
    admin = cliente_como(ADMIN, PALMERAS)
    assert "Cerrar como realizada" in admin.get(f"/mantenimiento/tareas/{tarea}").text
    assert admin.post(f"/mantenimiento/tareas/{tarea}/cerrar", data={"csrf": admin.csrf}, follow_redirects=False).status_code == 303
    assert _tarea_fila(tarea)[:2] == ("realizada", None)
    assert _tarea_fila(tarea).sin_comprobante is True
    assert admin.post(f"/mantenimiento/tareas/{tarea}/cerrar", data={"csrf": admin.csrf}).status_code == 422  # ya no está escalada


# ------------------------------------------------------------------ comprobante


def test_el_comprobante_se_guarda_con_su_clave(bucket):
    tarea = _tarea()
    _cerrar(cliente_como(ADMIN, PALMERAS), tarea, "realizada", PDF)
    clave = f"{PALMERAS}/comprobantes/{hashlib.sha256(PDF).hexdigest()}.pdf"
    assert bucket.objetos == {clave: (PDF, "application/pdf")}
    fila = _tarea_fila(tarea)
    assert (fila.comprobante_clave, fila.sin_comprobante) == (clave, False)
    assert _uno("SELECT count(*) FROM tareas_eventos WHERE tipo = 'comprobante_adjuntado'") == 1


@pytest.mark.parametrize("archivo, mensaje", [
    (b"no es un comprobante", "tiene que ser un PDF, un JPG o un PNG"),
    (b"%PDF-" + b"0" * cierre.MAX_COMPROBANTE, "no puede pesar más de 10 MB"),
])
def test_se_rechaza_un_tipo_o_un_tamano_no_permitido(bucket, archivo, mensaje):
    tarea = _tarea()
    respuesta = _paso1(cliente_como(ADMIN, PALMERAS), tarea, archivo=archivo)
    assert respuesta.status_code == 422 and mensaje in respuesta.text
    assert bucket.objetos == {} and _tarea_fila(tarea)[0] == "confirmada"


def test_sin_bucket_se_cierra_igual_y_queda_sin_comprobante():
    tarea = _tarea()
    admin = cliente_como(ADMIN, PALMERAS)
    assert "No hay dónde guardar comprobantes" in admin.get(f"/mantenimiento/tareas/{tarea}").text
    _cerrar(admin, tarea, "realizada")
    assert _tarea_fila(tarea)[3:] == (True, None)


def test_el_comprobante_se_adjunta_despues_a_una_realizada(bucket):
    tarea = _tarea()
    cierre.confirmar(_admin(), tarea, "listo", "realizada", None, "", AHORA)
    admin = cliente_como(ADMIN, PALMERAS)
    r = admin.post(f"/mantenimiento/tareas/{tarea}/comprobante", data={"csrf": admin.csrf},
                   files={"comprobante": ("foto.png", b"\x89PNG\r\n\x1a\nimagen", "image/png")}, follow_redirects=False)
    assert r.status_code == 303
    assert _tarea_fila(tarea).sin_comprobante is False and _tarea_fila(tarea).comprobante_clave.endswith(".png")


def test_el_comprobante_lo_ven_la_administracion_y_el_consejo_de_ese_consorcio(bucket):
    tarea = _tarea()
    _cerrar(cliente_como(ADMIN, PALMERAS), tarea, "realizada", PDF)
    ruta = f"/mantenimiento/tareas/{tarea}/comprobante"
    for sujeto in (ADMIN, CONSEJO):
        r = cliente_como(sujeto, PALMERAS).get(ruta)
        assert (r.status_code, r.content, r.headers["content-type"]) == (200, PDF, "application/pdf")
    assert cliente_como(PABLO, PALMERAS).get(ruta).status_code == 403
    assert cliente_como("demo-admin-dos", ROBLES).get(ruta).status_code == 404


# ------------------------------------------------------------------ cumplimiento, consejo e integración


def test_el_historial_del_proveedor_cuenta_realizadas_cancelaciones_y_no_se_presento():
    tarea = _tarea()
    with Session(postgres.engine()) as s, s.begin():  # el proveedor cancela la visita confirmada
        conversacion.AlmacenBase(s, s.get(postgres.Tarea, tarea), AHORA).cancelar()
    _confirmar(tarea)
    cierre.confirmar(_admin(), tarea, "no vino nadie", "no_vino", None, "", AHORA)
    inicio = _confirmar(tarea)
    cierre.confirmar(_admin(), tarea, "listo", "realizada", None, "", AHORA)
    proveedor = _uno("SELECT proveedor_id FROM tareas WHERE id = :t", t=tarea)
    assert consulta_tareas.cumplimiento(_admin())[proveedor] == {"realizadas": 1, "cancelaciones": 1, "no_vino": 1,
                                                                 "ultimo": inicio}
    pagina = cliente_como(ADMIN, PALMERAS).get("/mantenimiento/proveedores").text
    assert f"1 realizada · canceló 1 · no se presentó 1 · último servicio: {inicio:%d/%m/%Y}" in pagina
    novedades = [n["que"] for n in integracion.novedades([_admin()], AHORA + timedelta(minutes=1))]
    assert "Visita realizada" in novedades and "El proveedor no se presentó" in novedades


def test_una_visita_cerrada_deja_de_verse_en_las_proximas_y_el_comprobante_es_novedad(bucket):
    tarea = _tarea()
    assert [v["tarea_id"] for v in agenda.proximas_visitas(_admin(), AHORA)] == [tarea]
    _cerrar(cliente_como(ADMIN, PALMERAS), tarea, "realizada", PDF)
    assert agenda.proximas_visitas(_admin(), AHORA) == []
    assert "Comprobante adjuntado" in [n["que"] for n in integracion.novedades([_admin()], AHORA + timedelta(minutes=1))]


def test_el_consejo_ve_su_pantalla_y_un_propietario_no(bucket):
    tarea = _tarea()
    _cerrar(cliente_como(ADMIN, PALMERAS), tarea, "realizada", PDF)
    consejo = cliente_como(CONSEJO, PALMERAS)
    pagina = consejo.get("/mantenimiento/consejo").text
    assert 'href="/mantenimiento/consejo"' in pagina  # el ítem del menú
    for esperado in ("Matafuegos", "Ascensores Inventados (demo)", f"/mantenimiento/tareas/{tarea}/comprobante",
                     "1 realizada · canceló 0"):
        assert esperado in pagina
    assert "<form" not in pagina.split('<main')[1].split("</main>")[0]  # solo para mirar
    pablo = cliente_como(PABLO, PALMERAS)
    assert pablo.get("/mantenimiento/consejo").status_code == 403
    assert 'href="/mantenimiento/consejo"' not in pablo.get("/documentos").text
    assert cliente_como(ADMIN, PALMERAS).get("/mantenimiento/consejo").status_code == 403
