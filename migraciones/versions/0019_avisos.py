"""Avisos de las visitas: `avisos.inicio` (la visita que anuncia), `avisos.bloque` (los datos fijos que arma el código),
`avisos.publicado_en`, el estado `retirado` (un aviso publicado que la administración saca de la vista de los vecinos), el
tipo de evento `aviso_publicado` y un índice para buscar los avisos de cada persona.

Hasta esta revisión nada creaba avisos, así que las columnas nuevas pueden ser NOT NULL.

`downgrade` vuelve a la 0018: se borran los avisos, sus lecturas y los eventos `aviso_publicado`.

Revisión: 0019_avisos
Anterior: 0018_duracion_tarea
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0019_avisos'
down_revision = '0018_duracion_tarea'
branch_labels = None
depends_on = None

TIPOS_0018 = ("tipo IN ('pedido', 'respuesta_proveedor', 'reporte_visita', 'cambio_estado', 'recordatorio', 'mensaje_agente', "
              "'mensaje_administracion', 'pregunta_derivada', 'duracion_informada')")
TIPOS = TIPOS_0018[:-1] + ", 'aviso_publicado')"
ESTADOS_0018 = "estado IN ('borrador', 'aprobado', 'publicado')"
ESTADOS = ESTADOS_0018[:-1] + ", 'retirado')"


def _cambiar(tabla: str, nombre: str, condicion: str) -> None:
    op.drop_constraint(nombre, tabla, type_='check')
    op.create_check_constraint(nombre, tabla, condicion)


def upgrade() -> None:
    op.add_column('avisos', sa.Column('inicio', sa.DateTime(timezone=True), nullable=False))
    op.add_column('avisos', sa.Column('bloque', sa.Text(), nullable=False))
    op.add_column('avisos', sa.Column('publicado_en', sa.DateTime(timezone=True), nullable=True))
    _cambiar('avisos', 'ck_avisos_estado', ESTADOS)
    _cambiar('tareas_eventos', 'ck_tareas_eventos_tipo', TIPOS)
    op.create_index('ix_avisos_lecturas_usuario', 'avisos_lecturas', ['usuario_id', 'consorcio_id'])


def downgrade() -> None:
    op.drop_index('ix_avisos_lecturas_usuario', table_name='avisos_lecturas')
    op.execute("DELETE FROM tareas_eventos WHERE tipo = 'aviso_publicado'")
    _cambiar('tareas_eventos', 'ck_tareas_eventos_tipo', TIPOS_0018)
    op.execute("DELETE FROM avisos_lecturas")
    op.execute("DELETE FROM avisos")
    _cambiar('avisos', 'ck_avisos_estado', ESTADOS_0018)
    op.drop_column('avisos', 'publicado_en')
    op.drop_column('avisos', 'bloque')
    op.drop_column('avisos', 'inicio')
