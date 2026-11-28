# Humo de JSON forzado: lfm3-1.7b y mnn-pocket (28/11/2026)

**Incompleto:** se cortó al sacar los dos modelos de la lista. lfm3 con razonamiento llegó a 10 de 12 mensajes.

## Cómo se corrió

- **Servidor:** Ollama 0.40.18 descartable (puerto 11534, sin volúmenes compartidos), con los Modelfiles de esta carpeta.
- **Pedido:** `/api/chat` con `format` igual al JSON schema de `SalidaRouter`, `temperature 0`, `num_predict 2048` y
  `num_ctx 8192`.
- **Prompts:**
  - system: la sección `router` de `skills/agente/SKILL.md`;
  - user: armado igual que `agente/grafo.py::_entrada_router`, con el historial vacío.
- **Mensajes:** los 12 primeros de `datos/evaluacion/mensajes_agente.csv`, todos de dev y sin conversación.
- **Sin** `atender` ni base.
- **Máquina:** CPU del host Windows, sin GPU. Durante la corrida no había otras cargas pesadas.
- **Niveles de formato:**
  - parseable: `json.loads` da un objeto;
  - válido: pasa `SalidaRouter.model_validate_json`;
  - intención correcta: la intención coincide con la esperada aunque la salida no sea válida.

## Resultados

| Modelo | Variante | n | Parseable | Válido (Pydantic) | Intención correcta | finish=length | s/llamada p50 | s máx |
|---|---|---|---|---|---|---|---|---|
| mnn-pocket 0.3B | — | 12 | 12 | 4 | 2 | 0 | 0,8 | 1,2 |
| lfm3-1.7b | `think: false` | 12 | 12 | 9 | 10 | 0 | 3,5 | 12,1 |
| lfm3-1.7b | razonamiento (por defecto) | 10 | 1 | 1 | 1 | 9 | 108,3 | 115,9 |

## Lo que muestra

1. **`format` no aplica `pattern` ni `max_length`.** Todas las salidas inválidas fallan por el campo `unidad`, cuya
   regex el modelo no respeta: pone cosas como `"mascotas"` o `"mensaje"`. Esto ya está en el plan como los tres
   niveles de formato.
2. **mnn-pocket responde `reglamento` en los 12.** Los 2 aciertos son los 2 mensajes que eran de reglamento. El
   formato lo cumple, pero no clasifica.
3. **lfm3 sin razonamiento clasifica bien.** Acierta 10 de 12. Las dos fallas son:
   - documentos → reglamento, con el indirecto "papeles del edificio";
   - derivar → reclamo, con el libre deuda.
   Tarda unos 3,5 s por llamada en CPU.
4. **lfm3 con razonamiento no sirve con `format`.** El razonamiento se come los 2048 tokens: 9 de 10 salidas
   terminaron con `length`, a unos 108 s cada una, y con `content` vacío. Si se usa, va con `think: false`.

El script del humo quedó en el scratchpad de la sesión consultas-tecnicas y no está en el repo, porque los modelos
salieron de la lista. El dato reproducible es esta tabla, con la configuración de arriba.
