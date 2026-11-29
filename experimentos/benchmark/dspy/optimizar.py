"""Corrida B del plan: base (skill sin demos) contra BootstrapFewShot contra MIPROv2, por nodo y modelo.

    MSYS_NO_PATHCONV=1 docker compose -p iaa exec -T -e ANTHROPIC_API_KEY app \
        /tmp/dspy/bin/python experimentos/benchmark/dspy/optimizar.py --nodo router --modelo haiku

Escribe los programas (ver comun.ruta_programa) y suma su bloque a resultados.json. Router: entrena con los
sintéticos y valida con dev de mensajes_agente.csv (18). Redactar: validación cruzada de 3 folds sobre las 18
entradas reales. Sonnet 5.5 es maestro (BootstrapFewShot y MIPRO), propone instrucciones (MIPRO) y juzga.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime

import comun
import dspy

RESULTADOS = comun.AQUI / "resultados.json"


class TopeExcedido(RuntimeError):
    pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nodo", choices=list(comun.NODOS), required=True)
    ap.add_argument("--modelo", choices=list(comun.MODELOS), required=True)
    ap.add_argument("--etapas", default="base,bootstrap,mipro")
    ap.add_argument("--hilos", type=int, default=4)
    ap.add_argument("--tope", type=float, default=comun.TOPE_USD, help="USD de esta corrida")
    args = ap.parse_args()

    tarea, sonnet = comun.crear_lm(args.modelo), comun.crear_lm("sonnet")
    comun.JUEZ_LM = sonnet
    lms = [tarea, sonnet]
    dspy.configure(lm=tarea, adapter=comun.ADAPTADOR)
    metrica = comun.METRICAS[args.nodo]
    etapas = args.etapas.split(",")

    if args.nodo == "router":
        train, val = comun.datos_router()
        particiones = [(train, val)]
    else:
        particiones = comun.folds(comun.datos_redactar())

    def evaluar(prog, val) -> float:
        ev = dspy.Evaluate(devset=val, metric=metrica, num_threads=args.hilos, display_progress=False,
                           provide_traceback=False)
        return float(ev(prog).score)  # porcentaje

    def compilar(etapa: str, train: list, val: list) -> dspy.Predict:
        base = comun.programa(args.nodo)
        if etapa == "base":
            return base
        teacher = {"lm": sonnet}
        if etapa == "bootstrap":
            # sin demos etiquetadas: los sintéticos del router no traen la salida completa
            opt = dspy.BootstrapFewShot(metric=metrica, max_bootstrapped_demos=4, max_labeled_demos=0,
                                        teacher_settings=teacher)
            return opt.compile(base, trainset=train)
        opt = dspy.MIPROv2(metric=metrica, prompt_model=sonnet, task_model=tarea, teacher_settings=teacher,
                           max_bootstrapped_demos=4, max_labeled_demos=0, auto="light", num_threads=args.hilos,
                           seed=0)
        # redactar: MIPRO valida dentro del fold de entrenamiento (12); el router separa sus propios sintéticos
        return opt.compile(base, trainset=train, valset=train if args.nodo == "redactar" else None)

    bloque = {"nodo": args.nodo, "modelo": args.modelo, "fecha": datetime.now(UTC).isoformat(timespec="seconds"),
              "dspy": dspy.__version__, "etapas": {}}
    if args.nodo == "router":
        bloque["nota"] = ("Validación: 18 mensajes dev de mensajes_agente.csv sin historial (la columna "
                          "conversacion se ignora). Entrenamiento: datos_sinteticos.csv.")
    else:
        bloque["nota"] = ("3 folds intercalados por id sobre 18 entradas reales de redactar. verificar_respuesta "
                          "usa el texto de las citas también como fuentes: las páginas completas no están en la "
                          "entrada. Juez: coincide_referencia >= 4 con juez.md y Sonnet 5.5.")
    inicio = comun.marca(lms)

    def escribir() -> None:
        bloque["uso_total"] = comun.uso(lms, inicio)
        todos = json.loads(RESULTADOS.read_text(encoding="utf-8")) if RESULTADOS.exists() else {}
        previo = todos.get(f"{args.nodo}/{args.modelo}", {})
        todos[f"{args.nodo}/{args.modelo}"] = bloque | {"etapas": previo.get("etapas", {}) | bloque["etapas"]}
        RESULTADOS.write_text(json.dumps(todos, ensure_ascii=False, indent=1), encoding="utf-8")

    try:
        for etapa in etapas:
            m = comun.marca(lms)
            puntajes = []
            for i, (train, val) in enumerate(particiones):
                gastado = comun.uso(lms, inicio)["usd"]
                if gastado >= args.tope:
                    raise TopeExcedido(f"tope de US$ {args.tope} alcanzado: {gastado}")
                prog = compilar(etapa, train, val)
                sufijo = etapa if len(particiones) == 1 else f"{etapa}-fold{i}"
                comun.guardar(prog, args.nodo, args.modelo, sufijo)
                puntajes.append(evaluar(prog, val))
                print(f"{args.nodo} {args.modelo} {sufijo}: {puntajes[-1]:.1f}", file=sys.stderr, flush=True)
            r = {"uso": comun.uso(lms, m)}
            if args.nodo == "router":
                r["aciertos"] = round(puntajes[0] * len(particiones[0][1]) / 100)
                r["de"] = len(particiones[0][1])
            else:
                r["metrica_media"] = round(sum(puntajes) / len(puntajes) / 100, 4)
                r["por_fold"] = [round(p / 100, 4) for p in puntajes]
            bloque["etapas"][etapa] = r
            escribir()  # una falla en la etapa siguiente no pierde esta
    except TopeExcedido as e:
        bloque["cortado"] = str(e)
        print(e, file=sys.stderr)
    finally:
        escribir()
        # el gasto de cada corrida, también de las que se caen
        with open(comun.PRIVADO / "gasto.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"corrida": f"{args.nodo}/{args.modelo}", "etapas": etapas, "fecha": bloque["fecha"],
                                **bloque["uso_total"]}) + "\n")
    print(json.dumps(bloque, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
