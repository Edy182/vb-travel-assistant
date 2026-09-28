# Interfaz mínima para llamar al modelo (28-sep-2026)

Documento 21, corte 0, tarea 8 — **solo la primera mitad**: la interfaz y los adaptadores por proveedor. La
comparación de los tres proveedores sobre nodos reales (enrutador, clasificador de archivos, motivo, pago,
extracción de PDF — documento 22) queda bloqueada: esas piezas son de corte 1 en adelante y ninguna existe
todavía, ni su esquema de entrada/salida ni un caso de evaluación. No hay con qué comparar sin inventarlo, y
eso no cuenta como comparación (constitución: "eval harness primero, no se itera a ciegas"). Código en
`staff_bot_v2/modelo.py`.

## Qué hace, en una frase
Un nodo llama `llamar_modelo(adaptador, sistema=, usuario=, esquema=)` y recibe la salida YA validada contra
ese esquema pydantic, más tokens, costo y latencia — sin que el nodo sepa qué proveedor hay detrás.

## Los tres adaptadores, verificados con llamadas reales, no solo leídos
Cada uno usa el mecanismo **nativo** de salida estructurada del proveedor (ninguno "fuerza con una
herramienta" como recurso alterno — los tres ya traen salida estructurada de verdad). Las firmas se sacaron
inspeccionando el SDK **instalado**, no una versión recordada:

- **Anthropic** (`anthropic` 1.8.0): `output_config={"format": {"type": "json_schema", "schema": ...}}`.
  No manda `temperature` — esta versión se lo quitó a `Messages.create()` (ya documentado en
  `requirements.txt`, rompió `/api/chat` en producción en 2026-09-07).
- **OpenAI** (`openai` 2.16.0): API de Responses, `text={"format": {"type": "json_schema", ...}}`, con
  `strict=False` a propósito (ver más abajo).
- **Google** (`google-genai` 1.65.0): `response_mime_type="application/json"` + `response_json_schema=...`.

## Dos fallas reales que solo aparecieron al llamar de verdad
Ninguna de las dos estaba en la documentación que se leyó antes de escribir el código; las encontró la primera
llamada real contra cada API.

1. **Anthropic exige `additionalProperties: false` explícito en cada objeto del esquema.** Sin eso: `400
   "For 'object' type, 'additionalProperties' must be explicitly set to false"`. `pydantic.model_json_schema()`
   no lo pone solo. Se agregó `_con_additional_properties_false()`, que camina el esquema recursivo (incluye lo
   que cuelga de `$defs`) e inyecta la llave donde falte.
2. **`gpt-5-nano` rechaza `temperature` por completo.** `400 "Unsupported parameter: 'temperature' is not
   supported with this model"` — es de la familia de modelos de razonamiento, mismo tipo de restricción que ya
   tiene Anthropic. El adaptador de OpenAI deja de mandarlo.

`strict=True` de OpenAI **no** se usa a propósito: exige que el JSON Schema tenga `additionalProperties: false`
en cada nivel y todo campo marcado `required` (sin opcionales sueltos), una forma que pydantic no genera así por
default. Se prefirió `strict=False` + validar con pydantic después, en vez de pelear con esa forma para un
esquema de prueba que no es el definitivo.

## Modelos y precios elegidos (verificados el 28-sep-2026, no heredados)
| Proveedor | Modelo | Entrada / millón | Salida / millón | Fuente |
|---|---|---|---|---|
| Anthropic | `claude-haiku-4-5-20251001` | $1.00 | $5.00 | claude.com/pricing (oficial) |
| OpenAI | `gpt-5-nano` | $0.05 | $0.40 | developers.openai.com/api/docs/pricing (oficial) |
| Google | `gemini-3.1-flash-lite` | $0.25 | $1.50 | ai.google.dev/gemini-api/docs/pricing (oficial) |

Tabla en `modelo.py::PRECIO_USD_POR_MILLON`. Revisar de nuevo si `gasto_llm` (tarea 6) da números que no
cuadran con la factura real de cada proveedor.

## Verificado con llamadas reales (no solo con las pruebas $0)
`staff_bot_v2/tests/test_modelo.py` tiene dos grupos:
- Con un adaptador falso, siempre corren, $0: el reintento de `llamar_modelo` cuando la salida no cumple el
  esquema, y el error final si se agotan los reintentos.
- Con los tres proveedores reales — cuestan centavos de verdad, se saltan solas salvo
  `STAFF_BOT_PROBAR_MODELOS=1`, y cada una se salta aparte si le falta su clave.

Corridas el 28-sep-2026: Anthropic y Google, una vez, con las tres claves puestas. OpenAI, dos veces — la
primera falló por falta de saldo en la cuenta (`RateLimitError 429 insufficient_quota /
credit_balance_exhausted`, no el código); tras cargar saldo, la segunda corrida **pasó**.
- **Anthropic: OK.** Salida validada, tokens y costo reales.
- **OpenAI: OK** (tras cargar saldo). Salida validada, tokens y costo reales.
- **Google: OK.** Salida validada, tokens y costo reales.

Los tres adaptadores quedan verificados de punta a punta con llamadas reales, no solo con el esquema de prueba
leído.

## Lo que queda pendiente, con dueño claro
- **La comparación de los 3 proveedores sobre nodos reales** (documento 22): bloqueada hasta que existan el
  enrutador, el clasificador de archivos, `interpretar_motivo`, `interpretar_pago` y `transcribir_documento`
  (corte 1 en adelante), con sus propios esquemas y casos de evaluación. "Un nodo cambia de proveedor solo si
  gana con datos" — sin esos nodos no hay datos que ganar o perder.
- **Confirmar el saldo de OpenAI** y volver a correr `test_adaptador_openai_llamada_real` una vez.
- **La compatibilidad de esquemas de Google** con campos opcionales (`default`) no se probó — su lista de
  palabras clave de JSON Schema soportadas es más corta que la de pydantic. Se revisa cuando un esquema real
  (corte 1) lo necesite, no antes (constitución, principio 1).

## De dónde sale
Oficial: `claude.com/pricing`, `developers.openai.com/api/docs/pricing`, `ai.google.dev/gemini-api/docs/pricing`,
y el código fuente instalado de los tres SDKs (`anthropic.types`, `openai.types.responses`,
`google.genai.types` — leído directo con `inspect`, no supuesto de una versión anterior). Las dos fallas de
`additionalProperties` y `temperature` salen de las respuestas reales de cada API, no de documentación.
