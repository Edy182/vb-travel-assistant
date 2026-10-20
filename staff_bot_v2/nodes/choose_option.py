# -*- coding: utf-8 -*-
"""`choose_option`: which option of an open question a typed reply means (2026-10-18; Edgar: «si es inteligente por definición en ese momento entiende la oración»).

When the bot asks a question with options («¿Cuál cancelo?», «¿Es el total o es por persona?») and the person ANSWERS WITH WORDS that the code cannot match («la de Cancún», «el de Marisol», «es lo que cobra por todo el
viaje»), the code used to answer «No te entendí. Toca una opción» (`ask_for_data.match_option`: a tap, a number, the exact label or a part of ONE label). Here the model reads the words against the options that the code
stored and returns the NUMBER of the one they mean, or none. It is the generalisation of `documents_agent.interpret_owner_reply` (the same idea for «¿de quién es este archivo?»), under the same rules:

- the model never writes a value: it returns a position in the list the code stored, and the answer goes on as if that option had been tapped; the code checks that the number exists;
- the words that decided it must be in the reply (`decisive_words`, checked by code): a choice with no evidence in what the person wrote is ignored;
- the plain matching always goes first (a tap, a number, a label: no model call), and a person who tapped is never second-guessed;
- anything the model cannot decide («no sé», another request, two options that fit, a name that is not in the list) leaves the old behaviour: the question is asked again.

DEVIATION from document 15, decision 7 («no model in this piece»), the same one `DOCUMENTS_SAVE_AGENT` already made for one question: declared here and accepted by Edgar. Always on (measured 16/16 three times; no variable:
undoing it is a revert). It sees the question, the options (their labels and descriptions) and the reply, and the last lines of the conversation: never ids, permissions or other data of the agency.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import json

from pydantic import BaseModel, Field

from staff_bot_v2 import llm, prompts, spend
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind, Reply, _first_line, match_option, normalize
from staff_bot_v2.nodes.common import Conversation, conversation_text

NODE = "choose_option"
MAX_OUTPUT_TOKENS = 200
MAX_REPLY_CHARS = 300
MAX_OPTIONS = 10


class OptionChoice(BaseModel):
    option_number: int | None = Field(description="The number of the option the reply means, counting from 1, or null when the reply does not clearly mean exactly one of them.")
    decisive_words: str | None = Field(description="The words of the reply, copied exactly, that decide it; null when option_number is null.")


SYSTEM_PROMPT = f"""<role>
You read the typed reply of a salesperson of a Mexican travel agency to a question that a WhatsApp assistant asked with a numbered list of options, and say which option the reply means. You decide only that; you do not answer the person or act.
</role>

<inputs>
Each turn you get the question the assistant asked, the numbered options (each with a label and, sometimes, a description), the last lines of the conversation (possibly none) and the person's reply. Messages are short, informal Spanish.
</inputs>

<definitions>
The reply means an option when a reasonable person reading the question and the list would pick that one from the reply alone: it names the option or something that only that option has (a client, a destination, a date, an amount, a position: «la primera», «el último»), or says in other words what the option says. The reason it matters: the answer is applied as if the person had tapped that option, and a wrong pick changes the wrong operation.
The reply does not mean any option when it is not an answer (another request, a question, thanks, a complaint), when it says it does not know, when two or more options fit it equally, or when it names something that is not in the list.
</definitions>

<rules>
1. Return option_number only when exactly one option fits. When two fit, or you are unsure, return null: the assistant will ask again, and asking again costs the person one tap while a wrong pick costs a correction. Why: the list is small and a tap is cheap.
2. decisive_words are the words of the reply, copied exactly, that made you choose. The code rejects a choice whose words are not in the reply.
3. Count the options from 1 in the order given. Never invent an option that is not listed.
4. A reply that starts a different request («mejor cancela la otra», «cuánto llevo de comisión») is not an answer: null.
5. A reply that gives its own value for what the question is about (an amount of its own, a name, a date) instead of choosing between the options is not a choice: null, even when it also says a word of one option. Why: the value is read by whoever reads that answer, and picking the option would apply the value the assistant had read before, throwing away the one the person just gave.
</rules>

<examples>
<example>
The question asks which operation is meant; the options are «Cancún · Julián Rivas» and «Punta Cana · Marisol Ruiz»; the reply is «la de Punta Cana»: option 2, decisive words «Punta Cana».
</example>
<example>
The question asks which operation is meant; the options are two operations to Cancún of different clients; the reply is «la de Cancún»: null, both fit.
</example>
<example>
The question asks whether the amount is the total or per person; the reply is «es lo que cobra por todo el viaje»: the option that says total, decisive words «por todo el viaje».
</example>
<example>
The question asks whether the amount is the total or per person; the reply gives another amount with the word total: null, the person is giving the figure, not choosing.
</example>
<example>
The reply is «gracias» or «no sé»: null.
</example>
</examples>

{prompts.untrusted("choose the option")}"""


def _numbered(options: list[Option]) -> str:
    return "\n".join(f"{i}. {o.label}" + (f" ({o.description})" if o.description else "") for i, o in enumerate(options[:MAX_OPTIONS], 1))


def _prompt(question: str, options: list[Option], reply: str, conversation: Conversation | None) -> str:
    return (f"<question>\n{question}\n</question>\n<options>\n{_numbered(options)}\n</options>\n<conversation>\n{conversation_text(conversation)}</conversation>\n"
            f"<reply>\n{json.dumps(reply[:MAX_REPLY_CHARS], ensure_ascii=False)}\n</reply>")


def checked(choice: OptionChoice, reply: str, options: list[Option]) -> int | None:
    """The position (from 1) the model chose, if it is in the list AND its decisive words are in the reply; None otherwise. The model is not trusted with either."""
    number = choice.option_number
    if number is None or not 1 <= number <= min(len(options), MAX_OPTIONS):
        return None
    words = normalize(choice.decisive_words or "")
    if not words or words not in normalize(reply):
        return None
    return number


def interpret_option_reply(conn, adapter: llm.ProviderAdapter, user, question_id: int, text: str, conversation: Conversation | None = None) -> Reply | None:
    """A typed reply that no option matches by itself, read by the model against the options the code stored: a `Reply` that carries the NUMBER of that option (the answer then goes on as the tap of it), or None to
    leave the old behaviour. None too when the question has no options, when the plain matching already understands the words, or when the model cannot decide. A budget or provider-cap error is NOT caught here."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    with conn.cursor() as cur:
        cur.execute("SELECT data, options FROM pending_questions WHERE id = %s AND tenant_id = %s AND vendedor_id = %s AND status = 'open' AND (expires_at IS NULL OR expires_at > now())", (question_id, tenant_id, person))
        row = cur.fetchone()
    conn.commit()
    if row is None:
        return None
    data, raw_options = row
    options = [Option(**o) for o in (raw_options or [])]
    if not options or not text.strip() or match_option(Reply(text=text), options, question_id) is not None:
        return None
    try:
        question = _first_line(QuestionKind(data["kind"]), data.get("subject", {}))
    except Exception:  # noqa: BLE001 - a question whose first line cannot be rebuilt is still answerable from its options
        question = "(the question the assistant asked)"
    try:
        choice = spend.call_model_with_spend(conn, tenant_id, NODE, adapter, system=SYSTEM_PROMPT, user=_prompt(question, options, text, conversation), schema=OptionChoice,
                                             salesperson_id=person, max_tokens=MAX_OUTPUT_TOKENS).output
    except llm.InvalidOutputError:
        return None
    number = checked(choice, text, options)
    return Reply(text=str(number)) if number is not None else None
