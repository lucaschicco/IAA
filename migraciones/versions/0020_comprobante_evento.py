"""Cierre de las visitas: el tipo de evento `comprobante_adjuntado`, para el historial de la tarea y las novedades.

`downgrade` vuelve a la 0019: se borran esos eventos (el comprobante sigue en `tareas.comprobante_clave`).

Revisión: 0020_comprobante_evento
Anterior: 0019_avisos
"""
from __future__ import annotations

from alembic import op

revision = '0020_comprobante_evento'
down_revision = '0019_avisos'
branch_labels = None
depends_on = None

TIPOS_0019 = ("tipo IN ('pedido', 'respuesta_proveedor', 'reporte_visita', 'cambio_estado', 'recordatorio', 'mensaje_agente', "
              "'mensaje_administracion', 'pregunta_derivada', 'duracion_informada', 'aviso_publicado')")
TIPOS = TIPOS_0019[:-1] + ", 'comprobante_adjuntado')"


def _tipos(condicion: str) -> None:
    op.drop_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', type_='check')
    op.create_check_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', condicion)


def upgrade() -> None:
    _tipos(TIPOS)


def downgrade() -> None:
    op.execute("DELETE FROM tareas_eventos WHERE tipo = 'comprobante_adjuntado'")
    _tipos(TIPOS_0019)
