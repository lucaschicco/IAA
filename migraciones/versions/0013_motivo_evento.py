"""`tareas_eventos.motivo`: por qué pasó cada transición de una tarea de mantenimiento.

Texto opcional, sin CheckConstraint: los valores son constantes de `mantenimiento/tareas.py`. En un escalado es
el mismo `motivo_escalado` de la tarea.

Revisión: 0013_motivo_evento
Anterior: 0012_mantenimiento
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0013_motivo_evento'
down_revision = '0012_mantenimiento'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('tareas_eventos', sa.Column('motivo', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('tareas_eventos', 'motivo')
