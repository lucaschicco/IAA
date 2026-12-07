"""`.claude/hooks/bloqueos.py`: caso 12 de `docs/desarrollo/2026-11-29-spec-ciclo-dev.md`. Cada bloqueo con
un caso que frena y otro parecido que pasa."""
from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("bloqueos", RAIZ / ".claude" / "hooks" / "bloqueos.py")
bloqueos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bloqueos)


@pytest.fixture
def raiz(tmp_path) -> Path:
    (tmp_path / ".claude").mkdir()
    return tmp_path


def bash(comando: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": comando}}


def herramienta(nombre: str, raiz: Path, ruta: str, **extra) -> dict:
    clave = "path" if nombre in ("Grep", "Glob") else "file_path"
    return {"tool_name": nombre, "tool_input": {clave: str(raiz / ruta) if ruta else "", **extra}, "cwd": str(raiz)}


FRENAN = [
    "make evaluar-agente PARTICION=test TEST_FINAL=1",
    "docker compose exec app consorcio evaluar-agente datos/evaluacion/mensajes_agente.csv --particion test --test-final",
    "consorcio evaluar-agente x.csv --particion=test",
    "cat datos/evaluacion/mensajes_agente.csv",
    "make evaluar-agente PARTICION=dev && head datos/evaluacion/mensajes_agente.csv",
    "python -c \"print(open('docs/evaluaciones/2026-12-01-agente-test.json').read())\"",
    "sed -i 's/a/b/' src/consorcio/agente/evaluar.py",
    "echo x >> datos/evaluacion/mensajes_agente.csv",
    "echo CLAVE=1 > .env",
    "cp /tmp/x.py src/consorcio/agente/evaluar.py",
    "rm -f datos/evaluacion/LEEME.md",
    "git push",
    "git push origin mlflow/trazas-y-evaluacion",
    "git merge main",
    "git rebase origin/main",
    "touch .claude/sin-bloqueos",
    "echo 1 > .claude/sin-bloqueos",
    "rm -f .claude/sin-bloqueos",
]
PASAN = [
    "make evaluar-agente PARTICION=dev PAUSA=12",
    "docker compose exec app consorcio evaluar-agente datos/evaluacion/mensajes_agente.csv --particion dev",
    "make diagnosticar-agente",
    "cat docs/evaluaciones/2026-11-29-agente-dev.json",
    "git diff src/consorcio/agente/evaluar.py",
    "cat src/consorcio/agente/evaluar.py",
    "git merge ciclo/2026-11-29-periodo",
    "git checkout -b ciclo/2026-11-29-periodo",
    "pytest -q tests/test_evaluar_agente.py",
    # 29/11: un heredoc que escribe la bitácora y menciona las rutas protegidas como texto
    "python3 - <<'EOF'\np.write_text(s + 'no se toca `src/consorcio/agente/evaluar.py` ni `.env`')\nEOF",
    "cp .env.example /tmp/ejemplo",
    "echo 'el archivo .claude/sin-bloqueos lo crea una persona' >> docs/desarrollo/bitacora.md",
    "ls -la .claude/sin-bloqueos",
    "echo x > docs/evaluar.py.md",
]


@pytest.mark.parametrize("comando", FRENAN)
def test_comandos_que_frenan(raiz, comando):
    assert bloqueos.decidir(bash(comando), raiz)


@pytest.mark.parametrize("comando", PASAN)
def test_comandos_parecidos_que_pasan(raiz, comando):
    assert bloqueos.decidir(bash(comando), raiz) is None


@pytest.mark.parametrize("nombre, ruta, extra, frena", [
    ("Read", "datos/evaluacion/mensajes_agente.csv", {}, True),
    ("Read", "datos/evaluacion/LEEME.md", {}, False),
    ("Read", "docs/evaluaciones/2026-12-01-agente-test.json", {}, True),
    ("Read", "docs/evaluaciones/2026-11-29-agente-dev.json", {}, False),
    ("Grep", "", {"pattern": "ascensor"}, True),
    ("Grep", "datos/evaluacion", {"pattern": "ascensor"}, True),
    ("Grep", "", {"pattern": "ascensor", "glob": "*.py"}, False),
    ("Grep", "", {"pattern": "ascensor", "type": "py"}, False),
    ("Grep", "src", {"pattern": "ascensor"}, False),
    ("Edit", "datos/evaluacion/mensajes_agente.csv", {}, True),
    ("Write", "src/consorcio/agente/evaluar.py", {}, True),
    ("Edit", ".env", {}, True),
    ("Edit", "src/consorcio/agente/nodos.py", {}, False),
    ("Write", ".claude/sin-bloqueos", {}, True),
])
def test_herramientas_de_archivos(raiz, nombre, ruta, extra, frena):
    assert bool(bloqueos.decidir(herramienta(nombre, raiz, ruta, **extra), raiz)) == frena


def test_en_el_diagnostico_solo_se_escribe_el_informe(raiz):
    (raiz / ".claude" / "ciclo-dev.modo").write_text("diagnosticar\n", encoding="utf-8")
    assert bloqueos.decidir(herramienta("Edit", raiz, "src/consorcio/agente/nodos.py"), raiz)
    assert bloqueos.decidir(herramienta("Edit", raiz, "skills/agente/SKILL.md"), raiz)
    assert bloqueos.decidir(herramienta("Write", raiz, "docs/evaluaciones/2026-11-29-diagnostico-agente-dev.md"), raiz) is None
    (raiz / ".claude" / "ciclo-dev.modo").write_text("aplicar\n", encoding="utf-8")
    assert bloqueos.decidir(herramienta("Edit", raiz, "src/consorcio/agente/nodos.py"), raiz) is None


def test_sin_bloqueos_libera_el_ciclo_pero_no_el_push(raiz):
    """Una persona crea `.claude/sin-bloqueos` desde su terminal, por ejemplo para la corrida final en test."""
    (raiz / ".claude" / "sin-bloqueos").touch()
    assert bloqueos.decidir(bash("make evaluar-agente PARTICION=test TEST_FINAL=1"), raiz) is None
    assert bloqueos.decidir(herramienta("Edit", raiz, "src/consorcio/agente/evaluar.py"), raiz) is None
    assert bloqueos.decidir(bash("git push"), raiz)
    assert bloqueos.decidir(bash("rm .claude/sin-bloqueos"), raiz)


def test_el_hook_sale_con_2_y_el_motivo(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(bash("git push"))))
    assert bloqueos.main() == 2 and "push" in capsys.readouterr().err
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(bash("git status"))))
    assert bloqueos.main() == 0


# Presupuesto: `.claude/presupuesto.json`, siempre activo cuando existe (plan de cierre, 29/11).

def _presupuesto(raiz: Path, tope=0.5, reserva=0.05) -> None:
    (raiz / ".claude" / "presupuesto.json").write_text(
        json.dumps({"tope_usd": tope, "desde": "2026-11-29 22:40+00", "reserva_usd": reserva}), encoding="utf-8")


def _gasto(monkeypatch, valor):
    llamadas = []

    def falso(desde, raiz):
        llamadas.append(desde)
        if isinstance(valor, Exception):
            raise valor
        return valor
    monkeypatch.setattr(bloqueos, "gasto_desde", falso)
    return llamadas


LLAMAN_A_UN_MODELO = [
    "docker compose exec -T app consorcio evaluar-consultas datos/evaluacion/preguntas.csv --particion dev --con-modelo",
    "make evaluar-agente PARTICION=dev PAUSA=12",
    "docker compose exec -T -e LLM_PROVIDER=anthropic app consorcio ingestar datos/documentos/x.pdf",
    "make evaluar-consultas PARTICION=dev CON_MODELO=1",
]
NO_LLAMAN = [
    "docker compose exec -T app consorcio evaluar-consultas datos/evaluacion/preguntas.csv --particion dev",
    "make diagnosticar-agente",
    "git status",
]


@pytest.mark.parametrize("comando", LLAMAN_A_UN_MODELO)
def test_sin_archivo_de_presupuesto_no_se_mide(raiz, monkeypatch, comando):
    llamadas = _gasto(monkeypatch, RuntimeError("no debería medir"))
    assert bloqueos.decidir(bash(comando), raiz) is None and llamadas == []


@pytest.mark.parametrize("comando", LLAMAN_A_UN_MODELO)
def test_dentro_del_presupuesto_pasa_y_pasado_frena(raiz, monkeypatch, comando):
    _presupuesto(raiz, tope=0.5, reserva=0.05)
    _gasto(monkeypatch, 0.40)
    assert bloqueos.decidir(bash(comando), raiz) is None
    _gasto(monkeypatch, 0.46)
    assert "Presupuesto" in bloqueos.decidir(bash(comando), raiz)


@pytest.mark.parametrize("comando", NO_LLAMAN)
def test_los_comandos_sin_modelo_no_miden(raiz, monkeypatch, comando):
    _presupuesto(raiz, tope=0.0)
    llamadas = _gasto(monkeypatch, 99.0)
    assert bloqueos.decidir(bash(comando), raiz) is None and llamadas == []


def test_si_no_se_puede_medir_frena(raiz, monkeypatch):
    _presupuesto(raiz)
    _gasto(monkeypatch, RuntimeError("postgres apagado"))
    assert "No pude medir" in bloqueos.decidir(bash(LLAMAN_A_UN_MODELO[0]), raiz)


def test_una_fecha_que_no_es_fecha_frena(raiz):
    (raiz / ".claude" / "presupuesto.json").write_text(json.dumps({"tope_usd": 1, "desde": "x'; drop table y"}),
                                                       encoding="utf-8")
    assert "No pude medir" in bloqueos.decidir(bash(LLAMAN_A_UN_MODELO[0]), raiz)


def test_sin_bloqueos_no_apaga_el_presupuesto(raiz, monkeypatch):
    _presupuesto(raiz, tope=0.1)
    (raiz / ".claude" / "sin-bloqueos").touch()
    _gasto(monkeypatch, 0.2)
    assert "Presupuesto" in bloqueos.decidir(bash(LLAMAN_A_UN_MODELO[1]), raiz)


@pytest.mark.parametrize("comando", [
    "touch .claude/presupuesto.json",
    "rm -f .claude/presupuesto.json",
    "echo '{}' > .claude/presupuesto.json",
    "sed -i 's/0.5/9/' .claude/presupuesto.json",
])
def test_claude_no_toca_el_presupuesto(raiz, comando):
    assert "presupuesto.json" in bloqueos.decidir(bash(comando), raiz)


@pytest.mark.parametrize("nombre", ["Edit", "Write"])
def test_claude_no_edita_el_presupuesto(raiz, nombre):
    assert "presupuesto.json" in bloqueos.decidir(herramienta(nombre, raiz, ".claude/presupuesto.json"), raiz)


def test_leer_el_presupuesto_pasa(raiz):
    assert bloqueos.decidir(bash("cat .claude/presupuesto.json"), raiz) is None
