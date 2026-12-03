"""Configuración del mantenimiento: proveedores y planes de la administración.

Como `web/invitaciones.py`: la ruta ya exigió que la identidad administre el consorcio elegido, y acá todo se lee y
se escribe sobre `identidad.consorcio_id`. Un id de otro consorcio se trata igual que uno que no existe. Nada se
borra: proveedores y planes se dan de baja con `activo`.
"""
from __future__ import annotations

from datetime import UTC, date, datetime

import phonenumbers
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    ESTADOS_TAREA_ABIERTA,
    Consorcio,
    Membresia,
    PlanMantenimiento,
    PlanUnidad,
    Proveedor,
    Tarea,
    UnidadFuncional,
    crear_tablas,
    engine,
)
from ..identidad import Identidad
from ..texto import normalizar
from .tareas import MOTIVO_PLAN_DESACTIVADO, avanzar_vencimiento, cambiar_estado

QUIEN_DA_ACCESO = {"encargado": "Encargado", "administracion": "Administración", "unidad": "Una unidad"}

# Listas cerradas de los formularios. Un valor guardado antes que no está en la lista se sigue mostrando, pero al editar
# hay que elegir uno de la lista.
RUBROS = ("Ascensores", "Matafuegos y seguridad contra incendios", "Limpieza de tanques", "Control de plagas",
          "Plomería y destapaciones", "Electricidad", "Bombas de agua", "Portones y cerraduras", "Gas y calderas", "Limpieza",
          "Pintura y albañilería")
EQUIPOS = ("Ascensor", "Tanque de agua", "Bombas de agua", "Matafuegos", "Espacios comunes", "Unidades", "Cocheras y sótano",
           "Terraza", "Portón", "Instalación eléctrica", "Instalación de gas", "Cañerías y desagües", "Caldera")
TIPOS = ("Revisión mensual", "Control y recarga", "Limpieza y desinfección", "Desinfección y desratización",
         "Destapación preventiva", "Inspección técnica", "Service preventivo")
# Al elegir el proveedor de un mantenimiento programado, primero van los del rubro del equipo
RUBRO_DEL_EQUIPO = {
    "Ascensor": "Ascensores", "Tanque de agua": "Limpieza de tanques", "Bombas de agua": "Bombas de agua",
    "Matafuegos": "Matafuegos y seguridad contra incendios", "Espacios comunes": "Control de plagas",
    "Unidades": "Control de plagas", "Cocheras y sótano": "Limpieza", "Terraza": "Pintura y albañilería",
    "Portón": "Portones y cerraduras", "Instalación eléctrica": "Electricidad", "Instalación de gas": "Gas y calderas",
    "Cañerías y desagües": "Plomería y destapaciones", "Caldera": "Gas y calderas",
}
PLAZOS_POR_DEFECTO = {"plazo_coordinacion_dias": 7, "plazo_aviso_horas": 48, "plazo_escalado_dias": 3}
MAX_TEXTO = 200
MAX_TOLERANCIA = 30


class DatosInvalidos(ValueError):
    """Lo que vino del formulario no alcanza para guardar; el mensaje es para mostrarle a la administración."""


def _exigir_largo(datos: dict, campos: tuple[str, ...]) -> None:
    """Un texto largo se rechaza, no se corta: lo que se guarda es lo que se escribió."""
    if any(len(datos.get(campo, "")) > MAX_TEXTO for campo in campos):
        raise DatosInvalidos(f"Los textos no pueden tener más de {MAX_TEXTO} caracteres.")


# ------------------------------------------------------------------ proveedores


def telefono_internacional(texto: str) -> str | None:
    """Un número argentino en formato internacional (+54…, con el 9 de los celulares), o None si vino vacío. Acepta
    cómo se escribe en el país: con 0, con 15, con espacios o guiones."""
    if not texto.strip():
        return None
    try:
        numero = phonenumbers.parse(texto, "AR")
    except phonenumbers.NumberParseException as e:
        raise DatosInvalidos("El teléfono no es un número argentino válido.") from e
    if phonenumbers.region_code_for_number(numero) != "AR" or not phonenumbers.is_valid_number(numero):
        raise DatosInvalidos("El teléfono no es un número argentino válido.")
    return phonenumbers.format_number(numero, phonenumbers.PhoneNumberFormat.E164)


def _telefono_visible(telefono: str | None) -> str:
    if not telefono:
        return ""
    return phonenumbers.format_number(phonenumbers.parse(telefono), phonenumbers.PhoneNumberFormat.INTERNATIONAL)


def _fila_proveedor(p: Proveedor) -> dict:
    return {"id": p.id, "nombre": p.nombre, "rubro": p.rubro, "contacto": p.contacto or "", "habitual": p.habitual,
            "activo": p.activo, "telefono": p.telefono or "", "telefono_visible": _telefono_visible(p.telefono)}


def proveedores(identidad: Identidad) -> list[dict]:
    """Los activos primero, por nombre."""
    crear_tablas()
    with Session(engine()) as s:
        filas = s.scalars(select(Proveedor).where(Proveedor.consorcio_id == identidad.consorcio_id)
                          .order_by(Proveedor.activo.desc(), Proveedor.nombre)).all()
        return [_fila_proveedor(p) for p in filas]


def proveedor(identidad: Identidad, proveedor_id: int) -> dict | None:
    crear_tablas()
    with Session(engine()) as s:
        p = s.scalars(select(Proveedor).where(Proveedor.id == proveedor_id,
                                              Proveedor.consorcio_id == identidad.consorcio_id)).first()
        return _fila_proveedor(p) if p else None


def guardar_proveedor(identidad: Identidad, datos: dict, proveedor_id: int | None = None) -> int | None:
    """Alta (sin `proveedor_id`) o edición. Devuelve el id, o None si el proveedor no es de este consorcio."""
    nombre, rubro = datos.get("nombre", ""), datos.get("rubro", "")
    if not nombre:
        raise DatosInvalidos("Escribí el nombre del proveedor.")
    if rubro not in RUBROS:
        raise DatosInvalidos("Elegí el rubro del proveedor de la lista.")
    _exigir_largo(datos, ("nombre", "contacto"))
    telefono = telefono_internacional(datos.get("telefono", ""))
    crear_tablas()
    with Session(engine()) as s:
        if proveedor_id is None:
            p = Proveedor(consorcio_id=identidad.consorcio_id)
            s.add(p)
        else:
            p = s.scalars(select(Proveedor).where(Proveedor.id == proveedor_id,
                                                  Proveedor.consorcio_id == identidad.consorcio_id)).first()
            if p is None:
                return None
        p.nombre, p.rubro, p.contacto, p.telefono = nombre, rubro, datos.get("contacto") or None, telefono
        p.habitual = bool(datos.get("habitual"))
        s.commit()
        return p.id


def cambiar_activo_proveedor(identidad: Identidad, proveedor_id: int, activo: bool) -> bool:
    """False si el proveedor no es de este consorcio. No se da de baja uno que usa algún plan activo o que
    tiene alguna tarea abierta."""
    crear_tablas()
    with Session(engine()) as s:
        p = s.scalars(select(Proveedor).where(Proveedor.id == proveedor_id,
                                              Proveedor.consorcio_id == identidad.consorcio_id)).first()
        if p is None:
            return False
        if not activo:
            usan = s.execute(select(PlanMantenimiento.equipo, PlanMantenimiento.tipo).where(
                PlanMantenimiento.proveedor_id == p.id, PlanMantenimiento.activo)
                .order_by(PlanMantenimiento.equipo)).all()
            if usan:
                planes_activos = ", ".join(f"{equipo} ({tipo})" for equipo, tipo in usan)
                raise DatosInvalidos(f"No se puede dar de baja a {p.nombre}: lo usan estos mantenimientos programados activos: "
                                     f"{planes_activos}.")
            abiertas = s.execute(
                select(PlanMantenimiento.equipo, PlanMantenimiento.tipo, Tarea.vencimiento)
                .join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
                .where(Tarea.proveedor_id == p.id, Tarea.estado.in_(ESTADOS_TAREA_ABIERTA))
                .order_by(Tarea.vencimiento)).all()
            if abiertas:
                tareas_abiertas = ", ".join(f"{equipo} ({tipo}), con vencimiento el {vence:%d/%m/%Y}"
                                            for equipo, tipo, vence in abiertas)
                raise DatosInvalidos(f"No se puede dar de baja a {p.nombre}: tiene estas tareas abiertas: "
                                     f"{tareas_abiertas}.")
        p.activo = activo
        s.commit()
        return True


def _otros_consorcios_que_administra(s: Session, identidad: Identidad) -> list[str]:
    """Salen de las membresías de la persona, nunca de lo que manda el formulario."""
    return list(s.scalars(select(Membresia.consorcio_id).where(
        Membresia.usuario_id == identidad.usuario_id, Membresia.rol == "administracion", Membresia.activo,
        Membresia.consorcio_id != identidad.consorcio_id,
    )).all())


def proveedores_para_copiar(identidad: Identidad) -> list[dict]:
    """Los proveedores activos de los otros consorcios que esta persona administra, con el nombre del consorcio."""
    crear_tablas()
    with Session(engine()) as s:
        filas = s.execute(
            select(Proveedor, Consorcio.nombre).join(Consorcio, Consorcio.id == Proveedor.consorcio_id)
            .where(Proveedor.consorcio_id.in_(_otros_consorcios_que_administra(s, identidad)), Proveedor.activo)
            .order_by(Consorcio.nombre, Proveedor.nombre)
        ).all()
        return [{**_fila_proveedor(p), "consorcio": nombre} for p, nombre in filas]


def copiar_proveedor(identidad: Identidad, proveedor_id: int) -> int | None:
    """Crea en el consorcio actual una copia de un proveedor activo de otro consorcio que la persona administra.
    None si el proveedor no está entre los que puede copiar. Si acá ya hay uno con el mismo nombre y rubro (sin
    distinguir mayúsculas ni tildes), no se copia."""
    crear_tablas()
    with Session(engine()) as s:
        origen = s.scalars(select(Proveedor).where(
            Proveedor.id == proveedor_id, Proveedor.activo,
            Proveedor.consorcio_id.in_(_otros_consorcios_que_administra(s, identidad)),
        )).first()
        if origen is None:
            return None
        clave = (normalizar(origen.nombre), normalizar(origen.rubro))
        for nombre, rubro in s.execute(select(Proveedor.nombre, Proveedor.rubro)
                                       .where(Proveedor.consorcio_id == identidad.consorcio_id)).all():
            if (normalizar(nombre), normalizar(rubro)) == clave:
                raise DatosInvalidos(f"{origen.nombre} ya está en este consorcio, con el mismo rubro: no se copió.")
        copia = Proveedor(consorcio_id=identidad.consorcio_id, nombre=origen.nombre, rubro=origen.rubro,
                          contacto=origen.contacto, telefono=origen.telefono, habitual=origen.habitual)
        s.add(copia)
        s.commit()
        return copia.id


# ------------------------------------------------------------------ planes


def unidades(identidad: Identidad) -> list[dict]:
    """Las unidades funcionales del consorcio, para elegir las afectadas y quién da el acceso."""
    crear_tablas()
    with Session(engine()) as s:
        filas = s.scalars(select(UnidadFuncional).where(UnidadFuncional.consorcio_id == identidad.consorcio_id)
                          .order_by(UnidadFuncional.id)).all()
        return [{"id": u.id, "nombre": f"{u.piso}-{u.depto}"} for u in filas]


def planes(identidad: Identidad) -> list[dict]:
    crear_tablas()
    with Session(engine()) as s:
        filas = s.execute(
            select(PlanMantenimiento, Proveedor.nombre).join(Proveedor, Proveedor.id == PlanMantenimiento.proveedor_id)
            .where(PlanMantenimiento.consorcio_id == identidad.consorcio_id)
            .order_by(PlanMantenimiento.activo.desc(), PlanMantenimiento.proximo_vencimiento)
        ).all()
        return [{"id": p.id, "equipo": p.equipo, "tipo": p.tipo, "frecuencia_meses": p.frecuencia_meses,
                 "proximo_vencimiento": p.proximo_vencimiento, "proveedor": nombre, "activo": p.activo}
                for p, nombre in filas]


def plan(identidad: Identidad, plan_id: int) -> dict | None:
    """Los valores del plan como los muestra el formulario: todo en texto, como si recién se hubiera escrito."""
    crear_tablas()
    with Session(engine()) as s:
        p = s.scalars(select(PlanMantenimiento).where(PlanMantenimiento.id == plan_id,
                                                      PlanMantenimiento.consorcio_id == identidad.consorcio_id)).first()
        if p is None:
            return None
        afectadas = s.scalars(select(PlanUnidad.unidad_id).where(PlanUnidad.plan_id == p.id)).all()
        return {
            "equipo": p.equipo, "tipo": p.tipo, "frecuencia_meses": str(p.frecuencia_meses),
            "proximo_vencimiento": p.proximo_vencimiento.isoformat(), "proveedor_id": str(p.proveedor_id),
            "duracion_minutos": str(p.duracion_minutos), "requiere_acceso": p.requiere_acceso,
            "acceso_lo_da": p.acceso_lo_da or "", "acceso_unidad_id": str(p.acceso_unidad_id or ""),
            "plazo_coordinacion_dias": str(p.plazo_coordinacion_dias), "plazo_aviso_horas": str(p.plazo_aviso_horas),
            "plazo_escalado_dias": str(p.plazo_escalado_dias), "dias_tolerancia": str(p.dias_tolerancia),
            "avisar_vecinos": p.avisar_vecinos, "avisar_consejo": p.avisar_consejo,
            "unidades": [str(u) for u in afectadas], "activo": p.activo,
        }


def _mayor_que_cero(datos: dict, campo: str, mensaje: str) -> int:
    valor = datos.get(campo, "")
    if not (valor.isascii() and valor.isdecimal()) or not 0 < int(valor) < 2**31:
        raise DatosInvalidos(mensaje)
    return int(valor)


def _id_de(valor: str) -> int | None:
    return int(valor) if valor.isascii() and valor.isdecimal() and 0 < int(valor) < 2**31 else None


def guardar_plan(identidad: Identidad, datos: dict, plan_id: int | None = None) -> int | None:
    """Alta (sin `plan_id`) o edición. `datos` trae el texto del formulario y `unidades` como lista de ids.
    Devuelve el id, o None si el plan no es de este consorcio."""
    cid = identidad.consorcio_id
    equipo, tipo = datos.get("equipo", ""), datos.get("tipo", "")
    if equipo not in EQUIPOS:
        raise DatosInvalidos("Elegí el equipo o sector de la lista.")
    if tipo not in TIPOS:
        raise DatosInvalidos("Elegí el tipo de mantenimiento de la lista.")
    frecuencia = _mayor_que_cero(datos, "frecuencia_meses", "La frecuencia tiene que ser un número de meses mayor que cero.")
    duracion = _mayor_que_cero(datos, "duracion_minutos", "La duración tiene que ser un número de minutos mayor que cero.")
    plazos = {campo: _mayor_que_cero(datos, campo, "Los plazos tienen que ser números mayores que cero.")
              for campo in PLAZOS_POR_DEFECTO}
    tolerancia = datos.get("dias_tolerancia", "")
    if not (tolerancia.isascii() and tolerancia.isdecimal()) or int(tolerancia) > MAX_TOLERANCIA:
        raise DatosInvalidos(f"Los días de tolerancia tienen que ser un número entre 0 y {MAX_TOLERANCIA}.")
    try:
        vencimiento = date.fromisoformat(datos.get("proximo_vencimiento", ""))
    except ValueError as e:
        raise DatosInvalidos("Elegí la fecha del próximo vencimiento.") from e
    requiere_acceso = bool(datos.get("requiere_acceso"))
    acceso_lo_da = datos.get("acceso_lo_da", "") if requiere_acceso else ""
    if requiere_acceso and acceso_lo_da not in QUIEN_DA_ACCESO:
        raise DatosInvalidos("Si requiere acceso, indicá quién lo da.")
    crear_tablas()
    with Session(engine()) as s:
        proveedor_id = _id_de(datos.get("proveedor_id", ""))
        if proveedor_id is None or s.scalars(select(Proveedor.id).where(
                Proveedor.id == proveedor_id, Proveedor.consorcio_id == cid, Proveedor.activo)).first() is None:
            raise DatosInvalidos("Elegí un proveedor activo de este consorcio.")
        de_este_consorcio = set(s.scalars(select(UnidadFuncional.id).where(UnidadFuncional.consorcio_id == cid)).all())
        acceso_unidad_id = None
        if acceso_lo_da == "unidad":
            acceso_unidad_id = _id_de(datos.get("acceso_unidad_id", ""))
            if acceso_unidad_id not in de_este_consorcio:
                raise DatosInvalidos("Si el acceso lo da una unidad, elegí cuál.")
        afectadas = {_id_de(u) for u in datos.get("unidades", [])}
        if not afectadas <= de_este_consorcio:
            raise DatosInvalidos("Las unidades afectadas tienen que ser de este consorcio.")

        if plan_id is None:
            p = PlanMantenimiento(consorcio_id=cid)
            s.add(p)
        else:
            p = s.scalars(select(PlanMantenimiento).where(PlanMantenimiento.id == plan_id,
                                                          PlanMantenimiento.consorcio_id == cid)).first()
            if p is None:
                return None
        p.equipo, p.tipo, p.frecuencia_meses, p.duracion_minutos = equipo, tipo, frecuencia, duracion
        p.proximo_vencimiento, p.proveedor_id = vencimiento, proveedor_id
        p.requiere_acceso, p.acceso_lo_da, p.acceso_unidad_id = requiere_acceso, acceso_lo_da or None, acceso_unidad_id
        p.plazo_coordinacion_dias = plazos["plazo_coordinacion_dias"]
        p.plazo_aviso_horas = plazos["plazo_aviso_horas"]
        p.plazo_escalado_dias = plazos["plazo_escalado_dias"]
        p.dias_tolerancia = int(tolerancia)
        p.avisar_vecinos = bool(datos.get("avisar_vecinos"))
        p.avisar_consejo = bool(datos.get("avisar_consejo"))
        s.flush()
        s.execute(delete(PlanUnidad).where(PlanUnidad.plan_id == p.id))
        s.add_all(PlanUnidad(plan_id=p.id, unidad_id=u, consorcio_id=cid) for u in sorted(afectadas))
        s.commit()
        return p.id


def cambiar_activo_plan(identidad: Identidad, plan_id: int, activo: bool) -> bool:
    """False si el plan no es de este consorcio. No se activa un plan cuyo proveedor está dado de baja. Desactivarlo
    cancela su tarea abierta, si hay, y avanza el próximo vencimiento."""
    crear_tablas()
    with Session(engine()) as s:
        p = s.scalars(select(PlanMantenimiento).where(PlanMantenimiento.id == plan_id,
                                                      PlanMantenimiento.consorcio_id == identidad.consorcio_id)).first()
        if p is None:
            return False
        if activo:
            proveedor = s.get(Proveedor, p.proveedor_id)
            if not proveedor.activo:
                raise DatosInvalidos(f"No se puede activar {p.equipo} ({p.tipo}): su proveedor, {proveedor.nombre}, "
                                     "está dado de baja. Editá el mantenimiento programado y elegí otro proveedor.")
        else:
            tarea_id = s.scalar(select(Tarea.id).where(Tarea.plan_id == p.id, Tarea.estado.in_(ESTADOS_TAREA_ABIERTA)))
            if tarea_id and cambiar_estado(s, tarea_id, ESTADOS_TAREA_ABIERTA, "cancelada", "administracion",
                                           identidad.usuario_id, MOTIVO_PLAN_DESACTIVADO):
                avanzar_vencimiento(s, tarea_id)
                from . import avisos  # acá y no arriba: avisos.py importa este módulo
                avisos.al_cancelar(s, tarea_id, datetime.now(UTC))
        p.activo = activo
        s.commit()
        return True
