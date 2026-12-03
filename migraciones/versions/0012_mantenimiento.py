"""Mantenimiento preventivo (ver docs/mantenimiento.md): proveedores, planes, tareas, agenda del encargado,
avisos y links del proveedor. Suma el rol `encargado`.

- `proveedores`: por consorcio, con rubro, contacto, si es habitual y si está activo.
- `planes_mantenimiento`: equipo, tipo, frecuencia en meses, próximo vencimiento, proveedor, duración en minutos,
  acceso, plazos (coordinación 7 días, aviso 48 h, escalado 3 días) y a quién se avisa. `planes_unidades`: las
  unidades funcionales afectadas.
- `tareas`: una por plan y vencimiento, y una sola abierta por plan (índice único parcial). Tiene motivo de
  escalado si y solo si está escalada. `tareas_eventos`: su historial, del que sale también el del proveedor.
- `horarios_encargado` (franjas semanales) y `ausencias_encargado` (con reemplazo opcional): la agenda, por
  consorcio.
- `avisos` y `avisos_lecturas`: los avisos de cada tarea y sus destinatarios, que marcan si los leyeron.
- `links_proveedor`: solo el hash del token, como en `invitaciones`.
- `encargado` se suma a `ck_membresias_rol` y `ck_invitaciones_rol`, y va sin unidad en `ck_membresias_unidad`.

Las tablas nuevas no llevan IF NOT EXISTS: `migrar_consorcios` crea solo `administraciones`, `consorcios` y
`chats` con los modelos actuales, así que nunca las encuentra hechas.

`downgrade` borra las tablas y las membresías e invitaciones de encargado, y deja las restricciones de la 0011.

Revisión: 0012_mantenimiento
Anterior: 0011_administraciones
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0012_mantenimiento'
down_revision = '0011_administraciones'
branch_labels = None
depends_on = None

ROLES_0011 = "rol IN ('administracion', 'consejo', 'propietario', 'inquilino')"
ROLES = "rol IN ('administracion', 'consejo', 'propietario', 'inquilino', 'encargado')"
UNIDAD_0011 = (
    "(rol IN ('propietario', 'inquilino') AND unidad_id IS NOT NULL) "
    "OR (rol = 'administracion' AND unidad_id IS NULL) OR rol = 'consejo'"
)
UNIDAD = (
    "(rol IN ('propietario', 'inquilino') AND unidad_id IS NOT NULL) "
    "OR (rol IN ('administracion', 'encargado') AND unidad_id IS NULL) OR rol = 'consejo'"
)
ESTADOS_TAREA = ("('pendiente', 'esperando_proveedor', 'fecha_propuesta', 'confirmada', 'realizada', 'escalada', "
                 "'cancelada')")
ESTADOS_ABIERTOS = "('pendiente', 'esperando_proveedor', 'fecha_propuesta', 'confirmada', 'escalada')"
MOTIVOS_ESCALADO = ("('proveedor_sin_respuesta', 'proveedor_rechaza', 'sin_fecha_confirmada', 'aviso_sin_aprobar', "
                    "'sin_acceso', 'parcial', 'requiere_seguimiento', 'sin_reporte', 'vencimiento_siguiente', "
                    "'modelo_no_disponible')")
TIPOS_EVENTO = "('pedido', 'respuesta_proveedor', 'reporte_encargado', 'cambio_estado', 'recordatorio')"
ACTORES = "('sistema', 'administracion', 'encargado', 'proveedor')"
TIPOS_AVISO = "('visita', 'reprogramacion', 'cancelacion', 'recordatorio_encargado')"
ESTADOS_AVISO = "('borrador', 'aprobado', 'publicado')"


def upgrade() -> None:
    op.drop_constraint('ck_membresias_rol', 'membresias', type_='check')
    op.drop_constraint('ck_membresias_unidad', 'membresias', type_='check')
    op.drop_constraint('ck_invitaciones_rol', 'invitaciones', type_='check')
    op.create_check_constraint('ck_membresias_rol', 'membresias', ROLES)
    op.create_check_constraint('ck_membresias_unidad', 'membresias', UNIDAD)
    op.create_check_constraint('ck_invitaciones_rol', 'invitaciones', ROLES)

    op.create_table('proveedores',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('nombre', sa.Text(), nullable=False),
    sa.Column('rubro', sa.Text(), nullable=False),
    sa.Column('contacto', sa.Text(), nullable=True),
    sa.Column('habitual', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('activo', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('creado_en', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )
    op.create_table('planes_mantenimiento',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('equipo', sa.Text(), nullable=False),
    sa.Column('tipo', sa.Text(), nullable=False),
    sa.Column('frecuencia_meses', sa.Integer(), nullable=False),
    sa.Column('proximo_vencimiento', sa.Date(), nullable=False),
    sa.Column('proveedor_id', sa.Integer(), sa.ForeignKey('proveedores.id'), nullable=False),
    sa.Column('duracion_minutos', sa.Integer(), nullable=False),
    sa.Column('requiere_acceso', sa.Boolean(), nullable=False),
    sa.Column('acceso_lo_da', sa.String(length=20), nullable=True),
    sa.Column('acceso_unidad_id', sa.Integer(), sa.ForeignKey('unidades_funcionales.id'), nullable=True),
    sa.Column('plazo_coordinacion_dias', sa.Integer(), server_default=sa.text('7'), nullable=False),
    sa.Column('plazo_aviso_horas', sa.Integer(), server_default=sa.text('48'), nullable=False),
    sa.Column('plazo_escalado_dias', sa.Integer(), server_default=sa.text('3'), nullable=False),
    sa.Column('avisar_encargado', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('avisar_vecinos', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('avisar_consejo', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('activo', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('creado_en', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('frecuencia_meses > 0', name='ck_planes_mantenimiento_frecuencia'),
    sa.CheckConstraint('duracion_minutos > 0', name='ck_planes_mantenimiento_duracion'),
    sa.CheckConstraint("acceso_lo_da IN ('encargado', 'administracion', 'unidad')",
                       name='ck_planes_mantenimiento_acceso_lo_da'),
    sa.CheckConstraint('requiere_acceso = (acceso_lo_da IS NOT NULL)', name='ck_planes_mantenimiento_acceso'),
    sa.CheckConstraint("(acceso_lo_da = 'unidad') = (acceso_unidad_id IS NOT NULL)",
                       name='ck_planes_mantenimiento_acceso_unidad'),
    )
    op.create_table('planes_unidades',
    sa.Column('plan_id', sa.Integer(), sa.ForeignKey('planes_mantenimiento.id'), primary_key=True),
    sa.Column('unidad_id', sa.Integer(), sa.ForeignKey('unidades_funcionales.id'), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    )
    op.create_table('tareas',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('plan_id', sa.Integer(), sa.ForeignKey('planes_mantenimiento.id'), nullable=False),
    sa.Column('vencimiento', sa.Date(), nullable=False),
    sa.Column('estado', sa.String(length=30), server_default='pendiente', nullable=False),
    sa.Column('fecha_propuesta', sa.DateTime(timezone=True), nullable=True),
    sa.Column('fecha_confirmada', sa.DateTime(timezone=True), nullable=True),
    sa.Column('motivo_escalado', sa.String(length=30), nullable=True),
    sa.Column('sin_comprobante', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('sin_reporte', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('comprobante_clave', sa.Text(), nullable=True),
    sa.Column('creado_en', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint(f'estado IN {ESTADOS_TAREA}', name='ck_tareas_estado'),
    sa.CheckConstraint(f'motivo_escalado IN {MOTIVOS_ESCALADO}', name='ck_tareas_motivo_escalado'),
    sa.CheckConstraint("(estado = 'escalada') = (motivo_escalado IS NOT NULL)", name='ck_tareas_motivo_si_escalada'),
    sa.UniqueConstraint('plan_id', 'vencimiento', name='uq_tareas_plan_vencimiento'),
    )
    op.create_index('uq_tareas_plan_abierta', 'tareas', ['plan_id'], unique=True,
                    postgresql_where=sa.text(f'estado IN {ESTADOS_ABIERTOS}'))
    op.create_table('tareas_eventos',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('tarea_id', sa.Integer(), sa.ForeignKey('tareas.id'), nullable=False),
    sa.Column('tipo', sa.String(length=30), nullable=False),
    sa.Column('estado_origen', sa.String(length=30), nullable=True),
    sa.Column('estado_destino', sa.String(length=30), nullable=True),
    sa.Column('actor', sa.String(length=20), nullable=False),
    sa.Column('usuario_id', sa.Integer(), sa.ForeignKey('usuarios.id'), nullable=True),
    sa.Column('texto', sa.Text(), nullable=True),
    sa.Column('propuesto', sa.JSON(), nullable=True),
    sa.Column('final', sa.JSON(), nullable=True),
    sa.Column('creado_en', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint(f'tipo IN {TIPOS_EVENTO}', name='ck_tareas_eventos_tipo'),
    sa.CheckConstraint(f'actor IN {ACTORES}', name='ck_tareas_eventos_actor'),
    sa.CheckConstraint(f'estado_origen IN {ESTADOS_TAREA}', name='ck_tareas_eventos_estado_origen'),
    sa.CheckConstraint(f'estado_destino IN {ESTADOS_TAREA}', name='ck_tareas_eventos_estado_destino'),
    )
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
    op.create_table('avisos',
    sa.Column('id', sa.Integer(), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('tarea_id', sa.Integer(), sa.ForeignKey('tareas.id'), nullable=False),
    sa.Column('tipo', sa.String(length=30), nullable=False),
    sa.Column('estado', sa.String(length=20), server_default='borrador', nullable=False),
    sa.Column('texto', sa.Text(), nullable=False),
    sa.Column('texto_final', sa.Text(), nullable=True),
    sa.Column('creado_en', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint(f'tipo IN {TIPOS_AVISO}', name='ck_avisos_tipo'),
    sa.CheckConstraint(f'estado IN {ESTADOS_AVISO}', name='ck_avisos_estado'),
    )
    op.create_table('avisos_lecturas',
    sa.Column('aviso_id', sa.Integer(), sa.ForeignKey('avisos.id'), primary_key=True),
    sa.Column('usuario_id', sa.Integer(), sa.ForeignKey('usuarios.id'), primary_key=True),
    sa.Column('consorcio_id', sa.String(length=60), sa.ForeignKey('consorcios.id'), nullable=False),
    sa.Column('leido_en', sa.DateTime(timezone=True), nullable=True),
    )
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


def downgrade() -> None:
    for tabla in ('links_proveedor', 'avisos_lecturas', 'avisos', 'ausencias_encargado', 'horarios_encargado',
                  'tareas_eventos', 'tareas', 'planes_unidades', 'planes_mantenimiento', 'proveedores'):
        op.drop_table(tabla)  # `tareas` se lleva su índice parcial
    op.execute("DELETE FROM membresias WHERE rol = 'encargado'")
    op.execute("DELETE FROM invitaciones WHERE rol = 'encargado'")
    op.drop_constraint('ck_membresias_rol', 'membresias', type_='check')
    op.drop_constraint('ck_membresias_unidad', 'membresias', type_='check')
    op.drop_constraint('ck_invitaciones_rol', 'invitaciones', type_='check')
    op.create_check_constraint('ck_membresias_rol', 'membresias', ROLES_0011)
    op.create_check_constraint('ck_membresias_unidad', 'membresias', UNIDAD_0011)
    op.create_check_constraint('ck_invitaciones_rol', 'invitaciones', ROLES_0011)
