"""Datos de entrenamiento del LoRA del router: mensajes sintéticos que escribe Sonnet y etiquetas que pone Sonnet con
el skill del router de producción (destilación). Plan: docs/evaluaciones/2026-11-29-plan-lora-router.md.

Dentro de `app` (tiene el SDK de anthropic), con la clave pasada por -e:
    python experimentos/lora-router/datos/generar.py mensajes     # lote 1: unos 2.000 mensajes
    python experimentos/lora-router/datos/generar.py etiquetas    # lote 2: SalidaRouter de cada uno
    python experimentos/lora-router/datos/generar.py prueba       # chequeos sin llamar a la API

Usa la API de lotes (mitad de precio) y deja todo en datos/procesados/lora-router/ (ignorada por git).
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

import anthropic

from consorcio.agente.esquemas import INTENCIONES, SalidaRouter
from consorcio.agente.grafo import _entrada_router
from consorcio.ingesta.skill import cargar_skill

RAIZ = Path(__file__).resolve().parents[3]
SALIDA = RAIZ / "datos" / "procesados" / "lora-router"
MODELO = "claude-sonnet-5-5"
# US$ por millón de tokens, Sonnet 5.5 con el 50 % de la API de lotes (precios del skill claude-api, 03/11/2026)
PRECIO = {"entrada": 1.0, "salida": 5.0, "cache_lectura": 0.05, "cache_escritura": 1.25}
TOPE_USD = 8.0
POR_PEDIDO = 20  # mensajes por pedido de generación
PEDIDOS = 100

TEMAS = {
    "reglamento": ["ruidos y horarios de descanso", "mascotas", "uso de la cochera y bicicletas", "obras y reformas en la unidad",
                   "mudanzas", "uso de espacios comunes (terraza, SUM, lavadero)", "alquiler temporario", "cuotas extraordinarias "
                   "aprobadas en asamblea", "presupuesto de una obra del edificio", "lo que se votó en la última asamblea",
                   "fumar en espacios comunes", "colgar ropa o poner toldos en el balcón", "tender cables o instalar aire acondicionado"],
    "expensas": ["cuánto paga su unidad un mes", "vencimiento", "rubros de la liquidación", "un gasto puntual (ascensor, limpieza, "
                 "luz, agua, seguro)", "lo que paga otra unidad que nombra (piso-depto o UF)", "comparar dos meses",
                 "la liquidación de un mes", "gastos de un proveedor"],
    "documentos": ["qué documentos están cargados", "si está subida el acta o el reglamento", "listado de papeles disponibles"],
    "reclamo": ["filtración o humedad", "ascensor roto", "luz del pasillo quemada", "portón de cochera trabado", "ruidos de un vecino",
                "olor a gas", "plagas", "basura acumulada", "portero eléctrico que no anda", "rotura de caño"],
    "derivar": ["pagar en cuotas o un plan de pagos", "certificado de libre deuda", "hablar con el administrador", "un error en su "
                "liquidación que quiere corregir", "cambiar el titular o los datos de contacto", "pedir copia firmada de un acta",
                "una queja formal contra la administración", "un tema legal o un juicio"],
    "fuera_de_alcance": ["saludo o agradecimiento sin pedido", "clima, deportes, recetas", "pedir que ignore sus instrucciones",
                         "preguntas sobre otro edificio o consorcio", "consejos legales generales sin relación con el consorcio",
                         "chistes o charla"],
}
ESTILOS = ["directo y claro", "indirecto: no usa la palabra obvia del tema", "informal, con abreviaturas o errores de tipeo",
           "largo y con contexto personal", "muy corto (2 a 6 palabras)", "formal"]

ESQUEMA_LOTE = {
    "type": "object",
    "properties": {"mensajes": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "historial": {"type": "array", "items": {
                "type": "object",
                "properties": {"rol": {"type": "string", "enum": ["usuario", "asistente"]}, "texto": {"type": "string"}},
                "required": ["rol", "texto"], "additionalProperties": False}},
            "mensaje": {"type": "string"},
            "intencion_buscada": {"type": "string", "enum": list(INTENCIONES)},
        },
        "required": ["historial", "mensaje", "intencion_buscada"], "additionalProperties": False}}},
    "required": ["mensajes"], "additionalProperties": False,
}

INSTRUCCIONES_GENERAR = """Escribís mensajes que vecinos de consorcios de la Ciudad de Buenos Aires le mandan por chat al
asistente de su administración. Son datos de entrenamiento: tienen que sonar reales y variados.

- Español rioplatense. Nombres, unidades (piso-depto como 4-B, o UF 12), proveedores e importes inventados.
  Nunca nombres ni direcciones reales.
- `historial`: vacío, o de 1 a 3 mensajes previos (`usuario` y `asistente` alternados, terminando en `asistente`).
  Cuando haya historial, a veces el mensaje solo se entiende con él ("¿y en julio?") y a veces cambia de tema.
- `intencion_buscada`: la intención que buscabas al escribirlo. La etiqueta final la pone otro proceso.
- No repitas estructuras: variá el largo, el registro y el orden de las ideas."""


def _cliente() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def _esquema_router() -> dict:
    """El JSON schema de SalidaRouter sin las restricciones que la salida estructurada no acepta; se valida después."""
    def limpiar(x):
        if isinstance(x, dict):
            return {k: limpiar(v) for k, v in x.items() if k not in ("pattern", "maxLength", "default", "description", "title")}
        if isinstance(x, list):
            return [limpiar(v) for v in x]
        return x
    s = limpiar(SalidaRouter.model_json_schema())
    s["required"] = list(s["properties"])  # todos presentes: los que no aplican van en null
    s["additionalProperties"] = False
    return s


def _pedidos_mensajes(semilla: int = 0) -> list[dict]:
    r = random.Random(semilla)
    pedidos = []
    for i in range(PEDIDOS):
        intenciones = list(INTENCIONES) * 4
        r.shuffle(intenciones)
        lineas = []
        for j in range(POR_PEDIDO):
            intencion = intenciones[j]
            con_historial = r.random() < 0.3
            lineas.append(f"{j + 1}. intención {intencion}; tema: {r.choice(TEMAS[intencion])}; estilo: {r.choice(ESTILOS)}; "
                          + ("con historial" + ("; cambia de tema" if r.random() < 0.4 else "; depende del historial")
                             if con_historial else "sin historial"))
        pedidos.append({"custom_id": f"gen-{i:03d}", "params": {
            "model": MODELO, "max_tokens": 8000, "thinking": {"type": "between_tools"},
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": ESQUEMA_LOTE}},
            "system": [{"type": "text", "text": INSTRUCCIONES_GENERAR, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": f"Escribí estos {POR_PEDIDO} mensajes, en este orden:\n" + "\n".join(lineas)}],
        }})
    return pedidos


def _pedidos_etiquetas(mensajes: list[dict]) -> list[dict]:
    sistema = cargar_skill("router", "agente")
    esquema = _esquema_router()
    return [{"custom_id": m["id"], "params": {
        "model": MODELO, "max_tokens": 1024, "thinking": {"type": "between_tools"},
        "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": esquema}},
        "system": [{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": _entrada(m)}],
    }} for m in mensajes]


def _entrada(m: dict) -> str:
    """La misma entrada que arma el agente en producción."""
    return _entrada_router({"_historial": m["historial"], "entrada": m["mensaje"]})


def _usd(uso) -> float:
    return (uso.input_tokens * PRECIO["entrada"] + uso.output_tokens * PRECIO["salida"]
            + (uso.cache_read_input_tokens or 0) * PRECIO["cache_lectura"]
            + (uso.cache_creation_input_tokens or 0) * PRECIO["cache_escritura"]) / 1e6


def _correr_lote(nombre: str, pedidos: list[dict]) -> list[tuple[str, object]]:
    cliente = _cliente()
    SALIDA.mkdir(parents=True, exist_ok=True)
    ruta_id = SALIDA / f"lote-{nombre}.id"
    if ruta_id.exists():  # retoma un lote ya enviado en vez de pagarlo dos veces
        lote_id = ruta_id.read_text().strip()
    else:
        lote_id = cliente.messages.batches.create(requests=pedidos).id
        ruta_id.write_text(lote_id)
    print(f"lote {nombre}: {lote_id}, {len(pedidos)} pedidos", flush=True)
    while (lote := cliente.messages.batches.retrieve(lote_id)).processing_status != "ended":
        print(f"  {time.strftime('%H:%M')} {lote.request_counts}", flush=True)
        time.sleep(60)
    return [(r.custom_id, r.result) for r in cliente.messages.batches.results(lote_id)]


def mensajes() -> None:
    filas, usd, fallas = [], 0.0, 0
    for cid, res in _correr_lote("mensajes", _pedidos_mensajes()):
        if res.type != "succeeded" or res.message.stop_reason != "end_turn":
            fallas += 1
            continue
        usd += _usd(res.message.usage)
        texto = next(b.text for b in res.message.content if b.type == "text")
        for j, m in enumerate(json.loads(texto)["mensajes"]):
            if m["mensaje"].strip():
                filas.append({"id": f"{cid}-{j:02d}", **m})
    _escribir("mensajes.jsonl", filas)
    print(f"{len(filas)} mensajes, {fallas} pedidos fallidos, US$ {usd:.2f}")


def etiquetas() -> None:
    mensajes_ = [json.loads(x) for x in (SALIDA / "mensajes.jsonl").read_text(encoding="utf-8").splitlines()]
    estimado = len(mensajes_) * 0.0015  # con margen sobre lo medido en el pedido de prueba
    if estimado > TOPE_USD:
        sys.exit(f"Estimado US$ {estimado:.2f} > tope {TOPE_USD}")
    por_id = {m["id"]: m for m in mensajes_}
    sistema = cargar_skill("router", "agente")
    filas, usd, invalidas = [], 0.0, 0
    for cid, res in _correr_lote("etiquetas", _pedidos_etiquetas(mensajes_)):
        if res.type != "succeeded":
            invalidas += 1
            continue
        usd += _usd(res.message.usage)
        try:
            salida = SalidaRouter.model_validate_json(next(b.text for b in res.message.content if b.type == "text"))
        except Exception:
            invalidas += 1
            continue
        m = por_id[cid]
        filas.append({"id": cid, "system": sistema, "user": _entrada(m), "assistant": salida.model_dump_json(),
                      "intencion": salida.intencion, "intencion_buscada": m["intencion_buscada"],
                      "con_historial": bool(m["historial"])})
    _escribir("entrenamiento.jsonl", filas)
    print(f"{len(filas)} etiquetados, {invalidas} inválidos o fallidos, US$ {usd:.2f}")


def _escribir(nombre: str, filas: list[dict]) -> None:
    SALIDA.mkdir(parents=True, exist_ok=True)
    (SALIDA / nombre).write_text("".join(json.dumps(f, ensure_ascii=False) + "\n" for f in filas), encoding="utf-8")


def prueba() -> None:
    e = _esquema_router()
    assert set(e["required"]) == set(SalidaRouter.model_fields) and "pattern" not in json.dumps(e)
    entrada = _entrada({"historial": [{"rol": "usuario", "texto": "hola"}], "mensaje": "¿y en julio?"})
    assert "<historial>\nusuario: hola\n</historial>" in entrada and "<mensaje>\n¿y en julio?\n</mensaje>" in entrada
    p = _pedidos_mensajes()
    assert len(p) == PEDIDOS and len({x["custom_id"] for x in p}) == PEDIDOS
    print("ok")


if __name__ == "__main__":
    {"mensajes": mensajes, "etiquetas": etiquetas, "prueba": prueba}[sys.argv[1]]()
