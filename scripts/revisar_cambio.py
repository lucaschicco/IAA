"""Revisión automática del diff de un cambio del ciclo de dev, antes de commitearlo.

Spec: `docs/desarrollo/2026-11-29-spec-ciclo-dev.md`. Compara el árbol de trabajo (lo commiteado, lo que
no y los archivos nuevos) contra `--base` y falla si el cambio:

- modifica o borra una línea de un test existente (agregar tests sí se puede);
- toca las etiquetas del set (`datos/evaluacion/`) o el medidor (`agente/evaluar.py`, con el router de
  palabras);
- borra o cambia una fila de la tabla de versiones de un skill;
- copia en un skill 5 palabras seguidas de un mensaje de dev;
- cambia un `SKILL.md` sin subir su `version:` o sin una entrada nueva en `docs/desarrollo/bitacora.md`.

Solo biblioteca estándar: corre igual en el Codespace y en el contenedor.

    python scripts/revisar_cambio.py --base <commit>      # 0 si pasa, 1 con los motivos
"""
from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

PROTEGIDOS = ("datos/evaluacion/", "src/consorcio/agente/evaluar.py")
SET_AGENTE = "datos/evaluacion/mensajes_agente.csv"
FILA_VERSION = re.compile(r"^\|\s*\d+\.\d+\.\d+\s*\|")
PALABRAS_SEGUIDAS = 5


def _git(raiz: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=raiz, check=True, capture_output=True, text=True).stdout


def normalizar(texto: str) -> str:
    """Como `consorcio.texto.normalizar`: minúsculas, sin acentos, solo letras, números y espacios."""
    t = unicodedata.normalize("NFKD", texto or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9ñ\s]", " ", t).split())


def cambios(raiz: Path, base: str) -> dict[str, dict]:
    """Por archivo: estado (A, M, D) y las líneas agregadas y quitadas, contra el árbol de trabajo."""
    salida: dict[str, dict] = {}
    for linea in _git(raiz, "diff", "--name-status", "--no-renames", base).splitlines():
        estado, ruta = linea.split("\t", 1)
        salida[ruta] = {"estado": estado[0], "mas": [], "menos": []}
    for ruta in _git(raiz, "ls-files", "--others", "--exclude-standard").splitlines():
        salida[ruta] = {"estado": "A", "mas": (raiz / ruta).read_text(encoding="utf-8", errors="replace").splitlines(),
                        "menos": []}
    for ruta, c in salida.items():
        if c["estado"] == "A" and c["mas"]:
            continue
        for linea in _git(raiz, "diff", "--no-renames", "-U0", base, "--", ruta).splitlines():
            if linea.startswith("+") and not linea.startswith("+++"):
                c["mas"].append(linea[1:])
            elif linea.startswith("-") and not linea.startswith("---"):
                c["menos"].append(linea[1:])
    return salida


def mensajes_de_dev(raiz: Path) -> list[str]:
    ruta = raiz / SET_AGENTE
    if not ruta.exists():
        return []
    with open(ruta, encoding="utf-8") as f:
        return [r["mensaje"] for r in csv.DictReader(f) if r.get("particion") == "dev"]


def _secuencias(texto: str, n: int = PALABRAS_SEGUIDAS) -> set[tuple[str, ...]]:
    palabras = normalizar(texto).split()
    return {tuple(palabras[i:i + n]) for i in range(len(palabras) - n + 1)}


def revisar(raiz: Path, base: str) -> list[str]:
    motivos: list[str] = []
    todo = cambios(raiz, base)
    secuencias_dev = set().union(*(_secuencias(m) for m in mensajes_de_dev(raiz))) if mensajes_de_dev(raiz) else set()

    for ruta, c in sorted(todo.items()):
        if any(ruta == p or ruta.startswith(p) for p in PROTEGIDOS):
            motivos.append(f"{ruta}: el set y el medidor no se tocan en el ciclo")
        if ruta.startswith("tests/") and c["estado"] in ("M", "D"):
            if c["estado"] == "D" or c["menos"]:
                motivos.append(f"{ruta}: modifica o borra líneas de un test existente; solo se pueden agregar tests")
        if ruta.startswith("skills/"):
            if any(FILA_VERSION.match(linea) for linea in c["menos"]):
                motivos.append(f"{ruta}: borra o cambia una fila de la tabla de versiones")
            agregado = " ".join(c["mas"])
            copiadas = _secuencias(agregado) & secuencias_dev
            if copiadas:
                ejemplo = " ".join(sorted(copiadas)[0])
                motivos.append(f"{ruta}: copia {PALABRAS_SEGUIDAS} palabras seguidas de un mensaje de dev («{ejemplo}»)")
            if ruta.endswith("SKILL.md") and c["estado"] == "M":
                version_vieja = [linea for linea in c["menos"] if linea.startswith("version:")]
                version_nueva = [linea for linea in c["mas"] if linea.startswith("version:")]
                if not version_nueva or version_nueva == version_vieja:
                    motivos.append(f"{ruta}: cambia el skill sin subir `version:`")
                if not todo.get("docs/desarrollo/bitacora.md", {}).get("mas"):
                    motivos.append(f"{ruta}: cambia el skill sin una entrada nueva en docs/desarrollo/bitacora.md")
    return motivos


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--base", required=True, help="commit desde el que arrancó el cambio")
    p.add_argument("--raiz", default=".", help="raíz del repo")
    args = p.parse_args(argv)
    motivos = revisar(Path(args.raiz), args.base)
    for m in motivos:
        print(f"NO: {m}")
    if not motivos:
        print("ok: el cambio pasa la revisión")
    return 1 if motivos else 0


if __name__ == "__main__":
    sys.exit(main())
