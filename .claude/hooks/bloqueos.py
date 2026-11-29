"""Hook `PreToolUse` de Claude Code para el ciclo de dev: frena por código lo que no se puede hacer.

Spec: `docs/evaluaciones/2026-11-29-spec-ciclo-dev.md`. Se registra solo en `.claude/settings.local.json`
de quien lo quiera (no se commitea), así no se les impone a los demás integrantes.

Siempre:
- `git push`, y `git merge` o `git rebase` sobre `main`.
- Tocar `.claude/sin-bloqueos`: lo crea o lo borra una persona, desde su terminal.

Bloqueos del ciclo, prendidos salvo que exista `.claude/sin-bloqueos`:
- correr test (`--test-final`, `TEST_FINAL`, `--particion test`, `PARTICION=test`);
- leer `datos/evaluacion/mensajes_agente.csv` (salvo para correr `evaluar-agente`) o una corrida de test;
- editar `datos/evaluacion/`, `src/consorcio/agente/evaluar.py` o `.env`;
- con `.claude/ciclo-dev.modo` en `diagnosticar`, editar cualquier archivo que no sea el informe del
  diagnóstico.

Es una barrera contra errores, no un sandbox: un comando armado para esquivarla podría pasar.
Sale con código 2 y el motivo por stderr, que Claude Code le muestra al modelo.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
SIN_BLOQUEOS = ".claude/sin-bloqueos"
MODO = ".claude/ciclo-dev.modo"
SET_AGENTE = "datos/evaluacion/mensajes_agente.csv"
PROTEGIDOS = ("datos/evaluacion/", "src/consorcio/agente/evaluar.py", ".env")
INFORME_DIAGNOSTICO = re.compile(r"^docs/evaluaciones/\d{4}-\d{2}-\d{2}-diagnostico-agente-dev\.md$")
CORRIDA_TEST = re.compile(r"agente-test[^/\s]*\.json")
CORRER_TEST = re.compile(r"--test-final|\bTEST_FINAL\b|--particion[ =]test\b|\bPARTICION=test\b")
# Una escritura cuyo destino es un archivo protegido: `> x`, `>> x`, `tee x`, `sed -i … x`, `rm x`, `mv/cp a x`.
# Mencionar la ruta en un texto (un heredoc que escribe la bitácora) no cuenta.
_DESTINO = r"['\"]?(?:\./)?(?:{ruta})(?![\w.-])"
_ESCRITURAS = (r">>?\s*", r"\btee\s+(?:-a\s+)?", r"\bsed\s+-i\b[^|;&]*?\s", r"\b(?:rm|truncate)\s+(?:-\w+\s+)*",
               r"\b(?:mv|cp)\s+(?:-\w+\s+)*\S+\s+")
ESCRIBE_PROTEGIDO = re.compile("|".join(
    e + _DESTINO.format(ruta="|".join(re.escape(p) + (r"\S*" if p.endswith("/") else "") for p in
                                      ("datos/evaluacion/", "src/consorcio/agente/evaluar.py", ".env")))
    for e in _ESCRITURAS))
TOCA_SIN_BLOQUEOS = re.compile(r"(?:\btouch\s+|\brm\s+(?:-\w+\s+)*|>>?\s*|\btee\s+(?:-a\s+)?|\b(?:mv|cp|ln)\s+(?:-\w+\s+)*(?:\S+\s+)?)"
                               r"\S*sin-bloqueos\b")
EDITAN = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def _relativa(ruta: str, cwd: str | None, raiz: Path) -> str:
    p = Path(ruta)
    if not p.is_absolute():
        p = Path(cwd or raiz) / p
    try:
        return p.resolve().relative_to(raiz.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def _protegida(rel: str) -> bool:
    return any(rel == p or rel.startswith(p) for p in PROTEGIDOS)


def _abarca_el_set(rel: str, datos: dict) -> bool:
    """Un Grep sobre la raíz, `datos/` o `datos/evaluacion/` lee el CSV, salvo que `glob` o `type` lo dejen afuera."""
    rel = "" if rel in (".", "") else rel.rstrip("/")
    if rel and not SET_AGENTE.startswith(rel + "/"):
        return False
    filtro = datos.get("glob") or ""
    if datos.get("type") and datos["type"] != "csv":
        return False
    return not filtro or filtro.endswith(".csv") or filtro in ("*", "**", "**/*")


def _segmentos(comando: str) -> list[str]:
    return [s.strip() for s in re.split(r"&&|\|\||;|\||\n", comando) if s.strip()]


def decidir(entrada: dict, raiz: Path = RAIZ) -> str | None:
    """El motivo para frenar la herramienta, o None si puede seguir."""
    herramienta = entrada.get("tool_name", "")
    datos = entrada.get("tool_input") or {}
    cwd = entrada.get("cwd")
    libre = (raiz / SIN_BLOQUEOS).exists()
    modo = (raiz / MODO).read_text(encoding="utf-8").strip() if (raiz / MODO).exists() else ""

    if herramienta == "Bash":
        comando = datos.get("command", "")
        for seg in _segmentos(comando):
            if re.search(r"\bgit\s+push\b", seg):
                return "El push lo hace una persona, no el ciclo."
            if re.search(r"\bgit\s+(merge|rebase)\b.*\bmain\b", seg):
                return "Nada de merge ni rebase sobre main desde el ciclo."
            if TOCA_SIN_BLOQUEOS.search(seg):
                return f"{SIN_BLOQUEOS} lo crea o lo borra una persona, desde su terminal."
            if libre:
                continue
            if CORRER_TEST.search(seg):
                return "Test se corre una sola vez y a propósito, fuera del ciclo (regla 5 del plan)."
            if SET_AGENTE in seg and "evaluar-agente" not in seg:
                return "El set completo tiene los mensajes de test: el ciclo trabaja con el JSON de dev y el diagnóstico."
            if CORRIDA_TEST.search(seg):
                return "Las corridas de test no se miran para ajustar."
            if ESCRIBE_PROTEGIDO.search(seg):
                return "El set, el medidor y .env no se tocan en el ciclo."
        return None

    ruta = datos.get("file_path") or datos.get("notebook_path") or datos.get("path") or ""
    rel = _relativa(ruta, cwd, raiz) if ruta else ""
    if herramienta in EDITAN and rel == SIN_BLOQUEOS:
        return f"{SIN_BLOQUEOS} lo crea o lo borra una persona, desde su terminal."
    if libre:
        return None
    if herramienta in ("Read", "Grep") and (rel == SET_AGENTE or CORRIDA_TEST.search(rel)):
        return "El set completo y las corridas de test no se leen en el ciclo."
    if herramienta == "Grep" and _abarca_el_set(rel or _relativa(cwd or str(raiz), None, raiz), datos):
        return ("Esa búsqueda abarca el set completo, que tiene los mensajes de test: "
                "acotala con `glob` o `type` a otros archivos.")
    if herramienta in EDITAN:
        if _protegida(rel):
            return "El set, el medidor y .env no se tocan en el ciclo."
        if modo == "diagnosticar" and not INFORME_DIAGNOSTICO.match(rel) and rel != MODO:
            return "En el diagnóstico solo se escribe el informe: los cambios se proponen, no se aplican."
    return None


def main() -> int:
    try:
        entrada = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    motivo = decidir(entrada)
    if motivo:
        print(f"Bloqueado por .claude/hooks/bloqueos.py: {motivo}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
