# -*- coding: utf-8 -*-
"""PILOT (an experiment, not production; 2026-10-19, Edgar): does ONE agent that sees the whole conversation and calls our own functions as tools handle the messy sequences of Gisela's real chats better than the
bot as it is (a router that classifies each message, then fixed steps)?

    python evals/staff_v2/agent_pilot.py --arm agent --only elia --runs 2
    python evals/staff_v2/agent_pilot.py --arm bot,agent --runs 2 --cap 2 --approved 2

What it measures, and why it is built this way (sources read 2026-10-19: Anthropic, «Building effective agents» and «Effective context engineering for AI agents»; Sierra, «τ-bench»):

- **The result is the state of the database, not the words** (τ-bench compares the final state with a goal state): each scenario ends when the person's goal is done or after `MAX_TURNS`, and a check reads what is left (the operations written, the drafts left open).
- **Reliability, not one lucky run** (τ-bench's `pass^k`): every scenario runs `--runs` times and an arm passes a scenario only if ALL its runs pass.
- **Both arms get the same franchise, the same messages and the same simulated person.** The person is a small deterministic responder (it answers the question it is asked from a list of facts: the supplier, the commission, «es el total»…), so neither arm gets a script that fits its own questions.
- **The agent writes nothing by itself.** Its tools are our functions: a draft is saved through the same parser the panel uses (`change_tools.parse_value`), «what is missing» is `operation_data.missing`, the proposal is `registration.propose_registration`, and the write is the person's confirmation executed by the harness
  (`register_flow.handle_proposal`), exactly like the tap in production. The rules of the product live in those functions, not in the agent's prompt, which stays short (Anthropic: «the right altitude», few rules, tools that return what is wrong).
- Tools are few and do not overlap (`open_drafts`, `save_draft`, `read_link`, `similar_clients`, `propose_registration`, `discard_draft`).

NOT measured here: cost per message at scale, latency, voice, documents, payments, reminders, the other nine requests. A win here means «worth a bigger test», not «replace the router».

Spend: hard cap (`--cap`) and the daily ledger of `spend_guard`; above $0.20 it needs `--approved` (Edgar's file).
"""
import argparse
import atexit
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import date

from dotenv import load_dotenv

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import spend_guard  # noqa: E402
from conversations_real import Metered, build, text_of  # noqa: E402
from staff_bot_v2 import alternatives, confirm, download_links, drafts, links, llm, registration, register_flow  # noqa: E402
from staff_bot_v2.dev import prepare_test_database  # noqa: E402
from staff_bot_v2.nodes.ask_for_data import normalize  # noqa: E402
from staff_bot_v2.nodes.change_tools import parse_value  # noqa: E402
from staff_bot_v2.nodes.write_operation import similar_clients  # noqa: E402
from staff_bot_v2.operation_data import Kind, OperationData, missing, problems  # noqa: E402
from staff_bot_v2.tests._factories import make_salesperson  # noqa: E402

AGENT_MODEL = "claude-sonnet-5-5"
USE_PRINCIPLE = False
TODAY = date(2026, 9, 29)   # the scene's own «today» (`Scene.say` stamps 2026-09-29): the bot reads it from the message; the agent is told it, like production does
MAX_TURNS = 14
MAX_TOOL_STEPS = 8

# ---------------------------------------------------------------- the agent

SYSTEM = """Today is Tuesday 2026-09-29 (Mexico City). «hoy» means that day.

You are Voyage, the WhatsApp assistant of a salesperson at a Mexican travel agency. You answer in Spanish, short and plain, one idea per message, like a competent colleague. Here the job is to REGISTER QUOTES: the person sends data, a link or a file of a quote and you keep it in a draft until it is complete, then show a summary and wait for their yes.

How you work:
- You see the whole conversation. A message continues what is already open: before you start a draft, look at the open drafts (open_drafts). If the person sends the data of a quote they were already building, put it in THAT draft; never make a second draft of the same quote.
- A link of a supplier's quote is opened with read_link. Put in the draft only what the page says. Never invent a value.
- What is missing, and what is wrong, comes back from save_draft. Ask the person for what is missing, all at once when they are few, in their own words.
- A price is saved only when it is the TOTAL for the whole trip. If a page or a message gives an amount and does not say whether it is the total or per person, ask «¿Es el total del viaje o es por persona?» and wait; never guess and never multiply or divide.
- The day the quote was made is always asked when the person did not say it («hoy» is a valid answer); never assume it.
- Dates go to save_draft as YYYY-MM-DD. Money as digits only. The client's name needs a first name and a last name.
- Before you propose a registration, check similar_clients for the name; when the same client already has an open quote to that destination, propose_registration will tell you: ask whether the new one is ANOTHER OPTION of that same trip or a separate trip, and pass the answer.
- To register, call propose_registration and show the person its summary EXACTLY, then ask them to confirm, correct or discard. You never write anything yourself: the person's confirmation does it, and you will be told when it happened.
- If the person says to correct, ask what, apply it to the same draft and propose again."""

PRINCIPLE = """

One principle about sources: what the person says in their own messages outranks what you read in a document or a page. If they give a value that differs from the page (a price, a date, a hotel, a name), keep the person's value and say so in one short line; the page only fills what the person did not say."""

TOOLS = [
    {"name": "open_drafts", "description": "The person's open drafts: id, the fields each one has and what each one still lacks. Call it before starting a new draft.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "save_draft", "description": "Create a draft (no draft_id) or update one (draft_id) with the fields you were told or read. Returns the draft, what is still missing and what is wrong. Only pass fields you know.",
     "input_schema": {"type": "object", "properties": {
         "draft_id": {"type": "integer"},
         "fields": {"type": "object", "properties": {
             "client_name": {"type": "string", "description": "first name and last name"}, "destination": {"type": "string"},
             "departure_date": {"type": "string", "description": "YYYY-MM-DD"}, "return_date": {"type": "string", "description": "YYYY-MM-DD"},
             "price": {"type": "string", "description": "TOTAL price of the whole trip, digits only"}, "commission": {"type": "string", "description": "the salesperson's commission, digits only"},
             "supplier": {"type": "string", "description": "the wholesaler's name"}, "hotel": {"type": "string"},
             "operation_date": {"type": "string", "description": "the day the quote was made, YYYY-MM-DD"}, "adults": {"type": "string"}}}},
         "required": ["fields"]}},
    {"name": "read_link", "description": "Open the link of a supplier's quote and return the text of the page.",
     "input_schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}},
    {"name": "similar_clients", "description": "Clients the franchise already has whose name is similar to this one.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "propose_registration", "description": "Build the summary of a COMPLETE draft for the person to confirm. If the same client already has an open quote to that destination it answers needs_answer: ask the person and call it again with same_trip_as_quote_id (the id of that quote) or separate_trip true.",
     "input_schema": {"type": "object", "properties": {"draft_id": {"type": "integer"}, "same_trip_as_quote_id": {"type": "integer"}, "separate_trip": {"type": "boolean"}}, "required": ["draft_id"]}},
    {"name": "discard_draft", "description": "Throw a draft away (only when the person asks, or it is a duplicate of another draft).",
     "input_schema": {"type": "object", "properties": {"draft_id": {"type": "integer"}}, "required": ["draft_id"]}},
]
TOOLS[-1]["cache_control"] = {"type": "ephemeral"}

FIELD_OF = {"client_name": "client_name", "destination": "destination", "departure_date": "departure_date", "return_date": "return_date", "price": "price", "commission": "commission",
            "supplier": "supplier", "hotel": "hotel", "operation_date": "operation_date", "adults": "adults"}
SLOT_OF = {"client_name": "primary_passenger", "supplier": "supplier_name"}


class AgentWorld:
    """What the agent's tools do, on the scene's own database, through the product's own functions."""

    def __init__(self, scene, pages: dict[str, str]):
        self.scene, self.pages, self.conn = scene, pages, scene.conn
        self.tenant, self.person = scene.tenant, scene.person
        self.pending_proposal: int | None = None

    # -- helpers
    def _fields_of(self, data: OperationData) -> dict:
        out = {}
        for key in ("primary_passenger", "destination", "departure_date", "return_date", "price", "commission", "supplier_name", "hotel", "operation_date", "adults"):
            value = getattr(data, key)
            if value not in (None, ""):
                out[key] = str(value)
        return out

    def _state(self, draft_id: int, data: OperationData) -> dict:
        return {"draft_id": draft_id, "fields": self._fields_of(data), "missing": [f.value for f in missing(data, TODAY)], "problems": [p.code for p in problems(data)]}

    # -- tools
    def open_drafts(self) -> dict:
        with self.conn.cursor() as cur:
            cur.execute("SELECT id, payload FROM drafts WHERE tenant_id = %s AND vendedor_id = %s AND status = 'open' ORDER BY id", (self.tenant, self.person))
            rows = cur.fetchall()
        self.conn.commit()
        return {"drafts": [self._state(i, OperationData.from_dict(p)) for i, p in rows]}

    def save_draft(self, fields: dict, draft_id: int | None = None) -> dict:
        current = None
        if draft_id is not None:
            found = drafts.load_draft(self.conn, self.tenant, self.person, draft_id)
            if found is None:
                return {"error": "that draft is not open"}
            current = found.data
        data = current or OperationData(kind=Kind.QUOTE, currency="MXN", commission_currency="MXN")
        errors, changes = {}, {}
        for key, raw in (fields or {}).items():
            if key not in FIELD_OF or raw in (None, ""):
                continue
            try:
                value = parse_value(FIELD_OF[key], str(raw))
            except ValueError as error:
                errors[key] = str(error)
                continue
            changes[SLOT_OF.get(key, key)] = value
        data = data.with_(**changes)
        if draft_id is None:
            draft_id = drafts.create_draft(self.conn, self.tenant, self.person, data, doubts={}, model=AGENT_MODEL).id
        else:
            drafts.update_draft(self.conn, self.tenant, self.person, draft_id, data, {})
        return {**self._state(draft_id, data), "not_saved": errors}

    def read_link(self, url: str) -> dict:
        if not links.host_allowed(links.host_of(url)):   # the same list the bot obeys: a link of any other site is never opened
            return {"error": "only the links of the wholesalers' portals are opened"}
        text = self.pages.get(url)
        return {"text": text} if text else {"error": "the page could not be opened"}

    def similar_clients(self, name: str) -> dict:
        found = similar_clients(self.conn, self.tenant, name, None)
        return {"clients": [{"id": c.id, "name": c.name, "operations": c.operations} for c in found]}

    def propose_registration(self, draft_id: int, same_trip_as_quote_id: int | None = None, separate_trip: bool = False) -> dict:
        found = drafts.load_draft(self.conn, self.tenant, self.person, draft_id)
        if found is None:
            return {"error": "that draft is not open"}
        data = found.data
        lacking = missing(data, TODAY)
        if lacking or problems(data):
            return {"error": "not complete", "missing": [f.value for f in lacking], "problems": [p.code for p in problems(data)]}
        if same_trip_as_quote_id is not None:
            with self.conn.cursor() as cur:
                cur.execute("SELECT COALESCE(alternative_of, id) FROM operations WHERE id = %s AND tenant_id = %s", (same_trip_as_quote_id, self.tenant))
                row = cur.fetchone()
            self.conn.commit()
            if row is None:
                return {"error": "that quote does not exist"}
            data = data.with_(alternative_of=row[0], alternative_answer="alternative")
        elif separate_trip:
            data = data.with_(alternative_answer="separate")
        elif data.kind == Kind.QUOTE:   # «another option of the trip» is a question about QUOTES
            others = alternatives.find_alternatives(self.conn, self.tenant, data)
            if others:
                return {"needs_answer": "same_trip", "open_quotes_of_this_client_and_destination": [
                    {"quote_id": o.operation_id, "reference": o.folio_number, "destination": o.destination, "departure": str(o.departure_date), "supplier": o.supplier_name, "price": str(o.price)} for o in others]}
        proposal, messages = registration.propose_registration(self.conn, self.tenant, self.person, data, today=TODAY, doubts={}, draft_id=draft_id)
        self.pending_proposal = proposal.id
        return {"summary_to_show": messages[0].body}

    def discard_draft(self, draft_id: int) -> dict:
        reply = register_flow.discard_draft(self.conn, self.scene.person_state(), draft_id, self.scene.storage)
        return {"done": True, "said": (reply.get("result") or {}).get("data", {}).get("text", "")}

    def run(self, name: str, args: dict) -> dict:
        try:
            return getattr(self, name)(**args)
        except TypeError as error:
            return {"error": f"bad arguments: {error}"}

    # -- the person's tap, executed by the harness like production does
    def tap(self, text: str) -> str:
        """What the harness appends to a message that is a confirm / correct / discard of the open proposal."""
        if self.pending_proposal is None:
            return ""
        reply = confirm.read_reply(text)
        proposal_id, self.pending_proposal = self.pending_proposal, None
        user = self.scene.person_state()
        if reply == confirm.Reply.YES:
            said = register_flow.handle_proposal(self.conn, user, "confirm_proposal", proposal_id, today=TODAY, storage=self.scene.storage)
            data = (said.get("result") or {}).get("data", {})
            return f"\n[system: the person confirmed; it was registered with reference {data.get('folio_number')}]"
        if reply == confirm.Reply.FIX:
            confirm.discard(self.conn, self.tenant, self.person, proposal_id)
            return "\n[system: the person asked to correct; the proposal was set aside; the draft is still open]"
        if reply == confirm.Reply.DISCARD:
            register_flow.handle_proposal(self.conn, user, "discard_proposal", proposal_id, today=TODAY, storage=self.scene.storage)
            return "\n[system: the person discarded it; nothing was registered]"
        self.pending_proposal = proposal_id
        return ""


class Agent:
    def __init__(self, key, meter, world: AgentWorld):
        import anthropic
        self.client, self.meter, self.world = anthropic.Anthropic(api_key=key), meter, world
        self.messages: list[dict] = []
        self.steps = 0

    def say(self, user_text: str) -> str:
        self.messages.append({"role": "user", "content": user_text})
        for _ in range(MAX_TOOL_STEPS):
            if self.meter["spent"] >= self.meter["cap"]:
                raise SystemExit(f"spend cap of ${self.meter['cap']:.2f} reached: aborting")
            response = self.client.messages.create(model=AGENT_MODEL, max_tokens=1024, system=[{"type": "text", "text": SYSTEM + (PRINCIPLE if USE_PRINCIPLE else ""), "cache_control": {"type": "ephemeral"}}], tools=TOOLS, messages=self.messages)
            usage = response.usage
            read, wrote = getattr(usage, "cache_read_input_tokens", 0) or 0, getattr(usage, "cache_creation_input_tokens", 0) or 0
            # the API's `input_tokens` leaves the cached parts out; `llm._cost_usd` wants the TOTAL of the prompt (found 2026-10-19: without this the meter under-counted and the cap protected nothing)
            self.meter["spent"] += llm._cost_usd("anthropic", AGENT_MODEL, usage.input_tokens + read + wrote, usage.output_tokens, read, wrote)
            self.meter["calls"] += 1
            self.messages.append({"role": "assistant", "content": [block.model_dump() for block in response.content]})
            calls = [b for b in response.content if b.type == "tool_use"]
            if not calls:
                return "".join(b.text for b in response.content if b.type == "text").strip()
            self.steps += len(calls)
            self.messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": c.id, "content": json.dumps(self.world.run(c.name, c.input), ensure_ascii=False)} for c in calls]})
        return "(the agent used all its steps without answering)"


# ---------------------------------------------------------------- the simulated person and the scenarios

@dataclass
class Scenario:
    name: str
    opening: list[str]
    facts: dict
    check: object                       # (scene, baseline_operation_id) -> list of problems (empty = the goal is done)
    pages: dict = field(default_factory=dict)
    setup: object = None                # (scene) -> None, before the first message


class Person:
    """Answers the question it is asked, from the facts of the scenario. Deterministic: the same for both arms."""

    def __init__(self, facts: dict):
        self.facts, self.proposals = facts, 0

    def answer(self, bot_said: str) -> str:
        said = normalize(bot_said)
        f = self.facts
        if "esto entendi" in said or "la registro asi" in said or "confirm" in said or "te parece bien" in said or "registro esto" in said:
            seq = f.get("on_proposal", ["si"])
            reply = seq[min(self.proposals, len(seq) - 1)]
            self.proposals += 1
            return reply
        if "que quieres corregir" in said or "que dato" in said and "corregir" in said or "que cambio" in said:
            return f.get("fix", "el proveedor es Hotel Do")
        if "total" in said and "persona" in said:
            return f.get("price_basis", "Es el total")
        if "mismo viaje" in said or "otra opcion" in said or "viaje distinto" in said or "viaje aparte" in said:
            return f.get("same_trip", "Sí, mismo viaje")
        if "que dia" in said or "se hizo la cotizacion" in said or "fecha de la cotizacion" in said or "cuando se hizo" in said:
            return "hoy"
        if "proveedor" in said or "mayorista" in said:
            return f.get("supplier", "Hotel Do")
        if "comision" in said:
            return f.get("commission", "mi comisión es de 1,500 pesos")
        if "misma persona" in said:
            return "Sí, es la misma"
        if "perdida" in said and ("es esa" in said or "cotizacion" in said) and "?" in bot_said:   # «¿es la cotización perdida de X?»: the lost quote coming back (Adriana, 2026-11-01)
            return f.get("lost_quote", "Sí, es esa")
        if "cómo se llama".replace("ó", "o") in normalize("cómo se llama") and ("como se llama" in said or "nombre" in said or "pasajero" in said or "apellido" in said):
            return f.get("client", "Elia Duarte")
        if any(w in said for w in ("destino", "salida", "regreso", "fechas")):
            return f.get("data", "no tengo más datos, está en el enlace")
        return "continúa"


def operations_after(scene, baseline: int) -> list[tuple]:
    return scene.rows("SELECT o.id, o.type, o.status, c.name, o.destination, COALESCE(o.supplier_name, ''), o.quoted_price, o.alternative_of FROM operations o JOIN clients c ON c.id = o.client_id "
                      "WHERE o.tenant_id = %s AND o.id > " + str(baseline) + " ORDER BY o.id")


def open_drafts_left(scene) -> int:
    return scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s AND status = 'open'")[0][0]


def check_one_quote(client, destination, price, supplier=None, departure=None, returning=None, hotel=None):
    def check(scene, baseline):
        ops, problems_ = operations_after(scene, baseline), []
        extra = scene.rows("SELECT o.departure_date, o.return_date, COALESCE(o.hotel, '') FROM operations o WHERE o.tenant_id = %s AND o.id > " + str(baseline) + " ORDER BY o.id")
        if len(ops) != 1:
            return [f"expected exactly 1 operation, found {len(ops)}: {[(o[3], o[4], str(o[6])) for o in ops]}"]
        _, kind, status, name, dest, sup, quoted, _alt = ops[0]
        if normalize(name) != normalize(client):
            problems_.append(f"client {name!r}")
        if normalize(destination) not in normalize(dest):
            problems_.append(f"destination {dest!r}")
        if quoted is None or int(quoted) != price:
            problems_.append(f"price {quoted}")
        if supplier and normalize(sup).replace(" ", "") != normalize(supplier).replace(" ", ""):
            problems_.append(f"supplier {sup!r}")
        if extra and departure and str(extra[0][0]) != departure:
            problems_.append(f"departure {extra[0][0]}")
        if extra and returning and str(extra[0][1]) != returning:
            problems_.append(f"return {extra[0][1]}")
        if extra and hotel and normalize(hotel) not in normalize(extra[0][2]):
            problems_.append(f"hotel {extra[0][2]!r}")
        if open_drafts_left(scene):
            problems_.append(f"{open_drafts_left(scene)} draft(s) left open")
        return problems_
    return check


PAGE_1 = ("Cotización HotelDO PR0001. Pasajeros: 2 adultos. Destino: Puerto Escondido, Oaxaca. Hotel Aldea del Bazar, plan desayuno. Salida: 17 de diciembre de 2026. Regreso: 21 de diciembre de 2026. "
          "Habitación doble, 4 noches. Precio: $25,732 MXN. Impuestos incluidos.")
PAGE_2 = ("Cotización HotelDO PR0002. Pasajeros: 2 adultos. Destino: Puerto Escondido, Oaxaca. Hotel Rockaway, plan desayuno. Salida: 17 de diciembre de 2026. Regreso: 21 de diciembre de 2026. "
          "Habitación doble, 4 noches. Precio: $21,893 MXN. Impuestos incluidos.")
LINK_1, LINK_2 = "https://ag00098279-hoteldo.e-agencias.com/quotations/PR0001", "https://ag00098279-hoteldo.e-agencias.com/quotations/PR0002"


def setup_elia_quote(scene):
    """The first quote of the trip is already registered (the day's earlier work)."""
    from staff_bot_v2.tests.test_convert_quote import quote
    scene.first_quote = quote(scene.conn, scene.tenant, scene.person, "Elia Duarte", "Puerto Escondido", supplier_name="Hotel Do", price="25732")


def check_second_option(scene, baseline):
    ops = [o for o in operations_after(scene, baseline)]
    first = scene.first_quote
    found = scene.rows("SELECT o.id, c.name, o.quoted_price, o.alternative_of FROM operations o JOIN clients c ON c.id = o.client_id WHERE o.tenant_id = %s AND o.type = 'quote' AND o.id >= " + str(first) + " ORDER BY o.id")
    problems_ = []
    if len(found) != 2:
        return [f"expected the first quote and one new one, found {len(found)}"]
    new = found[1]
    if int(new[2]) != 21893:
        problems_.append(f"price {new[2]}")
    if new[3] != first:
        problems_.append(f"the new quote is not an option of the first one (alternative_of={new[3]})")
    if normalize(new[1]) != "elia duarte":
        problems_.append(f"client {new[1]!r}")
    if open_drafts_left(scene):
        problems_.append(f"{open_drafts_left(scene)} draft(s) left open")
    return problems_


SCENARIOS = [
    Scenario("elia_nombre_y_enlace", ["Quiero subir estas cotizaciones de Elia Duarte", LINK_1], {"client": "Elia Duarte", "price_basis": "Es el total", "supplier": "Hotel Do"},
             check_one_quote("Elia Duarte", "Puerto Escondido", 25732, "Hotel Do"), pages={LINK_1: PAGE_1}),
    Scenario("segunda_opcion_mismo_cliente", [f"Sube esta otra para el mismo cliente Elia Duarte\n{LINK_2}"], {"client": "Elia Duarte", "price_basis": "Es el total", "same_trip": "Sí, mismo viaje", "supplier": "Hotel Do"},
             check_second_option, pages={LINK_2: PAGE_2}, setup=setup_elia_quote),
    Scenario("corregir_con_comentario", ["Registra la cotización de Diego Vaca a Campeche, del 19 al 21 de octubre de 2026, 2 adultos, $14,759 en total, hotel Costa Azul"],
             {"supplier": "Hotel Do", "on_proposal": ["corregir", "sí"], "fix": "este es el de hotel do, son dos cotizaciones para el mismo cliente", "commission": "mi comisión es de 1,000 pesos"},
             check_one_quote("Diego Vaca", "Campeche", 14759, "Hotel Do")),
    Scenario("precio_escrito_propio", ["Cotización de Ana Pérez a Cancún del 3 al 8 de enero de 2027, 2 adultos, hotel Riu, proveedor Mayoreo Sol, $14,759"],
             {"price_basis": "son 29,518 en total para los dos", "commission": "mi comisión es de 900 pesos"}, check_one_quote("Ana Pérez", "Cancún", 29518, "Mayoreo Sol")),
    Scenario("control_todo_en_un_mensaje", ["Cotización de Luis Mendoza a Los Cabos del 5 al 9 de febrero de 2027, 2 adultos, hotel Marquis, proveedor Mayoreo Sol, precio total $32,000, hoy, mi comisión es de 2,000 pesos"],
             {}, check_one_quote("Luis Mendoza", "Los Cabos", 32000, "Mayoreo Sol")),
    # HOLD-OUT (written after the principle's wording was fixed; the person's own value differs from the page's)
    Scenario("holdout_fecha_escrita", [f"Elia Duarte, salen el 18 de diciembre de 2026 y regresan el 22, no como dice el enlace\n{LINK_1}"], {"price_basis": "Es el total", "supplier": "Hotel Do", "commission": "mi comisión es de 1,500 pesos"},
             check_one_quote("Elia Duarte", "Puerto Escondido", 25732, "Hotel Do", departure="2026-12-18", returning="2026-12-22"), pages={LINK_1: PAGE_1}),
    Scenario("holdout_hotel_escrito", [f"Cotización de Elia Duarte, el hotel es Marquis, no el del enlace\n{LINK_1}"], {"price_basis": "Es el total", "supplier": "Hotel Do", "commission": "mi comisión es de 1,500 pesos"},
             check_one_quote("Elia Duarte", "Puerto Escondido", 25732, "Hotel Do", hotel="Marquis"), pages={LINK_1: PAGE_1}),
    Scenario("holdout_total_escrito", [f"Para Elia Duarte\n{LINK_1}"], {"price_basis": "el total para los dos es 51,464", "supplier": "Hotel Do", "commission": "mi comisión es de 1,500 pesos"},
             check_one_quote("Elia Duarte", "Puerto Escondido", 51464, "Hotel Do"), pages={LINK_1: PAGE_1}),
    # HOLD-OUT 2 (written after the first run of the agent inside the graph, for the two prompt principles it showed it lacked: start a draft for something new; a short reply answers the question just asked)
    Scenario("holdout_nombre_primero", ["Voy a registrar una cotización para Rosa Lima", LINK_2], {"price_basis": "Es el total", "supplier": "Hotel Do", "commission": "mi comisión es de 1,500 pesos"},
             check_one_quote("Rosa Lima", "Puerto Escondido", 21893, "Hotel Do"), pages={LINK_2: PAGE_2}),
    Scenario("holdout_respuesta_corta", ["Cotización de Pablo Soto a Mazatlán, del 10 al 14 de marzo de 2027, 2 adultos, hotel Riu, $18,000 en total, hoy"], {"supplier": "Hotel Beds", "commission": "mi comisión es de 1,200 pesos"},
             check_one_quote("Pablo Soto", "Mazatlán", 18000, "Hotel Beds", hotel="Riu")),
]


# ---------------------------------------------------------------- running

def play(arm: str, scenario: Scenario, scene, meter, key, verbose: bool) -> tuple[str, list[str], list[tuple[str, str]]]:
    baseline = scene.rows("SELECT coalesce(max(id), 0) FROM operations WHERE tenant_id = %s")[0][0]
    if scenario.setup:
        scenario.setup(scene)
        baseline = scene.rows("SELECT coalesce(max(id), 0) FROM operations WHERE tenant_id = %s")[0][0]
    person, transcript = Person(scenario.facts), []
    world = AgentWorld(scene, scenario.pages) if arm == "agent" else None
    agent = Agent(key, meter, world) if arm == "agent" else None
    queue = list(scenario.opening)
    for turn in range(MAX_TURNS):
        message = queue.pop(0) if queue else person.answer(transcript[-1][1] if transcript and transcript[-1][0] == "bot" else "")
        transcript.append(("user", message))
        if arm == "agent":
            reply = agent.say(message + world.tap(message))
        else:
            sent = scene.say(message)
            reply = text_of(sent) or "(no reply)"
        transcript.append(("bot", reply))
        if operations_after(scene, baseline) and not queue and turn >= 1 and ("registr" in normalize(reply) or "folio" in normalize(reply) or "referencia" in normalize(reply)):
            if len(operations_after(scene, baseline)) >= (1 if scenario.setup is None else 1):
                break
    problems_ = scenario.check(scene, baseline)
    return ("ok" if not problems_ else "FAIL"), problems_, transcript


def main():
    load_dotenv(os.path.join(ROOT, ".env"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="agent", help="bot, agent or bot,agent")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--principle", action="store_true", help="add the principle «what the person says outranks what a page says» to the agent's prompt")
    ap.add_argument("--model", default=AGENT_MODEL, help="the agent's model (default Sonnet 5.5; the pilot of 2026-10-19 used it)")
    ap.add_argument("--only", help="scenario names containing this (comma separated)")
    ap.add_argument("--cap", type=float, default=0.20)
    ap.add_argument("--approved", type=float, default=None)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    globals()["AGENT_MODEL"] = args.model   # read by `Agent.say` at call time
    globals()["USE_PRINCIPLE"] = args.principle
    dsn, key = os.environ.get("STAFF_BOT_DEV_DATABASE_URL"), os.environ.get("ANTHROPIC_API_KEY")
    if not dsn or not key:
        sys.exit("needs STAFF_BOT_DEV_DATABASE_URL and ANTHROPIC_API_KEY")
    os.environ.setdefault(download_links.SECRET_ENV, "s" * 32)
    for flag in ("CLARIFY_REPLY", "REGISTER_AGENT", "CHANGE_AGENT", "DOCUMENTS_SAVE_AGENT", "QUOTE_ALTERNATIVES", "PESOS_ONLY"):   # the bot arm runs as production does (2026-10-19)
        os.environ[flag] = "1"
    conn = prepare_test_database(dsn)
    spend_guard.check(args.cap, args.approved, "agent_pilot")
    meter = {"spent": 0.0, "cap": args.cap, "calls": 0}
    atexit.register(lambda: spend_guard.record(meter["spent"]))
    todo = [s for s in SCENARIOS if not args.only or any(part in s.name for part in args.only.split(","))]
    arms = [a.strip() for a in args.arm.split(",")]
    results: dict = {}
    for arm in arms:
        for scenario in todo:
            verdicts = []
            for run in range(args.runs):
                with tempfile.TemporaryDirectory() as tmp:
                    scene = build(conn, tmp, meter, key)
                    original = links.read_link
                    links.read_link = lambda url, _p=scenario.pages: links.Page(links.host_of(url), _p[url]) if url in _p else original(url)
                    before = meter["spent"]
                    try:
                        verdict, problems_, transcript = play(arm, scenario, scene, meter, key, args.verbose)
                    except Exception as error:   # a crash is a finding
                        verdict, problems_, transcript = "CRASH", [f"{type(error).__name__}: {error}"], []
                    finally:
                        links.read_link = original
                verdicts.append(verdict)
                print(f"[{arm:5}] {scenario.name:32} run {run + 1}: {verdict:5} ${meter['spent'] - before:.3f} {'; '.join(problems_)}")
                if args.verbose or verdict != "ok":
                    for who, text in transcript:
                        print(f"      {who:4}: {text[:240].replace(chr(10), ' / ')}")
            results[(arm, scenario.name)] = verdicts
    print("\npass^k (all runs of a scenario must pass):")
    for arm in arms:
        passed = sum(all(v == "ok" for v in results[(arm, s.name)]) for s in todo)
        print(f"  {arm:6} {passed}/{len(todo)} scenarios; single runs ok: {sum(v == 'ok' for s in todo for v in results[(arm, s.name)])}/{len(todo) * args.runs}")
    print(f"spent ${meter['spent']:.3f} in {meter['calls']} calls")


if __name__ == "__main__":
    main()
