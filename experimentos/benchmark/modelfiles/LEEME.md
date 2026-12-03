# Modelfiles de los modelos de la demo de inferencia-local

Cargan en Ollama los dos GGUF que sirve el hub de llama.cpp del repo `inferencia-local`, con un template fiel al
`tokenizer.chat_template` de cada uno.

## GGUF

El servicio `ollama` los monta en `/modelos`. En el host están en la carpeta `models/` del repo `inferencia-local`
(`<Maestría>\IAA-materia\inferencia-local\models\`).

| Modelo | Archivo | Tamaño | sha256 |
|---|---|---|---|
| lfm3-1.7b | `LFM3-1.7B-Q4_K_M.gguf` (LiquidAI/LFM3-1.7B-GGUF) | 1.099.627.808 B | `3793e1e6e2266919d6e015287221b41100175a98eddaba92e111aed3b05c93c4` |
| mnn-pocket | `MNN-Pocket-0.3B-Q4_1.gguf` (taobao-mnn/MNN-Pocket-0.3B-GGUF) | 191.896.672 B | `a281c127e388b16537fd3f5d31ab32d3f87739e6dc514ac1093c80d9eac8d097` |

```bash
ollama create lfm3-1.7b -f /modelfiles/lfm3-1.7b.Modelfile
ollama create mnn-pocket -f /modelfiles/mnn-pocket.Modelfile
```

## Templates

- Los dos son ChatML (`<|im_start|>rol\n…<|im_end|>\n`) y cortan en `<|im_end|>`.
- **lfm3** antepone `<|startoftext|>` (BOS). Ollama lo agrega solo, porque el GGUF tiene `add_bos_token`, así que el
  TEMPLATE no lo repite.
- **lfm3** termina el prompt con `<|im_start|>assistant\n<think>`, así que razona por defecto. Los turnos de
  asistente del historial van con `<think></think>` vacío, como hace el template original con los turnos anteriores
  al último mensaje del usuario.
- **mnn-pocket** no tiene BOS ni system por defecto.
- No se tradujeron las ramas de tools, imágenes ni video: el benchmark no las usa.

## Cómo apagar el razonamiento de lfm3

Sí se puede: el template original tiene `enable_thinking`, que con `false` deja `<think></think>` vacío.

- **Ollama:** `"think": false` en `/api/chat`. El TEMPLATE usa `.IsThinkSet` y `.Think` para lo mismo.
- **llama-server:** `"chat_template_kwargs": {"enable_thinking": false}`.

Sin `think`, el modelo razona y Ollama devuelve ese razonamiento en `message.thinking`. Ese texto cuenta para
`num_predict`.

## Validación del template (28/11/2026)

- **Conversación:** system más un mensaje de usuario, en español con tildes.
- **Contra qué:**
  - `llama-server --jinja` b12835 en CPU, con el template del GGUF (`/v1/chat/completions` con `max_tokens: 1`,
    que da `usage.prompt_tokens`, y `/apply-template` para ver el texto);
  - Ollama 0.40.18 con estos Modelfiles (`prompt_eval_count`, con `keep_alive: 0` para que no use caché).

| Modelo | Variante | Tokens en llama-server | Tokens en Ollama |
|---|---|---|---|
| lfm3-1.7b | razonamiento por defecto | 42 | 42 |
| lfm3-1.7b | `think: false` / `enable_thinking: false` | 43 | 43 |
| mnn-pocket | — | 43 | 43 |

Coinciden en las tres. La validación es de un solo turno; el historial con turnos de asistente no se comparó.
