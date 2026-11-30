"""`tareas.proveedor_id`: el proveedor de cada tarea, que se conserva aunque el plan cambie de proveedor.

Las tareas que ya existen toman el proveedor actual de su plan: es lo único que se sabe de ellas.
`downgrade` borra la columna: se pierde qué proveedor tenía cada tarea.

Revisión: 0014_proveedor_tarea
Anterior: 0013_motivo_evento
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0014_proveedor_tarea'
down_revision = '0013_motivo_evento'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('tareas', sa.Column('proveedor_id', sa.Integer(), sa.ForeignKey('proveedores.id'), nullable=True))
    op.execute("UPDATE tareas SET proveedor_id = p.proveedor_id FROM planes_mantenimiento p WHERE p.id = tareas.plan_id")
    op.alter_column('tareas', 'proveedor_id', nullable=False)


def downgrade() -> None:
    op.drop_column('tareas', 'proveedor_id')
