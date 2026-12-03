"""Después de exportar: (1) el texto que arma Ollama con think: false es el mismo que vio el modelo al entrenar,
y (2) /api/chat con `format` (el schema de SalidaRouter) devuelve un JSON válido. Corre en el contenedor `app`:
    docker compose -p iaa exec -T app python experimentos/lora-router/entrenar/probar.py [nombre]

Ollama no muestra el prompt que arma, así que se compara por dos lados con temperatura 0:
- /api/generate con raw=true y el prompt de apply_chat_template (sin template de Ollama), y
- /api/chat con los mismos system y user (con el template que arma Ollama).
Si los dos cuentan los mismos tokens de entrada que el tokenizador de HF y generan lo mismo, la plantilla coincide."""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from consorcio.agente.esquemas import SalidaRouter

OLLAMA = os.environ.get("BENCH_OLLAMA", "http://ollama:11434")
MODELO = os.environ.get("MODELO_OLLAMA", "qwen3-1.7b-lora-router")
OPCIONES = {"temperature": 0, "seed": 0, "num_ctx": 8192, "num_predict": 400}


def pedir(ruta: str, cuerpo: dict) -> dict:
    # keep_alive 0: descarga el modelo después, para que la caché de prompts no achique prompt_eval_count
    cuerpo = {"model": MODELO, "stream": False, "options": OPCIONES, "keep_alive": 0, **cuerpo}
    req = urllib.request.Request(f"{OLLAMA}{ruta}", json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)


def main() -> None:
    nombre = sys.argv[1] if len(sys.argv) > 1 else "completo"
    p = json.loads((Path("datos/procesados/lora-router") / nombre / "plantilla.json").read_text(encoding="utf-8"))
    mensajes = [{"role": "system", "content": p["system"]}, {"role": "user", "content": p["user"]}]

    crudo = pedir("/api/generate", {"prompt": p["prompt_hf"], "raw": True})
    chat = pedir("/api/chat", {"messages": mensajes, "think": False})
    t0 = time.perf_counter()
    forzado = pedir("/api/chat", {"messages": mensajes, "think": False, "format": SalidaRouter.model_json_schema()})
    segundos = time.perf_counter() - t0

    print(f"tokens de entrada: HF {p['tokens_prompt_hf']}, raw {crudo['prompt_eval_count']}, "
          f"chat {chat['prompt_eval_count']}")
    print("salida raw: ", crudo["response"][:300])
    print("salida chat:", chat["message"]["content"][:300])
    misma = (p["tokens_prompt_hf"] == crudo["prompt_eval_count"] == chat["prompt_eval_count"]
             and crudo["response"].strip() == chat["message"]["content"].strip())
    print("PLANTILLA COINCIDE" if misma else "PLANTILLA DISTINTA")

    contenido = forzado["message"]["content"]
    print(f"con format ({segundos:.1f} s, razonamiento {len(forzado['message'].get('thinking') or '')} chars):",
          contenido)
    salida = SalidaRouter.model_validate_json(contenido)  # levanta si no valida
    print("JSON VÁLIDO:", salida.model_dump(exclude_defaults=True))
    sys.exit(0 if misma else 1)


if __name__ == "__main__":
    main()
