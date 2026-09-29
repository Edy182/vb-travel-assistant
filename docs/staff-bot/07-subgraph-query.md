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
