"""Una configuración del benchmark: modelo × variante × tarea × partición.

Plan: docs/evaluaciones/2026-11-28-plan-benchmark-modelos.md. Corre dentro del contenedor `app`:

    MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T app python experimentos/benchmark/correr.py \
        --config qwen3-1.7b --variante prompt --tarea consulta --particion dev

No toca `src/`: reemplaza por monkeypatch, solo en este proceso,
- `invocar_estructurado` en los grafos de consulta y agente, para registrar cada llamada con sus tres niveles
  de formato (parsea, valida, y después, al comparar, acierta);
- `llm.invocar_texto`, solo para los modelos de Ollama: los llama por la API nativa (`/api/chat`) y no por la
  compatible con OpenAI, para fijar `think`, `num_ctx` y `temperature`, y para pasar el schema como `format`
  en la variante forzada. El resto del camino (el prompt del skill, las instrucciones de formato y el parseo
  de `_estructurado_por_prompt`) es el de producción.
"""
from __future__ import annotations

import argparse
import contextvars
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

RAIZ = Path(__file__).resolve().parents[2]
SALIDA = RAIZ / "docs" / "evaluaciones" / "benchmark"
PREGUNTAS = RAIZ / "datos" / "evaluacion" / "preguntas_benchmark.csv"
MENSAJES = RAIZ / "datos" / "evaluacion" / os.environ.get("BENCH_MENSAJES", "mensajes_agente.csv")
if "BENCH_MENSAJES" in os.environ:  # otro set de mensajes (el del experimento LoRA): sus resultados van aparte
    SALIDA = RAIZ / "docs" / "evaluaciones" / "lora-router"
CONSORCIO = "mercedes-274"
OLLAMA = os.environ.get("BENCH_OLLAMA", "http://ollama:11434")
# Las salidas de la consulta y del router no pasan de unos cientos de tokens. Producción usa 16.000: en CPU, un
# bucle con ese tope tarda decenas de minutos sin cambiar el resultado (la llamada igual falla)
MAX_TOKENS = 2048
# llama.cpp lanza un hilo por cada 2 núcleos que ve (8 de 16), no por los del límite del contenedor: con 4 CPUs
# los hilos se pelean por la cuota y la lectura de la entrada cae 4 a 5 veces (medido el 28/11). En la VM, lo mismo
HILOS = int(os.environ.get("OLLAMA_CPUS", "4"))
NUM_CTX = 16384  # la consulta más larga lleva unos 10.400 tokens de entrada (28/11), más la salida
TOPE_USD = 25.0

# Etiqueta de Ollama de cada modelo local. gemma3:270m es la de la librería de Ollama, no un GGUF de Hugging Face
CONFIGS: dict[str, dict] = {
    "haiku": {"proveedor": "anthropic", "modelo": "claude-haiku-5-5", "parametros_b": None},
    "qwen3-1.7b": {"proveedor": "ollama", "modelo": "hf.co/unsloth/Qwen3-1.7B-GGUF:Q4_K_M", "parametros_b": 1.7, "think": False},
    # El LoRA del router (experimentos/lora-router), exportado a Q4_K_M y creado en Ollama con ese nombre
    "qwen3-1.7b-lora": {"proveedor": "ollama", "modelo": "qwen3-1.7b-lora-router", "parametros_b": 1.7, "think": False},
    # Cuantizaciones del mismo adaptador y el base por el mismo camino (experimentos/lora-router/papers/cuantizar.sh)
    "qwen3-1.7b-lora-imat": {"proveedor": "ollama", "modelo": "qwen3-1.7b-lora-router-imat", "parametros_b": 1.7, "think": False},
    # Control de la imatrix (papers/cuantizar_calibracion.sh): otras muestras del dominio y texto genérico
    **{f"qwen3-1.7b-lora-imat-{v}": {"proveedor": "ollama", "modelo": f"qwen3-1.7b-lora-router-imat-{v}", "parametros_b": 1.7,
                                     "think": False} for v in ("dominio-1", "dominio-2", "generico")},
    "qwen3-1.7b-lora-q8": {"proveedor": "ollama", "modelo": "qwen3-1.7b-lora-router-q8", "parametros_b": 1.7, "think": False},
    "qwen3-1.7b-propio": {"proveedor": "ollama", "modelo": "qwen3-1.7b-base-propio", "parametros_b": 1.7, "think": False},
    "qwen3-0.6b": {"proveedor": "ollama", "modelo": "hf.co/unsloth/Qwen3-0.6B-GGUF:Q4_K_M", "parametros_b": 0.6, "think": False},
    "lfm2-700m": {"proveedor": "ollama", "modelo": "hf.co/LiquidAI/LFM2-700M-GGUF:Q4_K_M", "parametros_b": 0.7, "think": None},
    "lfm2-350m": {"proveedor": "ollama", "modelo": "hf.co/LiquidAI/LFM2-350M-GGUF:Q4_K_M", "parametros_b": 0.35, "think": None},
    "gemma3-270m": {"proveedor": "ollama", "modelo": "gemma3:270m", "parametros_b": 0.27, "think": None},
}

LLAMADAS: list[dict] = []
_item = contextvars.ContextVar("item", default=None)  # pregunta o mensaje que se está corriendo
_esquema = contextvars.ContextVar("esquema", default=None)


def _configurar_entorno(cfg: dict) -> None:
    """Antes de importar `consorcio`: la config se lee una vez, al importar."""
    os.environ["LLM_PROVIDER"] = cfg["proveedor"]
    os.environ["LLM_MODEL"] = cfg["modelo"]
    if cfg["proveedor"] == "ollama":
        os.environ["OLLAMA_BASE_URL"] = f"{OLLAMA}/v1"
        os.environ.setdefault("OLLAMA_API_KEY", "ollama")


def _ollama_texto(cfg: dict, forzada: bool):
    from consorcio import llm

    def invocar_texto(contador, nodo, sistema, usuario, modelo=None, max_tokens=None):
        contador.verificar_presupuesto()
        cuerpo = {
            "model": cfg["modelo"], "stream": False,
            "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
            "options": {"temperature": 0, "num_ctx": NUM_CTX, "num_predict": MAX_TOKENS, "seed": 0,
                        "num_thread": HILOS},
        }
        if cfg.get("think") is not None:
            cuerpo["think"] = cfg["think"]
        if forzada and _esquema.get() is not None:
            cuerpo["format"] = _esquema.get().model_json_schema()
            if UNIDAD_MAX and "unidad" in cuerpo["format"]["properties"]:
                # Acota unidad en la gramática, no en pydantic. Ollama 0.40 ignora pattern siempre y maxLength dentro
                # de anyOf (papers/gramatica.py): va como tipo lista, sin anyOf
                cuerpo["format"]["properties"]["unidad"] = {"type": ["string", "null"], "maxLength": UNIDAD_MAX, "default": None}
        if LOGPROBS:
            cuerpo |= {"logprobs": True, "top_logprobs": 5}
        t0 = time.perf_counter()
        pedido = urllib.request.Request(f"{OLLAMA}/api/chat", json.dumps(cuerpo).encode(),
                                        {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(pedido, timeout=900) as r:
                resp = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 500:  # un 400 es configuración (p. ej. contexto corto): tiene que cortar la corrida
                raise
            # El runner del modelo se cayó en esta pregunta: cuenta como falla del modelo, no de la corrida
            LLAMADAS.append({"item": _item.get(), "nodo": nodo, "segundos": round(time.perf_counter() - t0, 2),
                             "done_reason": "error_500"})
            raise ValueError(f"Ollama 500: {e.read()[:200]!r}") from e
        segundos = time.perf_counter() - t0
        uso = {"input_tokens": resp.get("prompt_eval_count", 0), "output_tokens": resp.get("eval_count", 0)}
        contador.registrar(nodo, cfg["modelo"], uso, segundos)
        LLAMADAS.append({
            "item": _item.get(), "nodo": nodo, "segundos": round(segundos, 2), "done_reason": resp.get("done_reason"),
            "tokens_entrada": uso["input_tokens"], "tokens_salida": uso["output_tokens"],
            "tokens_por_segundo": round(resp["eval_count"] / (resp["eval_duration"] / 1e9), 1)
            if resp.get("eval_duration") else None,
            "razonamiento_chars": len(resp["message"].get("thinking") or ""),
        } | ({"senales_intencion": _senales(resp.get("logprobs") or [])} if LOGPROBS else {}))
        return resp["message"].get("content") or ""

    llm.invocar_texto = invocar_texto


UNIDAD_MAX = int(os.environ.get("BENCH_UNIDAD_MAX", "0"))  # 0: el schema de producción tal cual
LOGPROBS = os.environ.get("BENCH_LOGPROBS") == "1"


def _senales(logprobs: list[dict]) -> dict | None:
    """Confianza, margen y entropía (sobre el top 5) del primer token del valor de `intencion`."""
    import math

    texto = ""
    for t in logprobs:
        if texto.replace(" ", "").endswith('"intencion":"'):
            p = [math.exp(x["logprob"]) for x in t["top_logprobs"]]
            return {"token": t["token"], "confianza": round(p[0], 4), "margen": round(p[0] - (p[1] if len(p) > 1 else 0), 4),
                    "entropia": round(-sum(x * math.log(x) for x in p if x > 0), 4)}
        texto += t["token"]
    return None


def _guardar_entrada(nodo: str, usuario: str, salida) -> None:
    """Con BENCH_ENTRADAS, guarda cada entrada y su salida (ejemplos para DSPy). Lleva texto de documentos reales:
    va a datos/procesados/, que está ignorada por git."""
    if not os.environ.get("BENCH_ENTRADAS"):
        return
    ruta = RAIZ / "datos" / "procesados" / "benchmark" / os.environ["BENCH_ENTRADAS"]
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "a", encoding="utf-8") as f:
        f.write(json.dumps({"nodo": nodo, "item": _item.get(), "usuario": usuario, "salida": salida.model_dump()},
                           ensure_ascii=False) + "\n")


def _envolver_estructurado():
    """Registra los niveles (a) parsea y (b) valida de cada llamada estructurada, sin cambiar qué devuelve."""
    from consorcio import llm
    from consorcio.agente import grafo as grafo_agente
    from consorcio.consulta import grafo as grafo_consulta

    original = llm.invocar_estructurado

    def invocar_estructurado(contador, nodo, sistema, usuario, esquema, modelo=None):
        global GASTO
        if GASTO > TOPE_USD:
            raise SystemExit(f"Tope del benchmark: más de US$ {TOPE_USD}")
        if nodo == "extraer" and EXTRAER["como"] == "reranker":
            import reranker

            salida, segundos, puntajes = reranker.extraer(usuario)
            LLAMADAS.append({"item": _item.get(), "nodo": nodo, "modelo": reranker.MODELO, "segundos": round(segundos, 3),
                             "puntajes_top5": puntajes, "parsea": True, "valida": True, "error": None})
            return salida
        n, antes = len(LLAMADAS), len(contador.llamadas)
        token = _esquema.set(esquema)
        registro = {"item": _item.get(), "nodo": nodo, "parsea": True, "valida": True, "error": None}
        try:
            salida = original(contador, nodo, sistema, usuario, esquema, modelo)
            _guardar_entrada(nodo, usuario, salida)
            return salida
        except Exception as e:
            causa = e.__cause__
            registro["valida"] = False
            # Por prompt: la causa dice si parseó el JSON y no pasó pydantic. Con tool calling (Haiku) no se sabe
            registro["parsea"] = isinstance(causa, ValidationError) if causa else None
            registro["error"] = str(e)[:300]
            raise
        finally:
            _esquema.reset(token)
            if len(LLAMADAS) > n:  # Ollama: completa el registro de transporte de esta misma llamada
                LLAMADAS[-1].update({k: v for k, v in registro.items() if k not in ("item", "nodo")})
            else:  # proveedor de la API: transporte de producción, los números salen del Contador
                nuevas = contador.llamadas[antes:]
                if nuevas:
                    registro |= {"segundos": nuevas[-1].segundos, "tokens_entrada": nuevas[-1].tokens_entrada,
                                 "tokens_salida": nuevas[-1].tokens_salida, "costo_usd": nuevas[-1].costo_usd}
                LLAMADAS.append(registro)
            GASTO += sum(c.costo_usd or 0 for c in contador.llamadas[antes:])

    grafo_consulta.invocar_estructurado = invocar_estructurado
    grafo_agente.invocar_estructurado = invocar_estructurado


EXTRAER = {"como": "llm"}  # o "reranker": la vía sin chat para `extraer`
GASTO = 0.0  # USD de la corrida entera, para el tope


def _marcar_item(modulo, nombre: str, clave):
    original = getattr(modulo, nombre)

    def envuelta(*a, **kw):
        token = _item.set(clave(*a, **kw))
        try:
            return original(*a, **kw)
        finally:
            _item.reset(token)

    setattr(modulo, nombre, envuelta)


def _sin_excepcion(modulo, nombre: str):
    """`preguntar` lanza ValueError si `redactar` devuelve un JSON inválido (en `atender` se captura). Acá cuenta
    como derivada con error, para que una falla no corte la corrida y quede medida."""
    original = getattr(modulo, nombre)

    def envuelta(*a, **kw):
        try:
            return original(*a, **kw)
        except ValueError as e:  # solo el JSON inválido; un 401 o un import roto tienen que cortar la corrida
            return {"derivada": True, "verificada": False, "motivo": f"excepcion: {str(e)[:200]}", "error": True,
                    "respuesta": None, "fuente": None, "costo": None, "segundos": None}

    setattr(modulo, nombre, envuelta)


def correr_consulta(particion: str, limite: int | None) -> dict:
    from consorcio.consulta import evaluar
    from consorcio.consulta import grafo as grafo_consulta
    from consorcio.consulta.buscador import buscar_secciones

    _sin_excepcion(grafo_consulta, "preguntar")
    _marcar_item(grafo_consulta, "preguntar", lambda pregunta, *a, **kw: pregunta)
    with open(PREGUNTAS, encoding="utf-8") as f:
        preguntas = [q for q in csv.DictReader(f) if q["particion"] == particion][:limite]
    res = evaluar.evaluar_generacion(preguntas, consorcio_id=CONSORCIO)
    por_texto = {q["pregunta"]: q for q in preguntas}
    for fila in res["detalle"]:
        q = por_texto[fila["pregunta"]]
        fila["tipo"] = q["tipo"]
        # La búsqueda no usa el modelo: es la misma en todas las configuraciones y separa sus fallas de las del modelo
        fila["busqueda_acierta"] = not evaluar.debe_derivar(q) and any(
            evaluar.es_acierto(r, q) for r in buscar_secciones(q["pregunta"], 3, "tsvector", CONSORCIO))
        fila["error"] = (fila["motivo"] or "").startswith("excepcion")
        fila["palabras"] = len((fila["respuesta"] or "").split())
        fila["llamadas"] = [c for c in LLAMADAS if c["item"] == fila["pregunta"]]
    return res


def correr_router(particion: str) -> dict:
    from consorcio.agente import evaluar
    from consorcio.agente import grafo as grafo_agente

    _marcar_item(grafo_agente, "atender", lambda mensaje, *a, **kw: mensaje)
    if TAU_HIBRIDO is not None:
        grafo_agente.nodo_router = _router_hibrido(grafo_agente.nodo_router, TAU_HIBRIDO)
    res = evaluar.evaluar_agente(MENSAJES, particion, "modelo", test_final=particion == "test")
    for fila in res["routers"]["modelo"]["detalle"]:
        fila["llamadas"] = [c for c in LLAMADAS if c["item"] == fila.get("mensaje")]
    return res


TAU_HIBRIDO = float(os.environ["BENCH_TAU"]) if "BENCH_TAU" in os.environ else None
DECIDE_E5: list[str] = []  # mensajes que resolvió el clasificador sin llamar al modelo


def _router_hibrido(original, tau: float):
    """Router híbrido del experimento LoRA: decide e5 si está seguro, la intención no necesita campos y no hay
    historial; si no, el router de la configuración. `atender` toma `grafo.nodo_router` en cada turno."""
    sys.path[:0] = [str(RAIZ / "experimentos" / "lora-router"), str(RAIZ / "experimentos" / "benchmark" / "sin_chat" / "onnx")]
    import joblib
    from clasificador import DATOS, SOLAS
    from router_onnx import embeber

    clf = joblib.load(DATOS / "clasificador-v2.joblib")["clf"]

    def nodo(estado: dict) -> dict:
        if not estado.get("_historial"):
            prob = clf.predict_proba(embeber([estado["entrada"]]))[0]
            intencion = str(clf.classes_[prob.argmax()])
            if prob.max() >= tau and intencion in SOLAS:
                DECIDE_E5.append(estado["entrada"])
                return {"intencion": intencion, "_destino": intencion, "salida_router": {"intencion": intencion}}
        return original(estado)
    return nodo


def _hardware(cfg: dict) -> str:
    """"api" para Haiku; "gpu" o "cpu" según dónde tiene Ollama el modelo al terminar la corrida."""
    if cfg["proveedor"] != "ollama":
        return "api"
    with urllib.request.urlopen(f"{OLLAMA}/api/ps", timeout=10) as r:
        cargados = json.load(r).get("models", [])
    return "gpu" if any(m["name"] in (cfg["modelo"], cfg["modelo"] + ":latest") and m.get("size_vram", 0) > 0 for m in cargados) else "cpu"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, choices=sorted(CONFIGS))
    ap.add_argument("--variante", choices=["prompt", "forzada"], default="prompt")
    ap.add_argument("--tarea", choices=["consulta", "router"], required=True)
    ap.add_argument("--particion", choices=["dev", "test"], default="dev")
    ap.add_argument("--limite", type=int, help="solo las primeras N preguntas: prueba de humo, no se guarda en benchmark/")
    ap.add_argument("--extraer", choices=["llm", "reranker"], default="llm", help="solo para la consulta")
    ap.add_argument("--test-final", action="store_true", help="test se corre una vez por configuración (regla del plan)")
    args = ap.parse_args()
    cfg = CONFIGS[args.config]
    if args.particion == "test" and not args.test_final:
        print("La partición test se corre una sola vez y a propósito: agregá --test-final.", file=sys.stderr)
        return 2
    if cfg["modelo"] == "PENDIENTE":
        print(f"Falta la etiqueta de Ollama de {args.config} en CONFIGS.", file=sys.stderr)
        return 2
    if args.variante == "forzada" and cfg["proveedor"] != "ollama":
        print("La variante forzada es solo para los modelos de Ollama.", file=sys.stderr)
        return 2

    _configurar_entorno(cfg)
    if cfg["proveedor"] == "ollama":
        _ollama_texto(cfg, args.variante == "forzada")
    EXTRAER["como"] = args.extraer
    sys.path.insert(0, str(Path(__file__).parent))  # para `import reranker`
    _envolver_estructurado()

    t0 = time.perf_counter()
    res = correr_consulta(args.particion, args.limite) if args.tarea == "consulta" else correr_router(args.particion)
    variante = (args.variante + ("-reranker" if args.extraer == "reranker" else "") + ("-hibrido" if TAU_HIBRIDO is not None else "")
                + (f"-unidad{UNIDAD_MAX}" if UNIDAD_MAX else ""))
    salida = {
        "config": args.config, "modelo": cfg["modelo"], "parametros_b": cfg["parametros_b"],
        "variante": variante, "tarea": args.tarea, "particion": args.particion,
        "fecha": datetime.now(UTC).isoformat(timespec="seconds"), "segundos_corrida": round(time.perf_counter() - t0, 1),
        "extraer": args.extraer, "umbral_reranker": float(os.environ.get("BENCH_UMBRAL", "0")) if args.extraer == "reranker" else None,
        "max_tokens": MAX_TOKENS, "hilos": HILOS, "num_ctx": NUM_CTX, "think": cfg.get("think"),
        "unidad_max": UNIDAD_MAX or None, "logprobs": LOGPROBS, "tau_hibrido": TAU_HIBRIDO, "decide_e5": len(DECIDE_E5) if TAU_HIBRIDO is not None else None,
        "hardware": (hardware := _hardware(cfg)), "resultado": res, "llamadas": LLAMADAS,
    }
    # Lo medido en GPU va aparte: sirve para la calidad, no para la latencia de la VM
    destino = SALIDA / "humo" if args.limite else SALIDA / "gpu" if hardware == "gpu" else SALIDA
    destino = destino / "senales" if LOGPROBS else destino  # misma configuración, con logprobs: no pisa la corrida original
    destino.mkdir(parents=True, exist_ok=True)
    ruta = destino / f"{args.config}-{variante}-{args.tarea}-{args.particion}.json"
    ruta.write_text(json.dumps(salida, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(ruta)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
