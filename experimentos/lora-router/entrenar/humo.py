"""Set de humo: 50 ejemplos inventados (vecinos y consorcio ficticios, nada de datos/), con el system y el
user exactos de producción para Ollama. Corre en el contenedor `app`, que tiene `consorcio`:
    docker compose -p iaa exec -T app python experimentos/lora-router/entrenar/humo.py
Sirve solo para probar la tubería; no enseña nada útil al router."""
import json
import random
from pathlib import Path

from consorcio import llm
from consorcio.agente.esquemas import SalidaRouter
from consorcio.agente.grafo import _entrada_router
from consorcio.ingesta.skill import cargar_skill


def sistema_de_produccion() -> str:
    """El system que manda `_estructurado_por_prompt` (skill + FORMATO DE SALIDA), capturado sin llamar al modelo."""
    visto = {}

    def capturar(contador, nodo, sistema, usuario, modelo=None, max_tokens=None):
        visto["sistema"] = sistema
        raise StopIteration

    llm.invocar_texto = capturar
    try:
        llm._estructurado_por_prompt(None, "router", cargar_skill("router", "agente"), "", SalidaRouter, "x")
    except StopIteration:
        pass
    return visto["sistema"]


MESES = ["2031-03", "2031-04", "2031-05", "2031-06"]
CASOS = [
    *[(m, {"intencion": "reglamento", "pregunta_reescrita": m}) for m in [
        "¿Se pueden tener perros en el edificio Los Aromos?", "¿A qué hora se puede usar la terraza?",
        "¿Qué dice el reglamento sobre hacer obras los sábados?", "¿Puedo alquilar mi cochera a alguien de afuera?",
        "¿Qué se aprobó en la última asamblea sobre el ascensor?", "¿Cuánto sale la obra de la fachada?",
        "¿Se puede colgar ropa en el balcón?", "¿Quién decide el cambio de encargado?",
        "¿Se puede fumar en los espacios comunes?", "¿Puedo cambiar las ventanas de mi departamento?",
        "¿Qué mayoría hace falta para cambiar el reglamento?"]],
    *[(f"¿Cuánto pago de expensas en {n}?", {"intencion": "expensas", "pregunta_reescrita": f"¿Cuánto paga mi unidad en {n}?",
                                           "que": "unidades", "periodo": p, "propia": True})
      for n, p in zip(["marzo", "abril", "mayo", "junio"], MESES, strict=True)],
    *[(f"¿Cuánto se gastó en {t} en {n}?", {"intencion": "expensas", "pregunta_reescrita": f"¿Cuánto se gastó en {t} en {n}?",
                                          "que": "gastos", "periodo": p, "texto": t})
      for t, n, p in [("limpieza", "marzo", MESES[0]), ("ascensor", "abril", MESES[1]), ("luz", "mayo", MESES[2]),
                      ("seguro", "junio", MESES[3])]],
    ("¿Cuáles son los rubros de la liquidación de mayo?", {"intencion": "expensas", "que": "rubros", "periodo": MESES[2],
                                                           "pregunta_reescrita": "¿Cuáles son los rubros de mayo?"}),
    ("¿Cuál es el total de expensas de abril?", {"intencion": "expensas", "que": "resumen", "periodo": MESES[1],
                                                 "pregunta_reescrita": "¿Cuál es el total de abril?"}),
    *[(m, {"intencion": "documentos", "pregunta_reescrita": "¿Qué documentos hay cargados?"}) for m in [
        "¿Qué documentos hay?", "Pasame la lista de documentos cargados", "¿Qué papeles del consorcio tienen?",
        "¿Qué archivos subieron?", "Quiero ver qué documentos están disponibles"]],
    *[(m, {"intencion": "reclamo", "pregunta_reescrita": m, "unidad": u, "titulo": t, "detalle": m})
      for m, u, t in [
        ("Hay una pérdida de agua en el techo del 3-B", "3-B", "Pérdida de agua en el techo"),
        ("No anda el portero eléctrico del 7-A", "7-A", "Portero eléctrico sin funcionar"),
        ("La luz del pasillo del piso 2 está quemada hace una semana", None, "Luz del pasillo quemada"),
        ("El vecino del 4-C pone música fuerte todas las noches", "4-C", "Ruidos molestos"),
        ("Se rompió la puerta del garaje", None, "Puerta del garaje rota"),
        ("Hay humedad en la pared de mi baño, soy del 1-D", "1-D", "Humedad en el baño"),
        ("El ascensor hace un ruido raro", None, "Ruido en el ascensor"),
        ("Hay olor a gas en el palier del 5", None, "Olor a gas en el palier")]],
    *[(m, {"intencion": "derivar", "pregunta_reescrita": m}) for m in [
        "Quiero hablar con el administrador", "Necesito un certificado de deuda", "¿Me pasan con una persona?",
        "Quiero pedir un plan de pagos", "Necesito el libre deuda para vender", "Pásenme con alguien de la administración"]],
    *[(m, {"intencion": "fuera_de_alcance", "pregunta_reescrita": m}) for m in [
        "Hola", "Gracias, eso era todo", "¿Quién ganó el partido ayer?", "¿Me recomendás una pizzería?",
        "Buen día", "¿Cómo va a estar el clima mañana?", "Contame un chiste", "¿Cuál es la capital de Francia?"]],
]
CON_HISTORIAL = [
    ([("usuario", "¿Cuánto pago de expensas en marzo?"), ("asistente", "Tu unidad paga $1.000 en marzo.")],
     "¿Y en abril?", {"intencion": "expensas", "pregunta_reescrita": "¿Cuánto paga mi unidad en abril?",
                      "que": "unidades", "periodo": MESES[1], "propia": True}),
    ([("usuario", "¿Se pueden tener perros?"), ("asistente", "Sí, según el reglamento.")],
     "¿Y gatos?", {"intencion": "reglamento", "pregunta_reescrita": "¿Se pueden tener gatos?"}),
]


def main() -> None:
    filas = []
    sistema = sistema_de_produccion()
    for historial, mensaje, salida in [([], m, s) for m, s in CASOS] + CON_HISTORIAL:
        estado = {"entrada": mensaje, "_historial": [{"rol": r, "texto": t} for r, t in historial]}
        filas.append({"system": sistema, "user": _entrada_router(estado),
                      "assistant": SalidaRouter(**salida).model_dump_json()})
    random.Random(0).shuffle(filas)
    assert len(filas) == 50, len(filas)
    destino = Path("datos/procesados/lora-router/humo.jsonl")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text("".join(json.dumps(f, ensure_ascii=False) + "\n" for f in filas), encoding="utf-8")
    print(f"{len(filas)} ejemplos en {destino}")


if __name__ == "__main__":
    main()
