"""Link por tarea: la tabla `links_tarea`, con el hash del token que va en cada SMS al proveedor. Abre solo el chat de esa
tarea y sirve mientras esté abierta.

`downgrade` vuelve a la 0022: se borran los links por tarea.

Revisión: 0023_links_tarea
Anterior: 0022_llamadas_proveedor
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0023_links_tarea'
down_revision = '0022_llamadas_proveedor'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'links_tarea',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('consorcio_id', sa.String(length=60), nullable=False),
        sa.Column('tarea_id', sa.Integer(), nullable=False),
        sa.Column('proveedor_id', sa.Integer(), nullable=False),
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('creado_en', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['consorcio_id'], ['consorcios.id']),
        sa.ForeignKeyConstraint(['proveedor_id'], ['proveedores.id']),
        sa.ForeignKeyConstraint(['tarea_id'], ['tareas.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash', name='uq_links_tarea_token_hash'),
    )


def downgrade() -> None:
    op.drop_table('links_tarea')
