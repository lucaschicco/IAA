"""Horario de visitas en lugar de la agenda del encargado, y días de tolerancia. Se saca el rol `encargado`.

- `horarios_visitas` reemplaza a `horarios_encargado`: un solo rango por consorcio y día de la semana. Las franjas
  que había se borran. Se va también `ausencias_encargado`.
- `planes_mantenimiento`: se va `avisar_encargado` y se suma `dias_tolerancia`.
- `membresias` e `invitaciones` vuelven a las restricciones de la 0011: se borran las de encargado.
- El evento `reporte_encargado` pasa a `reporte_visita`, los eventos del actor `encargado` quedan a nombre de la
  administración, y se borran los avisos `recordatorio_encargado`.

`downgrade` vuelve a las tablas y restricciones de la 0014. Lo borrado no se recupera, y el horario de visitas se
pierde.

Revisión: 0015_horario_visitas
Anterior: 0014_proveedor_tarea
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0015_horario_visitas'
down_revision = '0014_proveedor_tarea'
branch_labels = None
depends_on = None

ROLES_0014 = "rol IN ('administracion', 'consejo', 'propietario', 'inquilino', 'encargado')"
ROLES = "rol IN ('administracion', 'consejo', 'propietario', 'inquilino')"
UNIDAD_0014 = (
    "(rol IN ('propietario', 'inquilino') AND unidad_id IS NOT NULL) "
    "OR (rol IN ('administracion', 'encargado') AND unidad_id IS NULL) OR rol = 'consejo'"
)
UNIDAD = (
    "(rol IN ('propietario', 'inquilino') AND unidad_id IS NOT NULL) "
    "OR (rol = 'administracion' AND unidad_id IS NULL) OR rol = 'consejo'"
)
TIPOS_EVENTO_0014 = "tipo IN ('pedido', 'respuesta_proveedor', 'reporte_encargado', 'cambio_estado', 'recordatorio')"
TIPOS_EVENTO = "tipo IN ('pedido', 'respuesta_proveedor', 'reporte_visita', 'cambio_estado', 'recordatorio')"
ACTORES_0014 = "actor IN ('sistema', 'administracion', 'encargado', 'proveedor')"
ACTORES = "actor IN ('sistema', 'administracion', 'proveedor')"
TIPOS_AVISO_0014 = "tipo IN ('visita', 'reprogramacion', 'cancelacion', 'recordatorio_encargado')"
TIPOS_AVISO = "tipo IN ('visita', 'reprogramacion', 'cancelacion')"


def _restricciones(roles: str, unidad: str, actores: str, tipos_aviso: str) -> None:
    for nombre, tabla, condicion in (
        ('ck_membresias_rol', 'membresias', roles), ('ck_membresias_unidad', 'membresias', unidad),
        ('ck_invitaciones_rol', 'invitaciones', roles), ('ck_tareas_eventos_actor', 'tareas_eventos', actores),
        ('ck_avisos_tipo', 'avisos', tipos_aviso),
    ):
        op.drop_constraint(nombre, tabla, type_='check')
        op.create_check_constraint(nombre, tabla, condicion)


def _renombrar_evento(viejo: str, nuevo: str, tipos: str) -> None:
    op.drop_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', type_='check')
    op.execute(f"UPDATE tareas_eventos SET tipo = '{nuevo}' WHERE tipo = '{viejo}'")
    op.create_check_constraint('ck_tareas_eventos_tipo', 'tareas_eventos', tipos)


def upgrade() -> None:
    op.drop_table('ausencias_encargado')
    op.drop_table('horarios_encargado')
    op.create_table('horarios_visitas',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('dia_semana', sa.SmallInteger(), nullable=False),
    sa.Column('desde', sa.Time(), nullable=False),
    sa.Column('hasta', sa.Time(), nullable=False),
    sa.CheckConstraint('dia_semana BETWEEN 0 AND 6', name='ck_horarios_visitas_dia'),
    sa.CheckConstraint('desde < hasta', name='ck_horarios_visitas_rango'),
    sa.UniqueConstraint('consorcio_id', 'dia_semana', name='uq_horarios_visitas_dia'),
    )
    op.drop_column('planes_mantenimiento', 'avisar_encargado')
    op.add_column('planes_mantenimiento', sa.Column('dias_tolerancia', sa.Integer(), server_default=sa.text('0'),
                                                    nullable=False))
    op.create_check_constraint('ck_planes_mantenimiento_tolerancia', 'planes_mantenimiento', 'dias_tolerancia >= 0')

    op.execute("DELETE FROM membresias WHERE rol = 'encargado'")
    op.execute("DELETE FROM invitaciones WHERE rol = 'encargado'")
    op.execute("UPDATE tareas_eventos SET actor = 'administracion' WHERE actor = 'encargado'")
    op.execute("DELETE FROM avisos_lecturas WHERE aviso_id IN (SELECT id FROM avisos WHERE tipo = 'recordatorio_encargado')")
    op.execute("DELETE FROM avisos WHERE tipo = 'recordatorio_encargado'")
    _restricciones(ROLES, UNIDAD, ACTORES, TIPOS_AVISO)
    _renombrar_evento('reporte_encargado', 'reporte_visita', TIPOS_EVENTO)


def downgrade() -> None:
    _renombrar_evento('reporte_visita', 'reporte_encargado', TIPOS_EVENTO_0014)
    _restricciones(ROLES_0014, UNIDAD_0014, ACTORES_0014, TIPOS_AVISO_0014)
    op.drop_column('planes_mantenimiento', 'dias_tolerancia')  # se lleva su restricción
    op.add_column('planes_mantenimiento', sa.Column('avisar_encargado', sa.Boolean(), server_default=sa.text('false'),
                                                    nullable=False))
    op.drop_table('horarios_visitas')
    op.create_table('horarios_encargado',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('dia_semana', sa.SmallInteger(), nullable=False),
    sa.Column('desde', sa.Time(), nullable=False),
    sa.Column('hasta', sa.Time(), nullable=False),
    sa.CheckConstraint('dia_semana BETWEEN 0 AND 6', name='ck_horarios_encargado_dia'),
    sa.CheckConstraint('desde < hasta', name='ck_horarios_encargado_franja'),
    )
    op.create_table('ausencias_encargado',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('desde', sa.Date(), nullable=False),
    sa.Column('hasta', sa.Date(), nullable=False),
    sa.Column('motivo', sa.Text(), nullable=True),
    sa.Column('reemplazo_nombre', sa.Text(), nullable=True),
    sa.Column('reemplazo_desde', sa.Time(), nullable=True),
    sa.Column('reemplazo_hasta', sa.Time(), nullable=True),
    sa.CheckConstraint('desde <= hasta', name='ck_ausencias_encargado_fechas'),
    sa.CheckConstraint('(reemplazo_desde IS NULL) = (reemplazo_hasta IS NULL)',
                       name='ck_ausencias_encargado_franja_completa'),
    sa.CheckConstraint('reemplazo_desde < reemplazo_hasta', name='ck_ausencias_encargado_franja'),
    )
