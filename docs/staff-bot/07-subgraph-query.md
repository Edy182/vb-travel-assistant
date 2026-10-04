# Subgraph: query (draft, 2026-09-26)

Requests 4 (query data) and 12 (general questions and sales tips). Diagram and tables:
artifact "Query subgraph". Confirmed by Edgar.

## Structure
- **12, general question:** `answer_general`, a model with no tools. Short answer, it says it's a
  general recommendation and never invents figures. Legal, tax and supplier-specific matters aren't
  answered from memory; this is enforced with instructions to the model and eval cases, not with code (code
  can't detect the topic). Risk watched with evals.
  **Limited to travel sales, no free conversation** (decision of 2026-09-26 because of the January 2026 WhatsApp
  Business policy, which prohibits general-purpose assistants): a topic outside sales and
  travel gets a short reply saying the bot doesn't cover it, and there's no back-and-forth chat. It's
  enforced with instructions and eval cases, and Meta's official terms must be read before launch.
- **4, about data:** the bot's only agent-style loop, bounded. Nodes: `prepare_query` (code),
  `query_agent` (model with 4 read-only tools), `run_tool` (retrieval, with permissions and at most 5 rows),
  `iteration_control` (code), `cut_off`, `ask_for_data` (when there are several
  matches) and `verify_figures`.
- Tools: `search_operations`, `aggregate_summary`, `read_document`, `look_up_supplier`.

## Decisions
1. **Cap of 5 rounds** of the loop, in a counter inside the state that the code checks, not the model.
   Adjusted with the histogram of rounds per query after a week of real use. Support: guides on
   ReAct agents in production (5 to 10 for simple queries). It counts model calls, not tool
   calls.
2. **Custom tools with fixed parameters**, not free access to the database. Permissions in code: the
   franchise and who is asking come from the session, not from the model; each person's commissions are only seen
   by them; ID documents and passports are never read.
3. **Build requirement:** the query tools use a **read-only database role**,
   as an additional defense on top of the permissions in code.
4. **`verify_figures`:** checks that the amounts and dates in the answer appear in the results of
   the tools; if not, one regeneration. Claude's proposal, no source. **Known limit (document 24):**
   it protects against the model inventing a figure, not against the source document carrying a deliberately false
   figure; if a wholesaler's PDF lies, the figure does appear in the result and passes the check. There is
   no code remedy because the bot can't know whether an external document tells the truth; the risk is
   bounded because this subgraph is read-only.
5. **Agent model:** to be decided with the eval cases. Today it runs on Opus and one question
   cost about $0.07; trying Sonnet is proposed.

## Rules from the requests that it applies
- With more than one match the bot asks which, showing two or three data points to tell them apart.
- If the data doesn't exist, it says "I don't have that data" and offers to ask for it; it never invents it.
- Lists show at most 5 and offer to see more.
- Everyone sees all the franchise's sales; each person's commissions are only seen by them and the owner
  sees them all.

## Update 2026-10-03: a list of operations is ordered and built by code (Edgar: "deberia darlas en orden ... una lista bien ordenada")

**Found in a real chat:** "Que cotizaciones tengo" came out as folios 2, 6, 4, 3: the order was the best name match, then active first, then the registration date, so the folio did not rule; and the wording changed from one answer to the next (a bullet, a dash, and a comment of the model's own: "El folio 3 parece duplicado del 2").
**Was it in the designs?** Decision 4 above has the model write the answer and the code check its figures, with the code's rendering as the fallback; nothing said how a LIST must look or in which order. A gap, not a flaw of the design: it was never decided.
**Order** (`search_operations`): the best name match, then ACTIVE before cancelled, then the NEWEST folio first, a record with no folio last. The newest on top because the list shows at most 5 and a cap must never hide the last one registered.
**Form (DEVIATION from decision 4, declared; Edgar approved it):** when the person asks for SEVERAL operations and names none in particular (the plan is `search_operations` and not `one_operation`), the answer is built by code and no model writes it: a header ("Tienes 4 cotizaciones:", or "Tienes 9 cotizaciones; te muestro las 5 primeras:"), one line per operation with the same fields in the same order (folio, with the type when the list mixes quotes and sales and "(cancelada)" when it is; client; destination; departure date or "sin fecha de salida"; price or "sin precio"; the balance of an active sale), and one footer. Nothing is added: no commission, no phone, no comment. The model keeps the questions about ONE operation and about figures. **Costs:** a list no longer carries the extra detail the model sometimes added (hotel, commission, payments), and a list question costs no model call. **Heuristic named:** that "several operations, none named" is a list the person wants to read; what would replace it is a field in the plan that says it.

**Measured with the real model (2026-10-03):** the same question gives the same text (3 of 3), in the order above, and "dime del folio N" after a list reaches ONE operation. **A finding that changed the footer:** the first footer said "dime su folio", and right after it the real router answered "No estoy seguro de lo que necesitas" to "dime del folio 7003" (4 of 4) while "folio 7003", "dame el detalle del folio 7003" and the like worked: the invitation itself pushed the router to read a reply to the bot. The footer is now "escribe «folio» y su número", and the four phrasings worked after a list (2 runs of 4, plus the 3 runs of the scenario). A list must not carry an invitation the next message cannot follow: if the footer is changed again it has to be measured the same way.

### Update 2026-10-03 (later the same day): the list as cards, from the smallest folio to the largest

Edgar saw the first version on his phone and did not like it: "no me gusta los puntos que usas como separadores", and "no la 4 abajo de la 6". **Research (pages opened):** no source of WhatsApp or Meta defines how a list must look. What the guides say: short messages, one idea per message, say how many items there are ([codewords](https://www.codewords.ai/blog/how-to-design-whatsapp-bot-conversations)); more than ~400 characters lowers the full-read rate on a phone and scrolling lowers it further, figures from a blog ([wa.expert](https://wa.expert/pages/whatsapp-message-length-guide)); the body limit is 4096 characters ([Meta](https://developers.facebook.com/docs/whatsapp/cloud-api/messages/text-messages)). The interactive list message was discarded: its rows hide behind a button and their titles are cut at 24 characters, so it is for choosing, not for reading. The format is therefore a judgement, and Edgar looked at a real sample on his phone before approving it.
**Form:** a bold header ("Tienes 4 cotizaciones"), then one CARD of two lines per operation: the folio and the client in bold, then the detail separated by commas (destination, departure date or "sin fecha", price or "sin precio", the balance of an active sale); a blank line between cards; the cancelled ones under their own title "🔴 Canceladas" (and the others under "🟢 Activas" when there is a cancelled one): the two circles are the only decoration; no separator characters between the fields; the marks of the formatting inside a client's name are removed so they cannot break the bold line. **Order:** the query still PICKS the newest (a cap of 5 must never hide the last one registered) and the list SHOWS them from the smallest folio to the largest, active group first. Edgar: with the newest on top it "looked disordered" (6 above 4). **Footer:** "Para ver todos los datos de una, escribe por ejemplo «folio 6»", an example that is a folio in the list.

### Update 2026-10-03 (later): the detail of ONE operation is a card too (CST-10)

Edgar, seeing the detail of folio 1 as one run-on paragraph written by the model: "cuando da el detalle creo que también debería ser en un formato ordenado de lista", and "para detalle de ambas, cotizaciones y ventas". **Research (pages opened):** the same guides as for the list: format the text so it is easy to read, with line breaks and bold for what matters, no paragraphs ([Infobip](https://www.infobip.com/docs/answers/create-chatbot/design-guidelines), [ParallelHQ](https://www.parallelhq.com/blog/chatbot-ux-design)); neither says how to order the fields, so the groups are a judgement and Edgar approved a mock with the data of his folio 1 before it was built.
**Form:** `compose_answer.render_detail`: the folio and the client in bold, the state ("Venta activa", "Cotización cancelada (motivo: ...)": a lost quote reads as cancelled, CAN-09), then the groups *Viaje* (destination, departure city, dates, hotel, flights as Ida / Vuelta, passengers or counts), *Dinero* (price, what it was quoted at if it changed, paid, balance, due date, commission), *Abonos* (one line per payment, saying what was paid when it was in another currency), *Reserva* (supplier, booking number, salesperson, the client's phone, the date of the sale or of the quote) and *Notas* (cut at 300 characters); one "label: value" per line, no separator marks, a group with nothing to say is not shown, and ONE last line "Sin registrar: ..." with what is missing. The commission appears only when the tool let this person see it (rule CST-05), and a hidden one is not called missing. The marks of the formatting inside any value are removed.
**When:** only when the WHOLE message asks for the operation (`find_operation.asks_for_a_folio`: "folio 7", "dime del folio 7", "detalle del folio 7"; the phrase the footer of a list invites). **A rule, declared, for a PRESENTATION decision and not for routing** (the router prompt handles the routing, document 13): the plan has no field that says "the whole record", and adding one changes the model's contract and needs a new measurement; the rule is whole-message only, so any other word ("a qué hora sale el folio 7") keeps the model's prose answer. What would replace it: a field in the plan. **Cost:** no model call for the card. A folio that does not exist is said with its number.
**Not covered, on purpose:** "dime de Norma" (a name, not a folio) keeps the model's prose; it can use the card when the plan says it asks for the whole record.

### Update 2026-10-03 (later still): the card by NAME, decided by the plan (CST-11)

Edgar, after the card by folio: "por nombre no debería salir igual?". By name a rule cannot tell "dime de Norma" (the whole record) from "cuánto debe Norma" (one fact), so the MODEL decides what is asked and the CODE decides how it looks: the plan (`plan_query.QueryPlan`) has a new field, `whole_record`: true when the person asks for the operation ITSELF, all its data or its details, with no particular fact; false for one thing, a list, a count or a figure. The check keeps it only with `search_operations` and `one_operation` (`CheckedPlan`), so a list can never be a card. Practice, from pages opened this session: the model understands and the code acts (Rasa CALM, Red Hat); the simplest solution first (Anthropic); an evaluation that mirrors real use and has edge cases ([Anthropic, develop tests](https://platform.claude.com/docs/en/test-and-evaluate/develop-tests)).
**Flow:** `whole_record` and one operation: the card (`render_detail`), no model writes it; two matches ask "¿De cuál hablas?" and the choice gets the card too (the question stores `whole_record`); with an operation in focus and no name ("dame todos los datos de esa") it is that operation's card. The rule `asks_for_a_folio` stays as the FLOOR for "folio N" (it works even if the plan misses). **Declared deviation from decision 4** (as the list and the card by folio); **a change in the model's contract** (a new required field of the plan), measured.
**Measured on the plan's production model (Haiku 4.5), 28 new cases `plan_cases.json` x 3 runs (`run_node_cases.py --node plan_query`, new):** before the field (tool and one operation only) 26, 25, 26 of 28; after 27, 26, 25 of 28. Of the 23 cases of "the whole record" or "one fact" the field was wrong ONCE (`w08`, which already failed on `one_operation` before) and never gave the card for a single fact. The misses that exist before and after are not from this change: `f05` ("cuál es el teléfono de Luis": the plan says `unsupported` or the directory, 3 of 3 both times) and `l01` ("qué ventas tengo": the plan sends it to the totals instead of the list **6 of 10 with the new prompt and 6 of 10 with the old one**; a separate finding, proposed to Edgar). Real model end to end: the scenario `query_the_detail_by_name_...` (a sale and a quote by name, one fact in prose, two Julián and the choice).

### Update 2026-10-03 (the same day): "qué ventas tengo" is the list, not the totals (CST-12)

**Found while measuring the card by name, not asked for:** the plan chose `aggregate_summary` / `sales_by_period` for "qué ventas tengo" **6 times in 10** (with the old prompt and with the one that added `whole_record`), so the person got a summary of totals instead of the list they asked to see; the list that Edgar had approved appeared only the other 4 times. **Cause (the context the model saw, before any rule):** the plan prompt defined `sales_by_period` as "how much was sold" and `search_operations` as "look up sales or quotes", and never said that asking to SEE what one has is a list. **Fix (two sentences, the practice of the guide opened, [Anthropic, prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices): say why, and give 3 to 5 examples):** asking to see what the person has ("qué ventas tengo", "mis ventas", "mis cotizaciones") is a list because they want to read the sales; `aggregate_summary` is a FIGURE the person asks HOW MUCH or HOW MANY of ("cuánto vendí este mes", "cuántas ventas hice en septiembre"), and `sales_by_period` is only for those totals.
**Measured on the plan's production model (Haiku 4.5), 10 new cases (`l06`-`l10` ways of asking for the list, `a01`-`a05` the totals that DO belong to `sales_by_period`) and `l01`, 5 runs:** before 9, 10, 10, 11, 9 of 11 (`l01` failed 4 of 5, `l06` "mis ventas" 2 of 5, the five totals never); after **11, 11, 11, 11, 11**. **Regression, the other 27 plan cases, 3 runs:** 26, 25, 26 of 27 (before: the same band); `f05` ("cuál es el teléfono de Luis") fails 3 of 3 before and after, a finding of its own (the plan reads a phone as the supplier directory's), and `w09` failed once in three, within the noise. Real model end to end: the scenario `query_what_sales_do_i_have_...`.
