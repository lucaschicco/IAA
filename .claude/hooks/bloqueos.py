"""Hook `PreToolUse` de Claude Code para el ciclo de dev: frena por código lo que no se puede hacer.

Spec: `docs/evaluaciones/2026-11-29-spec-ciclo-dev.md`. Se registra solo en `.claude/settings.local.json`
de quien lo quiera (no se commitea), así no se les impone a los demás integrantes.

Siempre:
- `git push`, y `git merge` o `git rebase` sobre `main`.
- Tocar `.claude/sin-bloqueos` o `.claude/presupuesto.json`: los crea, cambia o borra una persona.
- Presupuesto: si existe `.claude/presupuesto.json` (`{"tope_usd": 0.5, "desde": "2026-11-29 22:40+00",
  "reserva_usd": 0.05}`), un comando que puede llamar a un modelo pasa solo si el gasto de `gastos_modelo`
  desde `desde`, más la reserva de una corrida, no supera el tope. Si no se puede medir el gasto, frena. No
  lo apaga `.claude/sin-bloqueos`. Mide antes de correr: una corrida que se pasa en el medio no se corta.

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
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent.parent
SIN_BLOQUEOS = ".claude/sin-bloqueos"
PRESUPUESTO = ".claude/presupuesto.json"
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
TOCA_PRESUPUESTO = re.compile(r"(?:\btouch\s+|\brm\s+(?:-\w+\s+)*|>>?\s*|\btee\s+(?:-a\s+)?|\bsed\s+-i\b[^|;&]*?\s"
                              r"|\b(?:mv|cp|ln)\s+(?:-\w+\s+)*(?:\S+\s+)?)\S*presupuesto\.json\b")
# Comandos que pueden llamar a un modelo. `diagnosticar-agente`, `expensas` y `evaluar-consultas` sin modelo no.
LLAMA_A_UN_MODELO = re.compile(
    r"\bconsorcio\s+(?:evaluar-agente|ingestar|preguntar|bot)\b"
    r"|\bconsorcio\s+evaluar-consultas\b.*--con-modelo"
    r"|\bmake\s+(?:evaluar-agente|ingestar|preguntar|bot|web)\b"
    r"|\bmake\s+evaluar-consultas\b.*\bCON_MODELO="
    r"|\buvicorn\b.*consorcio\.web")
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


def gasto_desde(desde: str, raiz: Path) -> float:
    """USD de `gastos_modelo` desde `desde`, leídos de Postgres por Compose. Si falla, lanza la excepción."""
    consulta = f"select coalesce(sum(costo_usd), 0) from gastos_modelo where creado_en >= {_literal(desde)}"
    salida = subprocess.run(
        ["docker", "compose", "-p", "iaa", "exec", "-T", "postgres", "psql", "-U", "consorcio", "-d", "consorcio",
         "-tAc", consulta], cwd=raiz, capture_output=True, text=True, timeout=30, check=True).stdout
    return float(salida.strip())


def _literal(texto: str) -> str:
    if not re.fullmatch(r"[0-9: +\-T.]+", texto):
        raise ValueError(f"fecha inválida en {PRESUPUESTO}: {texto!r}")
    return f"'{texto}'"


def _excede_presupuesto(raiz: Path) -> str | None:
    archivo = raiz / PRESUPUESTO
    if not archivo.exists():
        return None
    try:
        conf = json.loads(archivo.read_text(encoding="utf-8"))
        tope, desde = float(conf["tope_usd"]), str(conf["desde"])
        reserva = float(conf.get("reserva_usd", 0.05))
        gasto = gasto_desde(desde, raiz)
    except Exception as e:  # sin medir no se gasta
        return f"No pude medir el gasto contra {PRESUPUESTO} ({type(e).__name__}: {e}). Frena hasta que se pueda."
    if gasto + reserva > tope:
        return (f"Presupuesto: van {gasto:.4f} USD desde {desde}; con la reserva de {reserva:.2f} se pasaría del "
                f"tope de {tope:.2f}. Lo sube o lo cierra una persona en {PRESUPUESTO}.")
    return None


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
            if TOCA_PRESUPUESTO.search(seg):
                return f"{PRESUPUESTO} lo crea o lo cambia una persona, desde su terminal."
            if LLAMA_A_UN_MODELO.search(seg):
                motivo = _excede_presupuesto(raiz)
                if motivo:
                    return motivo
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
    if herramienta in EDITAN and rel == PRESUPUESTO:
        return f"{PRESUPUESTO} lo crea o lo cambia una persona, desde su terminal."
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
