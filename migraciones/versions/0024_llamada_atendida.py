"""`llamadas_proveedor.atendida_en`: cuando Twilio pidió la TwiML, es decir, cuando el proveedor atendió. Con eso el
detalle de la tarea muestra que la llamada está en curso.

Revisión: 0024_llamada_atendida
Anterior: 0023_links_tarea
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0024_llamada_atendida'
down_revision = '0023_links_tarea'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('llamadas_proveedor', sa.Column('atendida_en', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('llamadas_proveedor', 'atendida_en')
