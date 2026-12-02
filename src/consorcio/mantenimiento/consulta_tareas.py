"""Lo que muestran las pantallas de tareas de mantenimiento: solo lectura, siempre sobre `identidad.consorcio_id`.
Las fechas con hora salen en hora de Buenos Aires. Acá están también los rótulos de estados y motivos.
"""
from __future__ import annotations

from sqlalchemy import select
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
from . import avisos, conversacion
from .revision_diaria import ZONA

MAX_CERRADAS = 50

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
}
ROTULOS_EVENTO = {
    "pedido": "Pedido al proveedor", "respuesta_proveedor": "Respuesta del proveedor",
    "reporte_visita": "Reporte de la visita", "cambio_estado": "Cambio de estado", "recordatorio": "Recordatorio",
    "mensaje_agente": "Mensaje del asistente", "mensaje_administracion": "Mensaje de la administración",
    "pregunta_derivada": "Pregunta del proveedor para la administración",
    "duracion_informada": "Duración informada por el proveedor", "aviso_publicado": "Aviso publicado",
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
                      "texto": e.texto, "propuesto": e.propuesto, "final": e.final} for e, nombre in eventos]
        return {**_fila(*fila), "historial": historial, "conversacion": conversacion.mensajes(s, tarea_id),
                "pregunta_pendiente": conversacion.pregunta_pendiente(s, tarea_id), "abierta": fila[0].estado in ESTADOS_TAREA_ABIERTA,
                "fecha_propuesta": fila[0].fecha_propuesta and fila[0].fecha_propuesta.astimezone(ZONA),
                "duracion_minutos": fila[0].duracion_minutos, "avisos": avisos.de_tarea(s, tarea_id)}
