"""El finalista del router (e5-small ONNX int8 + regresión logística) sobre el set del agente, sin torch.

Uso, dentro de `app`: python experimentos/benchmark/sin_chat/router/evaluar_onnx.py test --test-final
"""
import json
import sys
import time
from pathlib import Path

import joblib
import numpy as np

AQUI = Path(__file__).resolve().parent
sys.path[:0] = [str(AQUI), str(AQUI.parent / "onnx")]
from comun import ARCHIVO_MODELO, leer_evaluacion  # noqa: E402
from router_onnx import embeber  # noqa: E402

particion = sys.argv[1] if len(sys.argv) > 1 else "dev"
if particion == "test" and "--test-final" not in sys.argv:
    sys.exit("test se corre una sola vez, al final: agregá --test-final")
clf = joblib.load(ARCHIVO_MODELO)["clf"]
filas = leer_evaluacion(particion)
embeber([f["mensaje"] for f in filas[:2]])  # calentamiento
predichas, ms = [], []
for f in filas:
    t = time.perf_counter()
    predichas.append(str(clf.predict(embeber([f["mensaje"]]))[0]))
    ms.append((time.perf_counter() - t) * 1000)
aciertos = [p == f["intencion_esperada"] for p, f in zip(predichas, filas, strict=True)]
res = {
    "particion": particion, "backend": "onnx int8", "n": len(filas), "acierto_intencion": f"{sum(aciertos)}/{len(filas)}",
    "errores": [{"id": f["id"], "estilo": f["estilo"], "esperada": f["intencion_esperada"], "predicha": p}
                for f, p, ok in zip(filas, predichas, aciertos, strict=True) if not ok],
    "latencia_ms_por_mensaje": {"p50": round(float(np.percentile(ms, 50)), 1), "p95": round(float(np.percentile(ms, 95)), 1)},
}
(AQUI / f"resultados-onnx-{particion}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(res, ensure_ascii=False, indent=1))
