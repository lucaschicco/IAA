"""Configuración del mantenimiento desde la web: proveedores y planes. Datos inventados de `sembrar-demo`.

Cada test parte de una base recién sembrada: los dos consorcios tienen los mismos nombres de proveedores y planes,
así que lo que cruza entre consorcios se mira por id."""
from __future__ import annotations

import pytest
from apoyo_web import cliente_como, vaciar_y_sembrar
from sqlalchemy import text

from consorcio.agente.semilla import PALMERAS, ROBLES, sembrar_demo
from consorcio.almacen import postgres

ADMIN, PROP, MULTI, DOS = "demo-admin-palmeras", "demo-prop-palmeras", "demo-multi", "demo-admin-dos"


@pytest.fixture(autouse=True)
def base():
    vaciar_y_sembrar()


def _uno(sql: str, **parametros):
    with postgres.engine().connect() as con:
        return con.execute(text(sql), parametros).scalar()


def _insertar_proveedor(consorcio: str, nombre: str, rubro: str, activo: bool = True) -> int:
    with postgres.engine().begin() as con:
        return con.execute(text("INSERT INTO proveedores (consorcio_id, nombre, rubro, activo) "
                                "VALUES (:c, :n, :r, :a) RETURNING id"), {"c": consorcio, "n": nombre, "r": rubro,
                                                                          "a": activo}).scalar()


def _proveedor(consorcio: str) -> int:
    return _uno("SELECT min(id) FROM proveedores WHERE consorcio_id = :c", c=consorcio)


def _plan(consorcio: str) -> int:
    return _uno("SELECT min(id) FROM planes_mantenimiento WHERE consorcio_id = :c", c=consorcio)


def _unidad(consorcio: str) -> int:
    return _uno("SELECT min(id) FROM unidades_funcionales WHERE consorcio_id = :c", c=consorcio)


def _contar(tabla: str, consorcio: str) -> int:
    return _uno(f"SELECT count(*) FROM {tabla} WHERE consorcio_id = :c", c=consorcio)


def _datos_plan(cliente, **cambios) -> dict:
    datos = {"equipo": "Bombas de agua", "tipo": "Service preventivo", "frecuencia_meses": "3",
             "proximo_vencimiento": "2027-02-01", "proveedor_id": str(_proveedor(PALMERAS)), "duracion_minutos": "45",
             "requiere_acceso": "si", "acceso_lo_da": "encargado", "plazo_coordinacion_dias": "7",
             "plazo_aviso_horas": "48", "plazo_escalado_dias": "3", "dias_tolerancia": "0", "avisar_vecinos": "si", "csrf": cliente.csrf}
    return {**datos, **cambios}


def test_quien_no_administra_el_consorcio_elegido_no_entra():
    for cliente in (cliente_como(PROP, PALMERAS), cliente_como(MULTI, PALMERAS)):  # MULTI administra Robles
        for ruta in ("/mantenimiento/proveedores", "/mantenimiento/planes", "/mantenimiento/planes/nuevo",
                     f"/mantenimiento/proveedores/{_proveedor(PALMERAS)}", f"/mantenimiento/planes/{_plan(PALMERAS)}"):
            assert cliente.get(ruta).status_code == 403
        alta = cliente.post("/mantenimiento/proveedores", data={"nombre": "X", "rubro": "Bombas de agua", "csrf": cliente.csrf})
        plan = cliente.post("/mantenimiento/planes", data=_datos_plan(cliente))
        baja = cliente.post(f"/mantenimiento/proveedores/{_proveedor(PALMERAS)}/activo",
                            data={"activo": "no", "csrf": cliente.csrf})
        assert alta.status_code == plan.status_code == baja.status_code == 403
    assert _contar("proveedores", PALMERAS) == 3 and _contar("planes_mantenimiento", PALMERAS) == 4
    assert 'href="/mantenimiento/tareas"' not in cliente_como(PROP, PALMERAS).get("/documentos").text
    assert 'href="/mantenimiento/tareas"' in cliente_como(ADMIN, PALMERAS).get("/bandeja").text


def test_quien_administra_a_no_ve_ni_edita_lo_de_b():
    admin = cliente_como(ADMIN, PALMERAS)
    proveedor_b, plan_b = _proveedor(ROBLES), _plan(ROBLES)
    assert f"/mantenimiento/proveedores/{proveedor_b}\"" not in admin.get("/mantenimiento/proveedores").text
    assert f"/mantenimiento/planes/{plan_b}\"" not in admin.get("/mantenimiento/planes").text
    assert admin.get(f"/mantenimiento/proveedores/{proveedor_b}").status_code == 404
    assert admin.get(f"/mantenimiento/planes/{plan_b}").status_code == 404
    for ruta, datos in (
        (f"/mantenimiento/proveedores/{proveedor_b}", {"nombre": "Cambiado", "rubro": "Electricidad"}),
        (f"/mantenimiento/proveedores/{proveedor_b}/activo", {"activo": "no"}),
        (f"/mantenimiento/planes/{plan_b}", _datos_plan(admin, equipo="Cambiado")),
        (f"/mantenimiento/planes/{plan_b}/activo", {"activo": "no"}),
    ):
        assert admin.post(ruta, data={**datos, "csrf": admin.csrf}).status_code == 404
    assert _uno("SELECT count(*) FROM proveedores WHERE nombre = 'Cambiado' OR NOT activo") == 0
    assert _uno("SELECT count(*) FROM planes_mantenimiento WHERE equipo = 'Cambiado' OR NOT activo") == 0
    # Ids de B dentro de un plan de A: no se guarda nada
    for cambio in ({"proveedor_id": str(proveedor_b)}, {"unidades": [str(_unidad(ROBLES))]},
                   {"acceso_lo_da": "unidad", "acceso_unidad_id": str(_unidad(ROBLES))}):
        assert admin.post("/mantenimiento/planes", data=_datos_plan(admin, **cambio)).status_code == 422
    assert _contar("planes_mantenimiento", PALMERAS) == 4


def test_quien_administra_a_y_b_ve_los_de_cada_uno():
    for consorcio, otro in ((PALMERAS, ROBLES), (ROBLES, PALMERAS)):
        cliente = cliente_como(DOS, consorcio)
        proveedores, planes = cliente.get("/mantenimiento/proveedores").text, cliente.get("/mantenimiento/planes").text
        assert f"/mantenimiento/proveedores/{_proveedor(consorcio)}\"" in proveedores
        assert f"/mantenimiento/proveedores/{_proveedor(otro)}\"" not in proveedores
        assert f"/mantenimiento/planes/{_plan(consorcio)}\"" in planes
        assert f"/mantenimiento/planes/{_plan(otro)}\"" not in planes


def test_alta_y_edicion_de_proveedor_y_de_plan():
    admin = cliente_como(ADMIN, PALMERAS)
    r = admin.post("/mantenimiento/proveedores", data={"nombre": "Bombas Inventadas", "rubro": "Bombas de agua",
                                                       "habitual": "si", "csrf": admin.csrf}, follow_redirects=False)
    assert r.status_code == 303
    nuevo = _uno("SELECT id FROM proveedores WHERE nombre = 'Bombas Inventadas' AND consorcio_id = :c", c=PALMERAS)
    r = admin.post(f"/mantenimiento/proveedores/{nuevo}", data={"nombre": "Bombas Inventadas SRL", "rubro": "Bombas de agua",
                                                               "contacto": "bombas@demo.test", "csrf": admin.csrf})
    assert r.status_code == 200
    assert _uno("SELECT nombre || '|' || contacto || '|' || habitual FROM proveedores WHERE id = :i", i=nuevo) == \
        "Bombas Inventadas SRL|bombas@demo.test|false"

    unidad = _unidad(PALMERAS)
    r = admin.post("/mantenimiento/planes", data=_datos_plan(admin, proveedor_id=str(nuevo), unidades=[str(unidad)]),
                   follow_redirects=False)
    assert r.status_code == 303
    plan = _uno("SELECT id FROM planes_mantenimiento WHERE equipo = 'Bombas de agua' AND consorcio_id = :c", c=PALMERAS)
    assert _uno("SELECT unidad_id FROM planes_unidades WHERE plan_id = :p", p=plan) == unidad
    r = admin.post(f"/mantenimiento/planes/{plan}", data=_datos_plan(
        admin, proveedor_id=str(nuevo), frecuencia_meses="6", plazo_aviso_horas="24", acceso_lo_da="unidad",
        acceso_unidad_id=str(unidad), dias_tolerancia="4"))
    assert r.status_code == 200
    assert _uno("SELECT frecuencia_meses || '|' || plazo_aviso_horas || '|' || acceso_lo_da || '|' || acceso_unidad_id "
                "|| '|' || dias_tolerancia FROM planes_mantenimiento WHERE id = :p", p=plan) == f"6|24|unidad|{unidad}|4"
    assert _uno("SELECT count(*) FROM planes_unidades WHERE plan_id = :p", p=plan) == 0  # se destildó la unidad
    r = admin.post(f"/mantenimiento/planes/{plan}/activo", data={"activo": "no", "csrf": admin.csrf})
    assert r.status_code == 200 and _uno("SELECT activo FROM planes_mantenimiento WHERE id = :p", p=plan) is False


@pytest.mark.parametrize("cambio, error", [
    ({"proveedor_id": "inactivo"}, "proveedor activo"),
    ({"proveedor_id": "de-otro-consorcio"}, "proveedor activo"),
    ({"unidades": "de-otro-consorcio"}, "unidades afectadas"),
    ({"acceso_lo_da": "unidad", "acceso_unidad_id": "de-otro-consorcio"}, "elegí cuál"),
    ({"frecuencia_meses": "0"}, "frecuencia"),
    ({"duracion_minutos": "0"}, "duración"),
    ({"plazo_coordinacion_dias": "0"}, "plazos"),
    ({"plazo_aviso_horas": "-1"}, "plazos"),
    ({"plazo_escalado_dias": ""}, "plazos"),
    ({"dias_tolerancia": ""}, "tolerancia"),
    ({"dias_tolerancia": "-1"}, "tolerancia"),
    ({"dias_tolerancia": "31"}, "tolerancia"),
    ({"acceso_lo_da": ""}, "quién lo da"),
    ({"acceso_lo_da": "unidad", "acceso_unidad_id": ""}, "elegí cuál"),
])
def test_cada_validacion_rechaza_el_plan_y_conserva_lo_escrito(cambio, error):
    admin = cliente_como(ADMIN, PALMERAS)
    if cambio.get("proveedor_id") == "inactivo":
        cambio = {"proveedor_id": str(_insertar_proveedor(PALMERAS, "Dado de baja", "otro", activo=False))}
    elif cambio.get("proveedor_id") == "de-otro-consorcio":
        cambio = {"proveedor_id": str(_proveedor(ROBLES))}
    elif cambio.get("unidades") == "de-otro-consorcio":
        cambio = {"unidades": [str(_unidad(ROBLES))]}
    elif cambio.get("acceso_unidad_id") == "de-otro-consorcio":
        cambio = {**cambio, "acceso_unidad_id": str(_unidad(ROBLES))}
    r = admin.post("/mantenimiento/planes", data=_datos_plan(admin, **cambio))
    assert r.status_code == 422 and error in r.text and 'class="alerta"' in r.text
    assert '<option value="Bombas de agua" data-rubro="Bombas de agua" selected>' in r.text  # lo elegido vuelve al formulario
    assert _contar("planes_mantenimiento", PALMERAS) == 4


def test_copiar_proveedor_solo_desde_un_consorcio_que_administra():
    solo_en_robles = _insertar_proveedor(ROBLES, "Portones Inventados", "portones")
    dos = cliente_como(DOS, PALMERAS)
    assert f'<option value="{solo_en_robles}">' in dos.get("/mantenimiento/proveedores").text
    r = dos.post("/mantenimiento/proveedores/copiar", data={"proveedor_id": str(solo_en_robles), "csrf": dos.csrf},
                 follow_redirects=False)
    assert r.status_code == 303 and _contar("proveedores", PALMERAS) == 4 and _contar("proveedores", ROBLES) == 4

    admin = cliente_como(ADMIN, PALMERAS)  # no administra Robles
    otro = _insertar_proveedor(ROBLES, "Bombas Inventadas", "bombas")
    assert f'<option value="{otro}">' not in admin.get("/mantenimiento/proveedores").text
    r = admin.post("/mantenimiento/proveedores/copiar", data={"proveedor_id": str(otro), "csrf": admin.csrf})
    assert r.status_code == 404 and _contar("proveedores", PALMERAS) == 4


def test_no_se_copia_un_proveedor_que_ya_esta_aunque_cambien_mayusculas_y_tildes():
    dos = cliente_como(DOS, PALMERAS)
    # En Palmeras ya está "Higiene Inventada (demo)", de "Control de plagas"
    igual = _insertar_proveedor(ROBLES, "HIGIENE INVENTADA (DEMO)", "CONTROL DE PLAGAS")
    r = dos.post("/mantenimiento/proveedores/copiar", data={"proveedor_id": str(igual), "csrf": dos.csrf})
    assert r.status_code == 422 and "no se copió" in r.text and 'class="alerta"' in r.text
    assert _contar("proveedores", PALMERAS) == 3


def test_no_se_da_de_baja_un_proveedor_con_planes_activos():
    admin = cliente_como(ADMIN, PALMERAS)
    ascensores = _uno("SELECT id FROM proveedores WHERE consorcio_id = :c AND rubro = 'Ascensores'", c=PALMERAS)
    r = admin.post(f"/mantenimiento/proveedores/{ascensores}/activo", data={"activo": "no", "csrf": admin.csrf})
    assert r.status_code == 422 and "Ascensor (Revisión mensual)" in r.text
    assert _uno("SELECT activo FROM proveedores WHERE id = :i", i=ascensores) is True
    plan = _uno("SELECT id FROM planes_mantenimiento WHERE proveedor_id = :i", i=ascensores)
    admin.post(f"/mantenimiento/planes/{plan}/activo", data={"activo": "no", "csrf": admin.csrf})
    r = admin.post(f"/mantenimiento/proveedores/{ascensores}/activo", data={"activo": "no", "csrf": admin.csrf})
    assert r.status_code == 200 and _uno("SELECT activo FROM proveedores WHERE id = :i", i=ascensores) is False


def test_un_texto_de_mas_de_200_caracteres_se_rechaza_sin_cortarlo():
    admin = cliente_como(ADMIN, PALMERAS)
    largo = "Proveedor " + "x" * 191
    r = admin.post("/mantenimiento/proveedores", data={"nombre": largo, "rubro": "Bombas de agua", "csrf": admin.csrf})
    assert r.status_code == 422 and "más de 200 caracteres" in r.text and f'value="{largo}"' in r.text
    r = admin.post("/mantenimiento/planes", data=_datos_plan(admin, tipo="Un tipo que no está en la lista"))
    assert r.status_code == 422 and "Elegí el tipo de mantenimiento de la lista." in r.text
    assert _contar("proveedores", PALMERAS) == 3 and _contar("planes_mantenimiento", PALMERAS) == 4


def test_sembrar_dos_veces_no_duplica_proveedores_ni_planes():
    antes = {c: (_contar("proveedores", c), _contar("planes_mantenimiento", c)) for c in (PALMERAS, ROBLES)}
    assert antes == {PALMERAS: (3, 4), ROBLES: (3, 4)}
    sembrar_demo()
    assert {c: (_contar("proveedores", c), _contar("planes_mantenimiento", c)) for c in (PALMERAS, ROBLES)} == antes


@pytest.mark.parametrize("pantalla", ["/mantenimiento/proveedores", "/mantenimiento/planes"])
def test_cambiar_a_un_consorcio_donde_no_administra_va_a_su_inicio(pantalla):
    multi = cliente_como(MULTI, ROBLES)  # administra Robles; en Palmeras es propietaria
    r = multi.post("/consorcios", data={"consorcio_id": PALMERAS, "destino": pantalla, "csrf": multi.csrf},
                   follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/chat"


def test_no_se_activa_un_plan_cuyo_proveedor_esta_dado_de_baja():
    admin = cliente_como(ADMIN, PALMERAS)
    ascensores = _uno("SELECT id FROM proveedores WHERE consorcio_id = :c AND rubro = 'Ascensores'", c=PALMERAS)
    plan = _uno("SELECT id FROM planes_mantenimiento WHERE proveedor_id = :i", i=ascensores)
    admin.post(f"/mantenimiento/planes/{plan}/activo", data={"activo": "no", "csrf": admin.csrf})
    admin.post(f"/mantenimiento/proveedores/{ascensores}/activo", data={"activo": "no", "csrf": admin.csrf})
    r = admin.post(f"/mantenimiento/planes/{plan}/activo", data={"activo": "si", "csrf": admin.csrf})
    assert r.status_code == 422 and "está dado de baja" in r.text and 'class="alerta"' in r.text
    assert _uno("SELECT activo FROM planes_mantenimiento WHERE id = :p", p=plan) is False


def test_un_id_que_no_es_un_numero_da_404():
    admin = cliente_como(ADMIN, PALMERAS)
    assert admin.get("/mantenimiento/planes/abc").status_code == 404
    assert admin.get("/mantenimiento/proveedores/abc").status_code == 404


def test_no_se_da_de_baja_un_proveedor_con_tareas_abiertas():
    admin = cliente_como(ADMIN, PALMERAS)
    ascensores, otro = (_uno("SELECT id FROM proveedores WHERE consorcio_id = :c AND rubro = :r", c=PALMERAS, r=rubro)
                        for rubro in ("Ascensores", "Matafuegos y seguridad contra incendios"))
    with postgres.engine().begin() as con:  # la tarea quedó con el proveedor anterior del mantenimiento
        con.execute(text("INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento) SELECT consorcio_id, id, "
                         "proveedor_id, '2027-01-15' FROM planes_mantenimiento WHERE proveedor_id = :p"), {"p": ascensores})
        con.execute(text("UPDATE planes_mantenimiento SET proveedor_id = :o WHERE proveedor_id = :p"),
                    {"o": otro, "p": ascensores})
    baja = {"activo": "no", "csrf": admin.csrf}
    r = admin.post(f"/mantenimiento/proveedores/{ascensores}/activo", data=baja)
    assert r.status_code == 422 and "Ascensor (Revisión mensual), con vencimiento el 15/01/2027" in r.text
    assert _uno("SELECT activo FROM proveedores WHERE id = :i", i=ascensores) is True
    with postgres.engine().begin() as con:
        con.execute(text("UPDATE tareas SET estado = 'realizada'"))
    r = admin.post(f"/mantenimiento/proveedores/{ascensores}/activo", data=baja)
    assert r.status_code == 200 and _uno("SELECT activo FROM proveedores WHERE id = :i", i=ascensores) is False
