"""Base del mantenimiento preventivo (migración 0012). Datos inventados.

Como en `test_migraciones.py`, la fixture borra el schema entero: solo corre contra una base descartable."""
from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from consorcio.almacen import postgres
from consorcio.config import config

BASES_DESCARTABLES = {"consorcio_test"}
TAREA = "INSERT INTO tareas (consorcio_id, plan_id, proveedor_id, vencimiento, estado) VALUES ('a', 1, 1, '{}', '{}')"
MEMBRESIA = "INSERT INTO membresias (usuario_id, consorcio_id, unidad_id, rol) VALUES (1, 'a', {}, 'encargado')"


def _hay_postgres() -> bool:
    try:
        with postgres.engine().connect():
            return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _hay_postgres(), reason="sin Postgres")


def _vaciar_base() -> None:
    postgres.engine().dispose()
    with postgres.engine().begin() as con:
        con.execute(text("DROP SCHEMA public CASCADE"))
        con.execute(text("CREATE SCHEMA public"))


def _ejecutar(sql: str) -> None:
    with postgres.engine().begin() as con:
        con.execute(text(sql))


def _existe(tabla: str) -> bool:
    with postgres.engine().connect() as con:
        return con.scalar(text(f"SELECT to_regclass('{tabla}') IS NOT NULL"))


@pytest.fixture
def base():
    """Base en head con un consorcio, una unidad, un usuario, un proveedor y un plan."""
    if make_url(config.postgres_url).database not in BASES_DESCARTABLES:
        pytest.skip("la base configurada no es descartable: este test borra el schema")
    _vaciar_base()
    command.upgrade(postgres._config_alembic(), "head")
    for sql in (
        "INSERT INTO consorcios (id, nombre, creado_en) VALUES ('a', 'Edificio A', now())",
        "INSERT INTO unidades_funcionales (id, consorcio_id, piso, depto, uf) VALUES (1, 'a', 'PB', 'A', 1)",
        "INSERT INTO usuarios (id, sujeto_externo) VALUES (1, 'encargado-inventado')",
        "INSERT INTO proveedores (id, consorcio_id, nombre, rubro) VALUES (1, 'a', 'Ascensores Inventados', 'ascensores')",
        """INSERT INTO planes_mantenimiento (id, consorcio_id, equipo, tipo, frecuencia_meses, proximo_vencimiento,
               proveedor_id, duracion_minutos, requiere_acceso, acceso_lo_da)
           VALUES (1, 'a', 'Ascensor', 'mantenimiento mensual', 1, '2026-12-15', 1, 60, true, 'encargado')""",
    ):
        _ejecutar(sql)
    yield
    _vaciar_base()


def test_0012_baja_a_0011_y_vuelve_a_head(base):
    _ejecutar(MEMBRESIA.format("NULL"))
    _ejecutar(TAREA.format("2026-12-15", "pendiente"))

    command.downgrade(postgres._config_alembic(), "0011_administraciones")
    assert not _existe("tareas") and not _existe("proveedores")
    with pytest.raises(IntegrityError):  # sin el rol nuevo
        _ejecutar(MEMBRESIA.format("NULL"))

    command.upgrade(postgres._config_alembic(), "head")
    assert _existe("tareas") and _existe("links_proveedor")
    command.check(postgres._config_alembic())


def test_una_sola_tarea_por_plan_y_vencimiento(base):
    _ejecutar(TAREA.format("2026-12-15", "realizada"))
    with pytest.raises(IntegrityError):
        _ejecutar(TAREA.format("2026-12-15", "cancelada"))


def test_una_sola_tarea_abierta_por_plan(base):
    _ejecutar(TAREA.format("2026-11-15", "realizada"))
    _ejecutar(TAREA.format("2026-12-15", "confirmada"))  # una abierta y otra cerrada: pasa
    with pytest.raises(IntegrityError):
        _ejecutar(TAREA.format("2027-01-15", "pendiente"))


def test_encargado_va_sin_unidad(base):
    with pytest.raises(IntegrityError):
        _ejecutar(MEMBRESIA.format(1))
    _ejecutar(MEMBRESIA.format("NULL"))
