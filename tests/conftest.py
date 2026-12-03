"""Entorno común de los tests: nunca un modelo real, MLflow, el bucket de los crudos ni Twilio.

Se fija antes de que cualquier test importe `consorcio.config` (pytest carga este archivo primero);
si se dejara en cada test, el orden de importación decidía si una corrida de prueba terminaba
trazada en el MLflow del proyecto (pasó el 26/10).

También se fija lo que cambia cómo se comporta el sistema, para que `make test` dé lo mismo con
cualquier `.env`: un `FAKE_GUIONADO=true` o un `LLM_MODEL` de clave paga rompían tests que no los
esperaban. Lo que queda afuera es cómo llegar a la infraestructura: `test_entorno.py` lo controla."""
import os

ENTORNO_FIJO = {
    "LLM_PROVIDER": "fake",
    "LLM_MODEL": "",
    "LLM_MODEL_VISION": "",
    "MANTENIMIENTO_LLM_PROVIDER": "",
    # Sin Twilio: una llamada o un SMS de verdad desde un test sale plata y le llega a alguien
    "TWILIO_ACCOUNT_SID": "",
    "TWILIO_AUTH_TOKEN": "",
    "TWILIO_NUMERO": "",
    "URL_PUBLICA": "",
    "TWILIO_VOZ": "Polly.Lupe-Neural",
    "NGROK_AUTHTOKEN": "",  # solo lo usa el túnel de la demo
    "MANTENIMIENTO_LLM_MODEL": "",
    "MANTENIMIENTO_DEMO": "false",
    "FAKE_GUIONADO": "false",
    "TOPE_USD_MENSUAL": "20",
    "MEMORIA_MENSAJES": "6",
    "AGENTE_MAX_MENSAJE": "2000",
    "CHAT_TURNOS_POR_HORA": "0",  # test_agente lo prende donde lo prueba
    "OCR_UMBRAL_TEXTO_CHARS": "200",
    "OCR_UMBRAL_CONFIANZA": "75",
    "OCR_PAGINAS_MUESTRA": "3",
    "OCR_ESCALAR_A_VISION": "true",
    "OCR_DPI": "200",
    "MLFLOW_TRACKING_URI": "",
    "CONSORCIO_POR_DEFECTO": "mercedes-274",
    "TELEGRAM_CHATS_PERMITIDOS": "",
    "WEB_SELECTOR_USUARIOS": "false",
    "WEB_SECRETO": "secreto-solo-para-tests-de-mas-de-32-caracteres",
    "WEB_MAX_MB_PDF": "20",
    "WEB_MAX_MB_CARGA": "60",
    "WEB_MAX_ARCHIVOS_CARGA": "10",
    "WEB_ESPERA_CARGA": "60",  # en los tests la carga se espera entera: el resultado sale en la misma respuesta
    "WEB_SESION_HORAS": "8",
    "JWT_SECRETO": "secreto-solo-para-tests-0123456789abcdef",
    "S3_BUCKET": "consorcio-crudos-test",  # test_crudos y test_duplicados lo vacían
}
os.environ.update(ENTORNO_FIJO)
