"""Duración de la visita informada por el proveedor: `tareas.duracion_minutos` (vacía = la del mantenimiento programado,
entre 30 y 480 minutos) y el tipo de evento `duracion_informada`.

`downgrade` vuelve a la 0017: se pierde la duración informada y se borran sus eventos.

Revisión: 0018_duracion_tarea
Anterior: 0017_motivos_agente
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0018_duracion_tarea'
down_revision = '0017_motivos_agente'
branch_labels = None
depends_on = None

TIPOS_0017 = ("tipo IN ('pedido', 'respuesta_proveedor', 'reporte_visita', 'cambio_estado', 'recordatorio', 'mensaje_agente', "
              "'mensaje_administracion', 'pregunta_derivada')")
TIPOS = TIPOS_0017[:-1] + ", 'duracion_informada')"


def _tipos(condicion: str) -> None:
    op.drop_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', type_='check')
    op.create_check_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', condicion)


def upgrade() -> None:
    op.add_column('tareas', sa.Column('duracion_minutos', sa.Integer(), nullable=True))
    op.create_check_constraint('ck_tareas_duracion', 'tareas', 'duracion_minutos BETWEEN 30 AND 480')
    _tipos(TIPOS)


def downgrade() -> None:
    op.execute("DELETE FROM tareas_eventos WHERE tipo = 'duracion_informada'")
    _tipos(TIPOS_0017)
    op.drop_column('tareas', 'duracion_minutos')  # se lleva su restricción
