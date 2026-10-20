# Pilot: one agent with our functions as tools, against the router + fixed steps (2026-10-19, Edgar)

**Experiment, not production.** Code: `evals/staff_v2/agent_pilot.py` (quotes) and `agent_pilot2.py` (sales, conversion, change, cancel, payment, question). Branch `experiment/agente-piloto`.

**Why.** Four failures of Gisela's real chat (2026-10-15 and 16) were all at the seams between the router and the fixed steps (a link read as a new quote, a comment after «Corregir» read as nonsense, a typed price taken for a button, a notice per option). Each was fixed with a rule in a prompt; the long tail will keep coming. Sources read (primary): Anthropic, *Building effective agents* (2024-12-19) and *Effective context engineering for AI agents* (2025-09-29); Sierra, *τ-bench* (2024-06). Searches of 2026 found Managed Agents (2026-04) and no published case of replacing a router with one agent in production: the evidence for «an agent beats a router» is OUR OWN, small.

**Method (after τ-bench).** The result is the state of the database (and, for a question, the answer), not the words; every scenario runs several times and an arm passes it only if ALL runs pass (`pass^k`); both arms get the same franchise and the same simulated person (a deterministic responder). The agent writes nothing: its tools are the bot's own functions and the write is the person's confirmation executed by the harness. The bot arm runs with production's flags.

**Results.**

| Stage | Scenarios | Bot today | Agent (Sonnet 5.5) | Agent (Haiku 5.5) |
|---|---|---|---|---|
| 1: quotes from Gisela's chats | 5 × 2 runs | 9/10, $0.08 per run | 10/10, $0.05 per run | 9/10 then 59–60 of 60 on the price scenario, $0.003 per run |
| 2: sales, conversion, change, cancel, payment, question | 7 × 3 runs | 14/21, $1.54 in total | not run (not needed) | 20/21, $0.027 in total |

Reading of the failures. **Bot, stage 2:** `cambiar_telefono` 3/3 (the router took «El teléfono de Marisol Ruiz es…» for a supplier's contact: a real, known weakness), `cambiar_precio` 1/3 (it asks «¿total o por persona?» and does not understand «Es el total»), `convertir_cotizacion` 3/3 («no encontré una cotización abierta»; the test franchise has two quotes of the same client to the same place, which may have complicated it). Failed runs of the bot cost up to $0.20 because it loops. **Haiku agent:** its single failure is in `convertir_cotizacion`: it asked «¿cuál de las dos cotizaciones?», the right question, and the scripted person could not answer it (a limit of the harness, not of the model).

**What this does NOT show.** The scenarios of stage 2 were written by us from what the bot normally does, not taken from real chats (only one franchise has real ones); the person is a script; the agent had tools only for these seven things; no documents, reminders, suppliers, voice, clock notices, concurrency or several franchises; the bot had already been fixed for the stage-1 cases and the agent not. Prompt injection through links and files is NOT addressed (the agent reads pages). A model that is 50 times cheaper here may not stay so with long real conversations.

**Next, if Edgar wants it.** A SHADOW run on real traffic: the agent reads each real message of Gisela's next days, its tool calls are recorded and not executed, and they are compared with what the bot did. Real chats are the only ground truth. Then stage 3 (reminders, documents, suppliers) and the guards against injected instructions, before anything reaches production.
