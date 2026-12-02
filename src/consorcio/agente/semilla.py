"""`consorcio sembrar-demo`: dos edificios de una misma Administración y cinco usuarios inventados para probar
la web sin clave.

Sin modelo, sin bucket y sin `datos/`: todo está escrito acá. Idempotente: `guardar_documento` reemplaza
por consorcio + hash y los usuarios se buscan por `sujeto_externo`. Los importes también son inventados,
y distintos en cada consorcio, para que un cruce entre ellos se note.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    Administracion,
    Consorcio,
    HorarioVisitas,
    Membresia,
    PlanMantenimiento,
    Proveedor,
    UnidadFuncional,
    Usuario,
    asegurar_consorcio,
    crear_tablas,
    engine,
    guardar_documento,
)
from ..ingesta.esquemas import DocumentoExtraido, MetadatosDocumento, Seccion
from ..texto import id_documento

PALMERAS, ROBLES = "demo-palmeras", "demo-robles"
CONSORCIOS = {PALMERAS: "Edificio Las Palmeras (demo)", ROBLES: "Edificio Los Robles (demo)"}
PERIODOS = ("2026-07", "2026-08")
ADMINISTRACION = "Administración Demo"  # agrupa los dos consorcios: una empresa con dos edificios

# Contraseña de los usuarios demo para probar el login real (`WEB_SELECTOR_USUARIOS=false`). El de plataforma no
# la tiene: ve el CRM, que cruza consorcios, y solo entra con el selector de desarrollo.
CONTRASENA_DEMO = "demo-consorcio-2026"

# sujeto_externo, nombre, plataforma, [(consorcio, rol, unidades)]
USUARIOS = [
    ("demo-admin-palmeras", "Ana Administradora (demo)", False, [(PALMERAS, "administracion", ())]),
    ("demo-prop-palmeras", "Pablo Propietario (demo)", False, [(PALMERAS, "propietario", (3,))]),
    ("demo-prop-robles", "Rita Propietaria (demo)", False, [(ROBLES, "propietario", (1,))]),
    ("demo-multi", "Marta Multiconsorcio (demo)", False, [(PALMERAS, "propietario", (5,)), (ROBLES, "administracion", ())]),
    ("demo-admin-dos", "Daniela Administradora (demo)", False, [(PALMERAS, "administracion", ()), (ROBLES, "administracion", ())]),
    ("demo-consejo", "Carlos Consejero (demo)", False, [(PALMERAS, "consejo", ()), (ROBLES, "consejo", ())]),
    ("demo-plataforma", "Equipo de plataforma (demo)", True, []),
]

# Lo que cambia de un edificio a otro
EDIFICIOS = {
    PALMERAS: {
        "mascotas": "Se permite la tenencia de mascotas pequeñas en las unidades, siempre que no molesten a los vecinos "
                    "y circulen con correa por los espacios comunes.",
        "ruidos": "Entre las 22 y las 8 horas no se pueden hacer ruidos molestos ni obras en las unidades.",
        "cocheras": "Cada cochera se usa solo para estacionar y no se puede guardar en ella ningún otro objeto.",
        "acta": "La asamblea aprobó por mayoría pintar el palier de todos los pisos durante el mes de septiembre.",
        "unidades": ["1-A", "1-B", "2-A", "2-B", "3-A"], "base": 100_000.0,
    },
    ROBLES: {
        "mascotas": "Queda prohibida la tenencia de animales en las unidades, salvo los de asistencia, por decisión del "
                    "reglamento de este edificio.",
        "ruidos": "Entre las 23 y las 7 horas no se pueden hacer ruidos molestos ni obras en las unidades.",
        "cocheras": "Las cocheras de cortesía se asignan por sorteo anual entre los propietarios interesados.",
        "acta": "La asamblea aprobó por mayoría cambiar la bomba de agua del edificio durante el mes de octubre.",
        "unidades": ["PB-A", "1-A", "1-B"], "base": 170_000.0,
    },
}


# Mantenimiento preventivo, igual en los dos consorcios: (nombre, rubro, contacto)
# Rubros, equipos y tipos salen de las listas de mantenimiento/configuracion.py
PROVEEDORES = [
    ("Ascensores Inventados (demo)", "Ascensores", "ascensores@demo.test"),
    ("Matafuegos Inventados (demo)", "Matafuegos y seguridad contra incendios", "matafuegos@demo.test"),
    ("Higiene Inventada (demo)", "Control de plagas", "higiene@demo.test"),
]
# equipo, tipo, meses, días hasta el vencimiento (desde el día en que se siembra), proveedor, minutos, avisa a los
# vecinos. El ascensor ya está dentro del plazo de coordinación (7 días)
PLANES = [
    ("Ascensor", "Revisión mensual", 1, 5, "Ascensores Inventados (demo)", 60, True),
    ("Matafuegos", "Control y recarga", 12, 90, "Matafuegos Inventados (demo)", 120, False),
    ("Espacios comunes", "Desinfección y desratización", 3, 20, "Higiene Inventada (demo)", 90, True),
    ("Tanque de agua", "Limpieza y desinfección", 6, 45, "Higiene Inventada (demo)", 240, True),
]
# Los nombres de antes de las listas cerradas (02/12/2026): una base sembrada antes los pasa a los nuevos en vez de
# duplicar los planes
NOMBRES_ANTERIORES = {
    ("Ascensor", "Mantenimiento mensual"): ("Ascensor", "Revisión mensual"),
    ("Matafuegos", "Control y recarga anual"): ("Matafuegos", "Control y recarga"),
    ("Espacios comunes", "Desinfección trimestral"): ("Espacios comunes", "Desinfección y desratización"),
    ("Tanques de agua", "Limpieza semestral"): ("Tanque de agua", "Limpieza y desinfección"),
}
# Horario de visitas: (día, desde, hasta), con 0 el lunes
HORARIO = [(dia, time(9), time(18)) for dia in range(5)] + [(5, time(9), time(12))]


def _secciones(*filas: tuple[str, str, str, int]) -> list[Seccion]:
    return [Seccion(titulo=t, tema=tema, resumen=r, pagina_inicio=p, pagina_fin=p) for t, tema, r, p in filas]


def _guardar(cid: str, archivo: str, tipo: str, titulo: str, paginas: list[str], secciones: list[Seccion],
             liquidacion: dict | None = None) -> None:
    sha256 = hashlib.sha256(f"{cid}:{archivo}:{paginas}".encode()).hexdigest()
    guardar_documento(
        documento_id=id_documento(cid, sha256[:16]), nombre_archivo=archivo, ruta=f"semilla/{archivo}",
        clasificacion={"metodo": "texto", "confianza": 1.0, "total_paginas": len(paginas), "motivo": "semilla"},
        paginas=[{"numero": i, "texto": t, "metodo": "texto", "confianza": 100.0} for i, t in enumerate(paginas, start=1)],
        doc=DocumentoExtraido(metadatos=MetadatosDocumento(tipo_documento=tipo, titulo=titulo, consorcio=CONSORCIOS[cid],
                                                           resumen=f"{titulo}, inventado para la demo."),
                              secciones=secciones),
        costo={}, llamadas=[], segundos_total=0.0, liquidacion=liquidacion, consorcio_id=cid, sha256=sha256,
    )


def _liquidacion(cid: str, periodo: str, factor: float) -> dict:
    """Importes redondos: cada unidad paga lo mismo y el total sale de la suma."""
    edificio = EDIFICIOS[cid]
    cuota = edificio["base"] * factor
    unidades = edificio["unidades"]
    total = cuota * len(unidades)
    # En la segunda liquidación la última unidad arrastra el mes anterior sin pagar, para que haya algo que cobrar
    deuda = edificio["base"] if factor > 1 else 0.0
    filas = [
        {"uf": i, "piso_depto": depto, "propietario": f"Persona Inventada {i}", "porcentual": round(100 / len(unidades), 2),
         "expensas_ordinarias": cuota, "total_expensa": cuota, "saldo_anterior": deuda if i == len(unidades) else 0.0,
         "a_pagar": cuota + (deuda if i == len(unidades) else 0.0), "pagina": 2}
        for i, depto in enumerate(unidades, start=1)
    ]
    return {
        "periodo": periodo, "primer_vencimiento": f"{periodo}-10", "segundo_vencimiento": f"{periodo}-20",
        "consorcio": CONSORCIOS[cid], "administracion": "Administración Inventada", "total_gastos": total,
        "filas_prorrateo": len(filas), "filas_no_parseadas": 0,
        "rubros": [{"numero": 1, "nombre": "ABONOS", "total": total * 0.6, "porcentaje": 60.0},
                   {"numero": 2, "nombre": "MANTENIMIENTO", "total": total * 0.4, "porcentaje": 40.0}],
        "gastos": [{"rubro": "ABONOS", "proveedor": "LIMPIEZA INVENTADA", "concepto": "Limpieza del edificio",
                    "importe": total * 0.6, "fecha": f"{periodo}-05", "comprobante": "0001", "pagina": 1},
                   {"rubro": "MANTENIMIENTO", "proveedor": "ASCENSORES INVENTADOS", "concepto": "Service de ascensor",
                    "importe": total * 0.4, "fecha": f"{periodo}-12", "comprobante": "0002", "pagina": 1}],
        "unidades": filas,
    }


def _documentos(cid: str) -> None:
    e = EDIFICIOS[cid]
    nombre = CONSORCIOS[cid]
    _guardar(
        cid, "reglamento-demo.pdf", "reglamento_copropiedad", f"Reglamento de {nombre}",
        [f"REGLAMENTO DE {nombre.upper()}. Artículo 1, mascotas. {e['mascotas']} Artículo 2, ruidos. {e['ruidos']}",
         f"Artículo 3, cocheras. {e['cocheras']}"],
        _secciones(("Artículo 1: mascotas", "mascotas", e["mascotas"], 1), ("Artículo 2: ruidos", "ruidos", e["ruidos"], 1),
                   ("Artículo 3: cocheras", "cocheras", e["cocheras"], 2)),
    )
    _guardar(cid, "acta-demo.pdf", "acta_asamblea", f"Acta de asamblea de {nombre}",
             [f"ACTA DE ASAMBLEA ORDINARIA DE {nombre.upper()}. {e['acta']}"],
             _secciones(("Obras aprobadas en asamblea", "obras", e["acta"], 1)))
    for periodo, factor in zip(PERIODOS, (1.0, 1.1), strict=True):
        liq = _liquidacion(cid, periodo, factor)
        _guardar(cid, f"liquidacion-{periodo}-demo.pdf", "liquidacion_expensas", f"Liquidación {periodo} de {nombre}",
                 [f"LIQUIDACIÓN DE EXPENSAS DEL PERÍODO {periodo} DE {nombre.upper()}.", "PRORRATEO POR UNIDAD."],
                 _secciones(("Rubros de la liquidación", "expensas", f"Rubros de gastos del período {periodo}.", 1)), liq)


def _unidades_funcionales(s: Session, cid: str) -> dict[int, int]:
    """Las unidades del edificio, con su número de UF como en la liquidación. Devuelve UF -> id."""
    ids = {}
    for uf, piso_depto in enumerate(EDIFICIOS[cid]["unidades"], start=1):
        piso, _, depto = piso_depto.partition("-")
        unidad = s.scalars(select(UnidadFuncional).where(UnidadFuncional.consorcio_id == cid,
                                                         UnidadFuncional.uf == uf)).first()
        if unidad is None:
            unidad = UnidadFuncional(consorcio_id=cid, uf=uf, piso=piso, depto=depto)
            s.add(unidad)
            s.flush()
        ids[uf] = unidad.id
    return ids


def _asegurar_membresia(s: Session, usuario_id: int, cid: str, rol: str, unidad_id: int | None) -> None:
    existe = s.scalars(select(Membresia).where(
        Membresia.usuario_id == usuario_id, Membresia.consorcio_id == cid, Membresia.rol == rol,
        Membresia.unidad_id.is_(None) if unidad_id is None else Membresia.unidad_id == unidad_id,
    )).first()
    if existe is None:
        s.add(Membresia(usuario_id=usuario_id, consorcio_id=cid, rol=rol, unidad_id=unidad_id))


def _usuarios() -> None:
    from ..auth.seguridad import hashear_contrasena

    hash_demo = hashear_contrasena(CONTRASENA_DEMO)
    with Session(engine()) as s:
        unidades = {cid: _unidades_funcionales(s, cid) for cid in CONSORCIOS}
        for sujeto, nombre, plataforma, membresias in USUARIOS:
            usuario = s.scalars(select(Usuario).where(Usuario.sujeto_externo == sujeto)).first()
            if usuario is None:
                usuario = Usuario(sujeto_externo=sujeto)
                s.add(usuario)
            usuario.nombre, usuario.plataforma = nombre, plataforma
            if not plataforma:
                usuario.email = f"{sujeto}@demo.test"
                usuario.hash_contrasena = hash_demo
            s.flush()
            for cid, rol, ufs in membresias:
                if ufs:
                    for uf in ufs:
                        _asegurar_membresia(s, usuario.id, cid, rol, unidades[cid][uf])
                else:
                    _asegurar_membresia(s, usuario.id, cid, rol, None)
        s.commit()


def _administracion() -> None:
    """Se busca por nombre para que sembrar dos veces no cree otra."""
    with Session(engine()) as s, s.begin():
        adm = s.scalars(select(Administracion).where(Administracion.nombre == ADMINISTRACION)).first()
        if adm is None:
            adm = Administracion(nombre=ADMINISTRACION)
            s.add(adm)
            s.flush()
        for cid in CONSORCIOS:
            s.get(Consorcio, cid).administracion_id = adm.id


def _mantenimiento() -> None:
    """Proveedores, planes y horario de visitas de cada consorcio. El horario se siembra solo si no hay ninguno;
    proveedores y planes se buscan por nombre y por equipo y tipo: sembrar dos veces no
    duplica, y a un plan que ya existe no se le cambia la fecha. Los rubros de los proveedores y los nombres de antes de
    las listas cerradas (`NOMBRES_ANTERIORES`) se pasan a los de las listas. El acceso lo da el encargado.
    "Hoy" es en Buenos Aires, como en el resto del mantenimiento."""
    hoy = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
    with Session(engine()) as s, s.begin():
        for cid in CONSORCIOS:
            ids = {}
            for nombre, rubro, contacto in PROVEEDORES:
                proveedor = s.scalars(select(Proveedor).where(Proveedor.consorcio_id == cid,
                                                              Proveedor.nombre == nombre)).first()
                if proveedor is None:
                    proveedor = Proveedor(consorcio_id=cid, nombre=nombre, rubro=rubro, contacto=contacto, habitual=True)
                    s.add(proveedor)
                    s.flush()
                proveedor.rubro = rubro  # uno sembrado antes de las listas cerradas pasa al de la lista
                ids[nombre] = proveedor.id
            for (equipo, tipo), (nuevo_equipo, nuevo_tipo) in NOMBRES_ANTERIORES.items():
                s.execute(update(PlanMantenimiento).where(
                    PlanMantenimiento.consorcio_id == cid, PlanMantenimiento.equipo == equipo, PlanMantenimiento.tipo == tipo,
                ).values(equipo=nuevo_equipo, tipo=nuevo_tipo))
            for equipo, tipo, meses, dias, proveedor, minutos, vecinos in PLANES:
                existe = s.scalars(select(PlanMantenimiento.id).where(
                    PlanMantenimiento.consorcio_id == cid, PlanMantenimiento.equipo == equipo,
                    PlanMantenimiento.tipo == tipo)).first()
                if existe is None:
                    s.add(PlanMantenimiento(consorcio_id=cid, equipo=equipo, tipo=tipo, frecuencia_meses=meses,
                                            proximo_vencimiento=hoy + timedelta(days=dias), proveedor_id=ids[proveedor],
                                            duracion_minutos=minutos, requiere_acceso=True, acceso_lo_da="encargado",
                                            avisar_vecinos=vecinos))
            if s.scalars(select(HorarioVisitas.id).where(HorarioVisitas.consorcio_id == cid)).first() is None:
                s.add_all(HorarioVisitas(consorcio_id=cid, dia_semana=dia, desde=desde, hasta=hasta)
                          for dia, desde, hasta in HORARIO)


def sembrar_demo() -> dict:
    crear_tablas()
    for cid, nombre in CONSORCIOS.items():
        asegurar_consorcio(cid, nombre)
        _documentos(cid)
    _administracion()
    _usuarios()
    _mantenimiento()
    return {"consorcios": list(CONSORCIOS), "administracion": ADMINISTRACION, "usuarios": [u[0] for u in USUARIOS]}
