"""Portal del proveedor y conversación de cada tarea.

- `links_proveedor` se rehace: un link permanente por proveedor (no por tarea), sin vencimiento. Como en
  `invitaciones`, va solo el hash del token; generar otro anula el anterior, y hay uno solo activo por proveedor. La
  tabla de la 0012 nunca se usó.
- `ajustes_mantenimiento`: el interruptor por consorcio "aprobar fechas y avisos", apagado por defecto. No va en
  `consorcios`, que es del grupo.
- Tipos de evento nuevos para la conversación: `mensaje_agente`, `mensaje_administracion` y `pregunta_derivada`.
- Motivo de escalado nuevo: `segunda_cancelacion`.

`downgrade` vuelve a la 0015: borra los links, los ajustes y los eventos de los tipos nuevos, y las tareas escaladas
por `segunda_cancelacion` quedan con `sin_fecha_confirmada`, que es lo más parecido: falta acordar una fecha.

Revisión: 0016_portal_proveedor
Anterior: 0015_horario_visitas
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0016_portal_proveedor'
down_revision = '0015_horario_visitas'
branch_labels = None
depends_on = None

TIPOS_0015 = "tipo IN ('pedido', 'respuesta_proveedor', 'reporte_visita', 'cambio_estado', 'recordatorio')"
TIPOS = ("tipo IN ('pedido', 'respuesta_proveedor', 'reporte_visita', 'cambio_estado', 'recordatorio', 'mensaje_agente', "
         "'mensaje_administracion', 'pregunta_derivada')")
MOTIVOS_0015 = ("motivo_escalado IN ('proveedor_sin_respuesta', 'proveedor_rechaza', 'sin_fecha_confirmada', "
                "'aviso_sin_aprobar', 'sin_acceso', 'parcial', 'requiere_seguimiento', 'sin_reporte', 'vencimiento_siguiente', "
                "'modelo_no_disponible')")
MOTIVOS = MOTIVOS_0015[:-1] + ", 'segunda_cancelacion')"


def _restricciones(tipos: str, motivos: str) -> None:
    op.drop_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', type_='check')
    op.create_check_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', tipos)
    op.drop_constraint('ck_tareas_motivo_escalado', 'tareas', type_='check')
    op.create_check_constraint('ck_tareas_motivo_escalado', 'tareas', motivos)


def upgrade() -> None:
    op.drop_table('links_proveedor')
    op.create_table('links_proveedor',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('proveedor_id', sa.Integer(), sa.ForeignKey('proveedores.id'), nullable=False),
    sa.Column('token_hash', sa.Text(), nullable=False),
    sa.Column('creado_en', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('anulado_en', sa.DateTime(timezone=True), nullable=True),
    sa.UniqueConstraint('token_hash', name='uq_links_proveedor_token_hash'),
    )
    op.create_index('uq_links_proveedor_activo', 'links_proveedor', ['proveedor_id'], unique=True,
                    postgresql_where=sa.text('anulado_en IS NULL'))
    op.create_table('ajustes_mantenimiento',
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), primary_key=True),
    sa.Column('aprobar_fechas', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    )
    _restricciones(TIPOS, MOTIVOS)


def downgrade() -> None:
    op.execute("DELETE FROM tareas_eventos WHERE tipo IN ('mensaje_agente', 'mensaje_administracion', 'pregunta_derivada')")
    op.execute("UPDATE tareas SET motivo_escalado = 'sin_fecha_confirmada' WHERE motivo_escalado = 'segunda_cancelacion'")
    _restricciones(TIPOS_0015, MOTIVOS_0015)
    op.drop_table('ajustes_mantenimiento')
    op.drop_table('links_proveedor')  # se lleva su índice
    op.create_table('links_proveedor',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('tarea_id', sa.Integer(), sa.ForeignKey('tareas.id'), nullable=False),
    sa.Column('token_hash', sa.Text(), nullable=False),
    sa.Column('creado_en', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('vence_en', sa.DateTime(timezone=True), nullable=False),
    sa.Column('anulado_en', sa.DateTime(timezone=True), nullable=True),
    sa.UniqueConstraint('token_hash', name='uq_links_proveedor_token_hash'),
    )
