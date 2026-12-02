"""Motivos de escalado del agente con herramientas: `fuera_de_tema` (tres mensajes seguidos que no son de la visita) y
`agresivo`.

`downgrade` vuelve a la 0016: las tareas escaladas por esos motivos quedan con `proveedor_rechaza`, que es lo más
parecido (el proveedor no siguió con la coordinación).

Revisión: 0017_motivos_agente
Anterior: 0016_portal_proveedor
"""
from __future__ import annotations

from alembic import op

revision = '0017_motivos_agente'
down_revision = '0016_portal_proveedor'
branch_labels = None
depends_on = None

MOTIVOS_0016 = ("motivo_escalado IN ('proveedor_sin_respuesta', 'proveedor_rechaza', 'sin_fecha_confirmada', "
                "'aviso_sin_aprobar', 'sin_acceso', 'parcial', 'requiere_seguimiento', 'sin_reporte', 'vencimiento_siguiente', "
                "'modelo_no_disponible', 'segunda_cancelacion')")
MOTIVOS = MOTIVOS_0016[:-1] + ", 'fuera_de_tema', 'agresivo')"


def _motivos(condicion: str) -> None:
    op.drop_constraint('ck_tareas_motivo_escalado', 'tareas', type_='check')
    op.create_check_constraint('ck_tareas_motivo_escalado', 'tareas', condicion)


def upgrade() -> None:
    _motivos(MOTIVOS)


def downgrade() -> None:
    op.execute("UPDATE tareas SET motivo_escalado = 'proveedor_rechaza' WHERE motivo_escalado IN ('fuera_de_tema', 'agresivo')")
    _motivos(MOTIVOS_0016)
