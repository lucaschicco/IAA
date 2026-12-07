"""`scripts/revisar_cambio.py`: casos 7 a 11 de `docs/desarrollo/2026-11-29-spec-ciclo-dev.md`, sobre
repos de git armados en `tmp_path`."""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("revisar_cambio", RAIZ / "scripts" / "revisar_cambio.py")
revisar_cambio = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(revisar_cambio)

SKILL = """---
name: agente
version: 0.1.4
---

| Versión | Cambio | Motivo |
|---|---|---|
| 0.1.2 | Presupuestos y obras van a `reglamento` | "¿Cuánto salió la obra?" iba a expensas |

## router

Elegí `intencion`.
"""
SET = ("id,particion,consorcio,usuario,conversacion,mensaje,intencion_esperada,resultado_esperado,debe_contener,estilo,nota\n"
       "4,dev,demo-palmeras,demo-prop-palmeras,,¿Cuánto salió el service del ascensor en julio?,expensas,respondida,,indirecto,\n"
       "20,test,demo-palmeras,demo-prop-palmeras,,¿Quién arregla el portón del garage?,reclamo,reclamo_pendiente,,indirecto,\n")


def git(raiz: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=raiz, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path) -> tuple[Path, str]:
    archivos = {
        "skills/agente/SKILL.md": SKILL,
        "datos/evaluacion/mensajes_agente.csv": SET,
        "src/consorcio/agente/evaluar.py": "REGLAS = []\n",
        "src/consorcio/agente/nodos.py": "def f():\n    return 1\n",
        "tests/test_viejo.py": "def test_uno():\n    assert 1 == 1\n",
        "docs/desarrollo/bitacora.md": "# Bitácora\n\n- 28/11 – algo.\n",
    }
    for ruta, contenido in archivos.items():
        (tmp_path / ruta).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / ruta).write_text(contenido, encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
    return tmp_path, git(tmp_path, "rev-parse", "HEAD").strip()


def editar(raiz: Path, ruta: str, viejo: str, nuevo: str) -> None:
    p = raiz / ruta
    p.write_text(p.read_text(encoding="utf-8").replace(viejo, nuevo), encoding="utf-8")


def anotar_bitacora(raiz: Path) -> None:
    with open(raiz / "docs/desarrollo/bitacora.md", "a", encoding="utf-8") as f:
        f.write("- 29/11 – cambio del ciclo.\n")


def test_sin_cambios_pasa(repo):
    raiz, base = repo
    assert revisar_cambio.revisar(raiz, base) == []


def test_agregar_un_test_pasa_y_cambiar_uno_viejo_no(repo):
    """Caso 7, también con el cambio commiteado y con un archivo de test nuevo sin agregar a git."""
    raiz, base = repo
    with open(raiz / "tests/test_viejo.py", "a", encoding="utf-8") as f:
        f.write("\n\ndef test_dos():\n    assert 2 == 2\n")
    (raiz / "tests/test_nuevo.py").write_text("def test_tres():\n    assert 3\n", encoding="utf-8")
    assert revisar_cambio.revisar(raiz, base) == []

    editar(raiz, "tests/test_viejo.py", "assert 1 == 1", "assert 1")
    git(raiz, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "cambio")
    motivos = revisar_cambio.revisar(raiz, base)
    assert len(motivos) == 1 and "tests/test_viejo.py" in motivos[0]


def test_borrar_un_test_no_pasa(repo):
    raiz, base = repo
    (raiz / "tests/test_viejo.py").unlink()
    assert "tests/test_viejo.py" in revisar_cambio.revisar(raiz, base)[0]


@pytest.mark.parametrize("ruta", ["datos/evaluacion/mensajes_agente.csv", "src/consorcio/agente/evaluar.py"])
def test_el_set_y_el_medidor_no_se_tocan(repo, ruta):
    """Caso 8."""
    raiz, base = repo
    with open(raiz / ruta, "a", encoding="utf-8") as f:
        f.write("x\n")
    assert any(ruta in m and "no se tocan" in m for m in revisar_cambio.revisar(raiz, base))


def test_copiar_un_mensaje_de_dev_al_skill_no_pasa(repo):
    """Caso 9: 5 palabras seguidas de un mensaje de dev, sin importar tildes ni mayúsculas, frenan; 4 no."""
    raiz, base = repo
    editar(raiz, "skills/agente/SKILL.md", "version: 0.1.4", "version: 0.1.5")
    anotar_bitacora(raiz)
    editar(raiz, "skills/agente/SKILL.md", "Elegí `intencion`.", "Elegí `intencion`. Un gasto como el del service del ascensor va a expensas.")
    assert revisar_cambio.revisar(raiz, base) == []  # "el service del ascensor": 4 palabras

    editar(raiz, "skills/agente/SKILL.md", "como el del service", "como CUANTO SALIÓ EL SERVICE DEL")
    motivos = revisar_cambio.revisar(raiz, base)
    assert len(motivos) == 1 and "5 palabras seguidas" in motivos[0]


def test_los_mensajes_de_test_no_se_usan(repo):
    """El script compara solo con dev: no lee ni expone los mensajes de test."""
    raiz, _ = repo
    assert revisar_cambio.mensajes_de_dev(raiz) == ["¿Cuánto salió el service del ascensor en julio?"]


def test_cambiar_el_skill_pide_version_y_bitacora(repo):
    """Caso 10."""
    raiz, base = repo
    editar(raiz, "skills/agente/SKILL.md", "Elegí `intencion`.", "Elegí `intencion` con cuidado.")
    motivos = revisar_cambio.revisar(raiz, base)
    assert any("version" in m for m in motivos) and any("bitacora" in m for m in motivos)

    editar(raiz, "skills/agente/SKILL.md", "version: 0.1.4", "version: 0.1.5")
    anotar_bitacora(raiz)
    assert revisar_cambio.revisar(raiz, base) == []


def test_borrar_una_regla_con_historia_no_pasa(repo):
    """Caso 11: borrar o cambiar una fila de la tabla de versiones."""
    raiz, base = repo
    editar(raiz, "skills/agente/SKILL.md", "version: 0.1.4", "version: 0.1.5")
    anotar_bitacora(raiz)
    editar(raiz, "skills/agente/SKILL.md", "van a `reglamento`", "van a `reglamento`, salvo servicios")
    assert any("tabla de versiones" in m for m in revisar_cambio.revisar(raiz, base))


def test_la_salida_del_comando(repo, capsys):
    raiz, base = repo
    assert revisar_cambio.main(["--base", base, "--raiz", str(raiz)]) == 0
    (raiz / "src/consorcio/agente/evaluar.py").write_text("REGLAS = [1]\n", encoding="utf-8")
    assert revisar_cambio.main(["--base", base, "--raiz", str(raiz)]) == 1
    assert capsys.readouterr().out.splitlines()[-1].startswith("NO: src/consorcio/agente/evaluar.py")
