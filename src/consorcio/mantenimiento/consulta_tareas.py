"""Lo que muestran las pantallas de tareas de mantenimiento, el cumplimiento de los proveedores y la vista del consejo:
solo lectura, siempre sobre `identidad.consorcio_id`. Las fechas con hora salen en hora de Buenos Aires. Acá están también
los rótulos de estados y motivos.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..almacen.postgres import (
    ESTADOS_TAREA_ABIERTA,
    PlanMantenimiento,
    Proveedor,
    Tarea,
    TareaEvento,
    Usuario,
    crear_tablas,
    engine,
)
from ..identidad import Identidad
from . import agenda, avisos, cierre, conversacion
from .revision_diaria import ZONA
from .tareas import MOTIVO_NO_VINO, MOTIVO_SEGUNDA_CANCELACION

MAX_CERRADAS = 50
SIN_HISTORIAL = {"realizadas": 0, "cancelaciones": 0, "no_vino": 0, "ultimo": None}
SOLO_DATOS = ("aviso_publicado", "duracion_informada")  # su `final` es para el código: repite el texto

ROTULOS_ESTADO = {
    "pendiente": "Pendiente", "esperando_proveedor": "Esperando al proveedor", "fecha_propuesta": "Fecha propuesta",
    "confirmada": "Confirmada", "realizada": "Realizada", "escalada": "Escalada", "cancelada": "Cancelada",
}
ROTULOS_MOTIVO = {
    "proveedor_sin_respuesta": "El proveedor no respondió",
    "proveedor_rechaza": "El proveedor rechazó el trabajo",
    "sin_fecha_confirmada": "Sin fecha confirmada a tiempo",
    "aviso_sin_aprobar": "Aviso sin aprobar a tiempo",
    "sin_acceso": "No se pudo dar acceso",
    "parcial": "El trabajo quedó a medias",
    "requiere_seguimiento": "Requiere seguimiento",
    "sin_reporte": "No se reportó la visita",
    "vencimiento_siguiente": "Se pasó el vencimiento siguiente",
    "modelo_no_disponible": "El asistente no estaba disponible",
    "vencimiento_proximo": "Se acerca el vencimiento",
    "plan_desactivado": "Se desactivó el mantenimiento programado",
    "segunda_cancelacion": "El proveedor canceló por segunda vez",
    "fuera_de_tema": "Tres mensajes seguidos fuera de tema",
    "agresivo": "El proveedor fue agresivo",
    "no_vino": "El proveedor no se presentó",
}
ROTULOS_EVENTO = {
    "pedido": "Pedido al proveedor", "respuesta_proveedor": "Respuesta del proveedor",
    "reporte_visita": "Reporte de la visita", "cambio_estado": "Cambio de estado", "recordatorio": "Recordatorio",
    "mensaje_agente": "Mensaje del asistente", "mensaje_administracion": "Mensaje de la administración",
    "pregunta_derivada": "Pregunta del proveedor para la administración",
    "duracion_informada": "Duración informada por el proveedor", "aviso_publicado": "Aviso publicado",
    "comprobante_adjuntado": "Comprobante adjuntado", "llamada": "Llamada al proveedor",
}
ROTULOS_ACTOR = {"sistema": "Sistema", "administracion": "Administración", "proveedor": "Proveedor"}


def _consulta(identidad: Identidad):
    return (select(Tarea, PlanMantenimiento.equipo, PlanMantenimiento.tipo, Proveedor.nombre)
            .join(PlanMantenimiento, PlanMantenimiento.id == Tarea.plan_id)
            .join(Proveedor, Proveedor.id == Tarea.proveedor_id)
            .where(Tarea.consorcio_id == identidad.consorcio_id))


def _fila(t: Tarea, equipo: str, tipo: str, proveedor: str) -> dict:
    return {"id": t.id, "equipo": equipo, "tipo": tipo, "proveedor": proveedor, "vencimiento": t.vencimiento,
            "estado": t.estado, "motivo_escalado": t.motivo_escalado,
            "fecha_confirmada": t.fecha_confirmada and t.fecha_confirmada.astimezone(ZONA),
            "sin_reporte": t.sin_reporte, "sin_comprobante": t.sin_comprobante}


def tareas(identidad: Identidad) -> dict:
    """`abiertas`, por vencimiento; `cerradas`, las `MAX_CERRADAS` de vencimiento más reciente."""
    crear_tablas()
    consulta = _consulta(identidad)
    with Session(engine()) as s:
        abiertas = s.execute(consulta.where(Tarea.estado.in_(ESTADOS_TAREA_ABIERTA))
                             .order_by(Tarea.vencimiento, Tarea.id)).all()
        cerradas = s.execute(consulta.where(Tarea.estado.not_in(ESTADOS_TAREA_ABIERTA))
                             .order_by(Tarea.vencimiento.desc(), Tarea.id.desc()).limit(MAX_CERRADAS)).all()
        return {"abiertas": [_fila(*f) for f in abiertas], "cerradas": [_fila(*f) for f in cerradas]}


def tarea(identidad: Identidad, tarea_id: int) -> dict | None:
    """La tarea con su `historial`, en el orden en que se registró. None si no es de este consorcio."""
    crear_tablas()
    with Session(engine()) as s:
        fila = s.execute(_consulta(identidad).where(Tarea.id == tarea_id)).first()
        if fila is None:
            return None
        eventos = s.execute(
            select(TareaEvento, Usuario.nombre).outerjoin(Usuario, Usuario.id == TareaEvento.usuario_id)
            .where(TareaEvento.tarea_id == tarea_id, TareaEvento.consorcio_id == identidad.consorcio_id)
            .order_by(TareaEvento.id)
        ).all()
        historial = [{"fecha": e.creado_en.astimezone(ZONA), "tipo": e.tipo, "estado_origen": e.estado_origen,
                      "estado_destino": e.estado_destino, "actor": e.actor, "usuario": nombre, "motivo": e.motivo,
                      "texto": e.texto, **_detalle(e)} for e, nombre in eventos]
        return {**_fila(*fila), "historial": historial, "conversacion": conversacion.mensajes(s, tarea_id),
                "pregunta_pendiente": conversacion.pregunta_pendiente(s, tarea_id), "abierta": fila[0].estado in ESTADOS_TAREA_ABIERTA,
                "fecha_propuesta": fila[0].fecha_propuesta and fila[0].fecha_propuesta.astimezone(ZONA),
                "duracion_minutos": fila[0].duracion_minutos, "avisos": avisos.de_tarea(s, tarea_id),
                "se_puede_cerrar": cierre.se_puede_cerrar(fila[0].estado, fila[0].motivo_escalado),
                "telefono_proveedor": s.get(Proveedor, fila[0].proveedor_id).telefono,
                "comprobante": fila[0].comprobante_clave is not None, "observacion": _observaciones(s, [tarea_id]).get(tarea_id, "")}


def _como_texto(valor) -> str:
    if isinstance(valor, dict):
        return ", ".join(f"{clave}: {v}" for clave, v in valor.items())
    return str(valor)


def _interpretacion(final) -> str | None:
    """Lo que hizo el agente con un mensaje del proveedor, en una línea."""
    if not isinstance(final, dict):
        return None
    partes = [", ".join(u["herramienta"] for u in final.get("herramientas") or []) or "sin herramientas"]
    if final.get("fuera_de_tema"):
        partes.append("fuera de tema")
    if final.get("resumen"):
        partes.append(f"para la administración: {final['resumen']}")
    if final.get("error"):
        partes.append("no lo pudo procesar")
    return "Asistente: " + " · ".join(partes)


def _detalle(e: TareaEvento) -> dict:
    """Lo que el historial muestra además del texto, sin repetirlo: "Final" si dice otra cosa que el texto y "Propuesto"
    si es distinto del final (la administración editó o corrigió). De un mensaje del proveedor, en cambio, una nota con
    lo que hizo el agente."""
    if e.tipo in conversacion.DEL_PROVEEDOR:
        return {"propuesto": None, "final": None, "nota": _interpretacion(e.final)}
    final = None if e.final is None or e.final == e.texto or e.tipo in SOLO_DATOS else _como_texto(e.final)
    propuesto = None if e.propuesto is None or e.propuesto == e.final else _como_texto(e.propuesto)
    return {"propuesto": propuesto, "final": final, "nota": None}


def _observaciones(s: Session, tarea_ids: list[int]) -> dict[int, str]:
    """La observación del último reporte de la visita de cada tarea."""
    filas = s.execute(select(TareaEvento.tarea_id, TareaEvento.final).where(
        TareaEvento.tarea_id.in_(tarea_ids), TareaEvento.tipo == "reporte_visita").order_by(TareaEvento.id)).all()
    return {tarea_id: final.get("observacion", "") for tarea_id, final in filas if isinstance(final, dict)}


def cumplimiento(identidad: Identidad) -> dict[int, dict]:
    """Por proveedor, de los cambios de estado de sus tareas: visitas realizadas, visitas confirmadas que canceló (también
    la segunda cancelación, que escala), veces que no se presentó y la fecha del último servicio (la de la visita o, si no
    tenía, la del cierre). Un proveedor sin tareas no aparece."""
    e = TareaEvento
    realizada = e.estado_destino == "realizada"
    cancelo = and_(e.actor == "proveedor", or_(
        and_(e.estado_origen.in_(("confirmada", "fecha_propuesta")), e.estado_destino == "esperando_proveedor"),
        e.motivo == MOTIVO_SEGUNDA_CANCELACION))
    crear_tablas()
    with Session(engine()) as s:
        filas = s.execute(
            select(Tarea.proveedor_id, func.count().filter(realizada), func.count().filter(cancelo),
                   func.count().filter(e.motivo == MOTIVO_NO_VINO),
                   func.max(func.coalesce(Tarea.fecha_confirmada, e.creado_en)).filter(realizada))
            .join(Tarea, Tarea.id == e.tarea_id)
            .where(e.consorcio_id == identidad.consorcio_id, e.tipo == "cambio_estado").group_by(Tarea.proveedor_id)).all()
    return {proveedor_id: {"realizadas": hechas, "cancelaciones": canceladas, "no_vino": no_vino,
                           "ultimo": ultimo and ultimo.astimezone(ZONA)}
            for proveedor_id, hechas, canceladas, no_vino, ultimo in filas}


def consejo(identidad: Identidad, ahora: datetime) -> dict:
    """La vista del consejo, solo para mirar: los mantenimientos programados activos, las próximas visitas, lo realizado
    (las `MAX_CERRADAS` más recientes) y el cumplimiento de los proveedores. Sin datos de los vecinos."""
    cid = identidad.consorcio_id
    crear_tablas()
    with Session(engine()) as s:
        planes = s.execute(
            select(PlanMantenimiento, Proveedor.nombre).join(Proveedor, Proveedor.id == PlanMantenimiento.proveedor_id)
            .where(PlanMantenimiento.consorcio_id == cid, PlanMantenimiento.activo)
            .order_by(PlanMantenimiento.proximo_vencimiento, PlanMantenimiento.id)).all()
        realizadas = s.execute(_consulta(identidad).where(Tarea.estado == "realizada")
                               .order_by(Tarea.vencimiento.desc(), Tarea.id.desc()).limit(MAX_CERRADAS)).all()
        observaciones = _observaciones(s, [t.id for t, *_ in realizadas])
        nombres = s.execute(select(Proveedor.id, Proveedor.nombre, Proveedor.activo).where(Proveedor.consorcio_id == cid)
                            .order_by(Proveedor.nombre)).all()
    numeros = cumplimiento(identidad)
    return {
        "planes": [{"equipo": p.equipo, "tipo": p.tipo, "frecuencia_meses": p.frecuencia_meses,
                    "proximo_vencimiento": p.proximo_vencimiento, "proveedor": proveedor} for p, proveedor in planes],
        "visitas": agenda.proximas_visitas(identidad, ahora),
        "realizadas": [{**_fila(*f), "observacion": observaciones.get(f[0].id, ""),
                        "comprobante": f[0].comprobante_clave is not None} for f in realizadas],
        # los activos y los dados de baja que tienen historial
        "proveedores": [{"nombre": nombre, **numeros.get(pid, SIN_HISTORIAL)} for pid, nombre, activo in nombres
                        if activo or pid in numeros],
    }
