"""Teléfono del proveedor: `proveedores.telefono`, opcional, en formato internacional (+54…). Lo valida
`mantenimiento/configuracion.py`.

`downgrade` vuelve a la 0020: se pierden los teléfonos.

Revisión: 0021_telefono_proveedor
Anterior: 0020_comprobante_evento
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0021_telefono_proveedor'
down_revision = '0020_comprobante_evento'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('proveedores', sa.Column('telefono', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('proveedores', 'telefono')
