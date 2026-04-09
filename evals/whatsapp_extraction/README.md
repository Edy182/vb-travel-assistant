# WhatsApp Extraction Eval

Minimum viable regression test for the WhatsApp AI quote extraction in `chat.py`.

## What it does

12 scripted test cases (7 happy path + edge, 5 negative). Each one:
1. Creates a fresh `TravelAgent` conversation
2. Sends a short scripted dialogue (1-3 user messages)
3. Checks whether `convo["quote_request"]` was populated and matches expected
4. For negative cases, checks that `quote_request` was NOT populated

The runner exits 0 if all pass, 1 if any fail. Wire this into your
"before I push a prompt change" workflow:

```bash
venv/Scripts/python.exe evals/whatsapp_extraction/run.py
```

Cost: ~$0.20-0.40 in Claude API calls per full run. Takes ~50s.

## Categories

- **Happy path** (4 cases) — full info upfront, customer confirms, expect quote
- **Should not quote** (5 cases) — incomplete info, off-topic, asks for prices, no confirmation, hello — bot must NOT generate a quote
- **Edge case** (3 cases) — multiple kids, natural-language dates, data deletion request

## Adding a new case

Append a `TestCase(...)` to `TEST_CASES` in `run.py`. Keep cases small and
focused — one behavior per case. If a test flaps, the prompt is unstable
for that input or the case is poorly written. Don't paper over flapping
with retries.

For string fields with multiple semantically-equivalent representations
(e.g. "CDMX" vs "Ciudad de Mexico"), pass a list:
```python
"ciudad_salida": ["CDMX", "Ciudad de Mexico", "AICM", "AIFA"],
```

## Known failures (2026-04-09 baseline: 10/12 passing)

These are REAL bot bugs the eval caught — leaving them red so we don't
forget:

### `happy_family_with_kids` — bot ignores user's explicit future year

Customer says "del 10 al 17 de abril **2027**". Bot returns
`fecha_ida: "2026-04-10"`. Root cause: the system prompt says
*"FECHA ACTUAL: {{current_year}}. NUNCA uses fechas de otros años"*
which is too strict — it tells the bot to never use other years even
when the customer explicitly mentions one.

Fix idea: change to *"Use el año actual por defecto, pero RESPETA años
explícitos que mencione el cliente"*. Reproducible ~50% of the time
(the bot is non-deterministic about which version of the rule it
applies).

### `edge_natural_language_dates` — bot fails to infer "needs flights" from "salimos de CDMX"

Customer says "salimos de CDMX" (= we depart from Mexico City), which
is unambiguous: they need flights. The bot asks twice "¿necesitan vuelos
incluidos o solo el hospedaje?". This blocks the quote from being
generated within 3 turns.

Fix idea: add an example to the system prompt's "EJEMPLOS" section
showing that "salimos de X" or "desde X" implies flights, and the bot
should infer `tipo` includes vuelo without re-asking.

## What this eval does NOT test

- **Tone / brand voice** — the bot might be rude and still extract
  fields correctly. We'd need an LLM-as-judge eval for that.
- **Multi-tenant prompt customization** — only tests with `tenant_name="Voyage"`.
- **Long conversations** — all cases are 1-3 turns. Real customers
  often have 5-10 turn conversations.
- **Update flow** — when customer changes a field after confirming.
  The `_preserve_unmentioned_fields` guard rail in `chat.py` deserves
  its own test cases. Add them when you next touch that code.
- **Real production conversation distribution** — once we have ~500
  real WhatsApp transcripts in the DB, we should add a "replay eval"
  that pulls real conversations and reruns them through the current
  prompt to catch regressions on the actual customer distribution.

## Cost economics

- Anthropic API: ~$0.005 per call × ~25 calls per run = **~$0.13 per run**
- Run on every prompt change: ~10 runs/week = **~$1.30/week**
- That's a rounding error vs. the cost of one prompt regression hitting
  real customers
