# -*- coding: utf-8 -*-
"""A simulated salesperson for the agent evaluations (2026-10-20). It replaces the keyword script of `agent_pilot.Person`, which answered by looking for words in what the bot wrote: when the agent wrote «Anoté a Hotel Do como
mayorista. Solo me falta tu comisión», the script saw «mayorista» and answered «Hotel Do» forever. A person answers WHAT IS ASKED. τ-bench does the same: the user is simulated by a model that knows the facts of the task and nothing else.

Two parts, so the evaluation stays deterministic where the protocol is structured:
- the **confirmation protocol** is code (a summary with «¿La registro así?» / «¿Lo cambio así?» / «¿Lo registro así?» gets the next item of `on_proposal`; «¿qué quieres corregir?» gets `fix`): it is the buttons, not language;
- everything else is a small model (Haiku 5.5) given ONLY the facts of the scenario. It answers what the assistant asked, all of it in one message, adds nothing, and says it does not have a fact it was not given. The same simulator and the same facts serve every arm (the bot as it is and the agent), so neither gets questions it can match by keyword.

Cost: about $0.0003 a turn, added to the run's meter.
"""
from __future__ import annotations

import re

from staff_bot_v2 import llm
from staff_bot_v2.nodes.ask_for_data import normalize

MODEL = "claude-haiku-5-5"
DEFAULTS = {"commission": "mi comisión es de 1,500 pesos", "price_basis": "es el total", "same_trip": "sí, es el mismo viaje, otra opción",
            "operation_date": "hoy", "on_proposal": ["si"], "fix": "el proveedor es Hotel Do"}   # NO default client or supplier: a scenario that does not give one has no such fact (the first version volunteered them against the scenario's own message)

SYSTEM = """<role>
You play a salesperson at a Mexican travel agency who is chatting on WhatsApp with their assistant. You write ONLY the salesperson's next message, in informal Spanish, short (one or two lines).
</role>

<rules>
1. Answer what the assistant asked, all of it in one message, using only the facts below. Add nothing it did not ask for.
2. If it asks for something that is not in the facts, say you do not have that fact ("no tengo ese dato") and do not invent it.
3. If it offers options and asks which, pick the one the facts point to, naming it.
4. If it asks you to confirm something that is already true, say so in a few words; do not repeat what it knows.
</rules>

<facts>
{facts}
</facts>"""


def facts_text(facts: dict) -> str:
    f = {**DEFAULTS, **{k: v for k, v in facts.items() if k in DEFAULTS or k in ("data", "client", "supplier", "also")}}
    lines = []
    if f.get("client"):
        lines.append(f"- The client's full name: {f['client']}.")
    if f.get("supplier"):
        lines.append(f"- The wholesaler (supplier): {f['supplier']}.")
    lines += [f"- Your commission: {f['commission']}.",
              "- Every amount is in Mexican pesos.",
              f"- If asked whether a price is the total of the trip or per person: {f['price_basis']}.",
              f"- The day the quote was made: {f['operation_date']}.",
              f"- If asked whether a new quote is another option of the same trip or a separate trip: {f['same_trip']}."]
    if f.get("also"):
        lines.append(f"- Also, if it is asked: {f['also']}")   # a fact of the scenario that has no field of its own (2026-10-20: «whose is the file I sent»; the keys the simulator did not know were silently ignored)
    if f.get("data"):
        lines.append(f"- If asked for the trip's data: {f['data']}.")
    else:
        lines.append("- Trip data (destination, dates, price, hotel): only what you wrote in your messages or what the page of the link says; you have no other data.")
    return "\n".join(lines)


class SimPerson:
    def __init__(self, key: str, meter: dict, facts: dict):
        import anthropic
        self.client, self.meter, self.facts = anthropic.Anthropic(api_key=key), meter, facts
        self.proposals = 0
        self.system = SYSTEM.format(facts=facts_text(facts))

    def _structured(self, bot_said: str) -> str | None:
        said = normalize(bot_said)
        f = {**DEFAULTS, **self.facts}
        if any(p in said for p in ("la registro asi", "lo cambio asi", "lo registro asi", "lo registro", "esto entendi")) and ("?" in bot_said):
            seq = f["on_proposal"]
            reply = seq[min(self.proposals, len(seq) - 1)]
            self.proposals += 1
            return reply
        if "que quieres corregir" in said or ("corregir" in said and "?" in bot_said):
            return f["fix"]
        return None

    def answer(self, conversation: list[tuple[str, str]]) -> str:
        """`conversation`: [("user"|"bot", text), ...] so far; the last item is what the assistant just said."""
        last = conversation[-1][1] if conversation and conversation[-1][0] == "bot" else ""
        if (fixed := self._structured(last)) is not None:
            return fixed
        if self.meter["spent"] >= self.meter["cap"]:
            raise SystemExit(f"spend cap of ${self.meter['cap']:.2f} reached: aborting")
        turns, role = [], None
        for who, text in conversation[-8:]:
            role_now = "user" if who == "bot" else "assistant"   # for the simulator, the bot's words are what it HEARS and its own earlier replies are what it SAID
            if turns and turns[-1]["role"] == role_now:
                turns[-1]["content"] += "\n" + text
            else:
                turns.append({"role": role_now, "content": text})
        if not turns or turns[0]["role"] != "user":
            turns.insert(0, {"role": "user", "content": "(empieza la conversación)"})   # the API wants a user turn first; what the salesperson wrote before stays in view
        text = ""
        for _ in range(2):   # a reply can come back with no text (the model spent its budget thinking): ask once more with more room, never answer for it
            response = self.client.messages.create(model=MODEL, system=self.system, messages=turns, max_tokens=1000)
            usage = response.usage
            read, wrote = getattr(usage, "cache_read_input_tokens", 0) or 0, getattr(usage, "cache_creation_input_tokens", 0) or 0
            self.meter["spent"] += llm._cost_usd("anthropic", MODEL, usage.input_tokens + read + wrote, usage.output_tokens, read, wrote)
            self.meter["calls"] += 1
            text = "".join(block.text for block in response.content if block.type == "text").strip()
            if text:
                break
        if not text:
            raise RuntimeError("the simulated person returned no text twice: the run is not valid")   # a silent filler («continúa») derailed conversations and was counted against the arm (2026-10-20)
        return re.sub(r"^\s*(salesperson|vendedor[a]?|persona)\s*:\s*", "", text, flags=re.IGNORECASE)
