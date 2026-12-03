"""Llamada al proveedor con Twilio: la tabla `llamadas_proveedor` (horario ofrecido, SID, estado y el hash del token
propio de la llamada) y el tipo de evento `llamada`, que va a la conversación de la tarea.

`downgrade` vuelve a la 0021: se borran las llamadas y sus eventos.

Revisión: 0022_llamadas_proveedor
Anterior: 0021_telefono_proveedor
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0022_llamadas_proveedor'
down_revision = '0021_telefono_proveedor'
branch_labels = None
depends_on = None

TIPOS_0021 = ("tipo IN ('pedido', 'respuesta_proveedor', 'reporte_visita', 'cambio_estado', 'recordatorio', 'mensaje_agente', "
              "'mensaje_administracion', 'pregunta_derivada', 'duracion_informada', 'aviso_publicado', 'comprobante_adjuntado')")
TIPOS = TIPOS_0021[:-1] + ", 'llamada')"


def _tipos(condicion: str) -> None:
    op.drop_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', type_='check')
    op.create_check_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', condicion)


def upgrade() -> None:
    op.create_table(
        'llamadas_proveedor',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('consorcio_id', sa.String(length=60), nullable=False),
        sa.Column('tarea_id', sa.Integer(), nullable=False),
        sa.Column('inicio_ofrecido', sa.DateTime(timezone=True), nullable=False),
        sa.Column('sid', sa.Text(), nullable=True),
        sa.Column('estado', sa.String(length=20), server_default='iniciada', nullable=False),
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('creado_en', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('respondida_en', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("estado IN ('iniciada', 'aceptada', 'rechazada', 'sin_respuesta', 'fallida')",
                           name='ck_llamadas_proveedor_estado'),
        sa.ForeignKeyConstraint(['consorcio_id'], ['consorcios.id']),
        sa.ForeignKeyConstraint(['tarea_id'], ['tareas.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash', name='uq_llamadas_proveedor_token_hash'),
    )
    _tipos(TIPOS)


def downgrade() -> None:
    op.execute("DELETE FROM tareas_eventos WHERE tipo = 'llamada'")
    _tipos(TIPOS_0021)
    op.drop_table('llamadas_proveedor')
