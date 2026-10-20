# -*- coding: utf-8 -*-
"""The reminders subgraph, wired (document 11, request 10): set a reminder, list them, change, postpone and remove them, and the "Hecho" and "Posponer" buttons of a notice.

    START --> reminders : read (model) -> action?
        create  : what? -> when (the model's date and Duckling's, compared: REC-09) -> [choose / ask] -> proposal (ALWAYS confirmed: REC-01) -> save
        view    : the person's next reminders                                                                                              (REC-06)
        change / postpone / remove : which one? -> [when?] -> applied and reported, no confirmation (document 11, decision 6)
        buttons : Hecho -> done; Posponer -> one tap on three options

And the way back in: a reply to one of its questions (`answer`), the proposal's buttons (the parent graph's `proposal` node, with `reminder_executor` and `correct_proposal` here).

DECLARED DECISIONS (each reversible; reasons and practice in document 06, "Built: the reminders subgraph"):
- **A flow that continues fills slots, it does not read again** (CLAUDE.md, sheet 3 of document 20): every question carries the reading so far, the answer is read ALONE with the question it answers and
  merged over it, and the path (create, change...) is the question's, never the model's second reading.
- **The date is computed twice** (REC-09) with Duckling instead of `dateparser` (validated 2026-10-02: 29 of 30 expressions against 9 of 30); if Duckling is down the model's date stands and the
  confirmation (REC-01) is the check. The decision of what is the moment is `resolve_when`, in code.
- **A reminder is the person's own** (REC-05): everything is scoped by the person.
- **The sale a reminder is about** (REC-04): exactly one match is linked; SEVERAL are asked, with a "Ninguna venta" option, like everywhere else in the bot (the first version left them unlinked: a shortcut,
  caught by Edgar's own use); none leaves it unlinked and the summary says so.
- **Postponing is three taps** (an hour later, the next day at 9:00, three days later at 9:00): chosen by us, document 11 says only "one-tap options". They count from the reminder's own moment when it has
  not run yet and from now when it did (whichever is later), and each shows its exact moment: counted from now, "tomorrow at 9:00" on a reminder already set for tomorrow at 9:00 moved nothing.
  A typed duration ("pospónlo una hora") still counts from now and the result is reported, not confirmed (decision 6).
- **Not here:** the clock that sends them and the notices (request 14, slice 6 part B).

Uses `langgraph` (the graph) and our own adapter for the model (no LangChain).
"""
from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from staff_bot_v2 import permissions
from staff_bot_v2 import confirm, llm, notify, outbound, reminder_agent, spend, twilio_content, wording
from staff_bot_v2.contracts import ResultType, State, User
from staff_bot_v2.focus import conversation_of
from staff_bot_v2.nodes.common import Conversation
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import AnswerOutcome, Option, QuestionKind, normalize
from staff_bot_v2.nodes.duckling import parse_times
from staff_bot_v2.nodes.interpret_reminder import ReminderIntent, interpret_reminder, merge
from staff_bot_v2.nodes.find_operation import folio_in
from staff_bot_v2.nodes.payment_tools import find_operations
from staff_bot_v2.nodes.reminder_tools import ReminderConflict, ReminderRow, change_text, close_reminder, create_reminder, creator_of, get_reminder, list_assigned, list_reminders, reschedule, team_matches, team_member, team_members
from staff_bot_v2.nodes.resolve_when import DEFAULT_TIME, Outcome, parse_iso, resolve, settle
from staff_bot_v2.summaries import format_moment, reminder_summary

FLOW = "reminders"
REQUEST = 10
ACTION_CREATE = "create_reminder"
ACTIONS = (ACTION_CREATE,)
WHAT_I_DO = ("no entendí qué hacer con tus recordatorios. Puedo apuntar uno, mostrarte los que tienes, cambiarlos, posponerlos o quitarlos. Por ejemplo «recuérdame el viernes cobrarle a Javier».")
GONE = "ese recordatorio ya no existe."
NONE_PENDING = "no tienes recordatorios pendientes."
FIX_ASK = "¿Qué quieres corregir? Dime el dato correcto, por ejemplo: «el viernes a las 10» o «que sea sobre Javier»."
ORDINALS = {"primero": 1, "primer": 1, "segundo": 2, "tercero": 3, "tercer": 3, "cuarto": 4, "quinto": 5, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5}
WHEN_ASK = {"past": "Esa fecha u hora ya pasó. ¿Para cuándo lo quieres?", "vague": "¿A qué hora o qué día exactamente? Por ejemplo «el viernes a las 10».",
            "none": "¿Para cuándo lo quieres? Por ejemplo «el viernes a las 10» o «mañana»."}


def _result(result_type: ResultType, **data) -> dict:
    return {"type": result_type.value, "data": data}


def _say(result_type: ResultType, **data) -> dict:
    return {"result": _result(result_type, **data)}


def _not_done(reason: str) -> dict:
    return _say(ResultType.NOT_DONE, reason=reason)


def _ask(messages) -> dict:
    return {"output": [m.model_dump() if hasattr(m, "model_dump") else m for m in messages]}


def zone_of(user: User) -> str:
    name = user.get("timezone") or "America/Mexico_City"
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return "America/Mexico_City"
    return name


# ---- questions ----

def _ask_data(conn, user: User, path: str, text: str, intent: ReminderIntent, lead: str, ask: str, *, reminder_id: int | None = None) -> dict:
    """The question rides with the reading so far (`intent`): the answer is read alone and fills what is missing (`merge`)."""
    subject = {"flow": FLOW, "purpose": "data", "path": path, "text": text, "intent": intent.to_row(), "lead": lead, "ask": ask, "reminder_id": reminder_id}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.REMINDER_DATA, subject, [])
    return _ask(messages)


def _ask_which_when(conn, user: User, path: str, text: str, intent: ReminderIntent, options: tuple[datetime, ...], *, reminder_id: int | None = None) -> dict:
    """REC-09: the two readings disagree and both are ahead: the person picks (Duckling's first)."""
    choices = [Option(moment.isoformat(timespec="minutes"), format_moment(moment)[:24]) for moment in options]
    subject = {"flow": FLOW, "purpose": "when", "path": path, "text": text, "intent": intent.to_row(), "reminder_id": reminder_id,
               "ask": "Entendí dos fechas distintas para eso. ¿Cuál es?"}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_WHEN, subject, choices)
    return _ask(messages)


def _ask_which_reminder(conn, user: User, path: str, text: str, intent: ReminderIntent, rows: list[ReminderRow]) -> dict:
    choices = [Option(str(r.id), r.text[:24], format_moment(r.when)) for r in rows]
    subject = {"flow": FLOW, "purpose": "reminder", "path": path, "text": text, "intent": intent.to_row(), "ask": "¿De cuál recordatorio hablas?"}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_REMINDER, subject, choices)
    return _ask(messages)


def postpone_choices(now: datetime, scheduled: datetime | None = None) -> list[tuple[str, datetime]]:
    """The three taps of "Posponer" (our choice, document 11 says only "one-tap options"): an hour later, the next day at nine, three days later at nine. They count from the reminder's own moment
    when it has not run yet, and from now when it already did: from whichever is LATER (a reminder set for tomorrow at 9:00 is not postponed "an hour" from this minute: that would be earlier than
    it already is). None at night (REC-07)."""
    base = max(now, scheduled) if scheduled else now
    next_day = datetime.combine(base.date() + timedelta(days=1), DEFAULT_TIME)
    three_days = datetime.combine(base.date() + timedelta(days=3), DEFAULT_TIME)
    return [("1 hora después", settle(base + timedelta(hours=1), now).when), ("Al día siguiente", next_day), ("3 días después", three_days)]


def _ask_postpone(conn, user: User, reminder: ReminderRow, now: datetime) -> dict:
    choices = [Option(moment.isoformat(timespec="minutes"), label, format_moment(moment)) for label, moment in postpone_choices(now, reminder.when)]
    subject = {"flow": FLOW, "purpose": "postpone", "reminder_id": reminder.id,
               "ask": f"¿Hasta cuándo pospongo «{reminder.text}»? Está para el {format_moment(reminder.when)}."}   # the WHOLE text: it is at most `MAX_TEXT` (200) characters and a question has 1024; it used to be cut at 60, in the middle of a word («…cortesías pa»), found in Gisela's chat 2026-10-15
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.POSTPONE_WHEN, subject, choices)
    return _ask(messages)


# ---- reading ----

def reminder_step(conn, adapter: llm.ProviderAdapter, user: User, text: str, *, now: datetime, router_ref: str | None = None, prior: ReminderIntent | None = None, answer: str | None = None,
                  asked: str | None = None, reminder_id: int | None = None, conversation: Conversation | None = None, agent_adapter: llm.ProviderAdapter | None = None) -> dict:
    """From a message to: a proposal, a question, a change applied and reported, or the reason nothing was done. With a `prior` (the reading a question was opened with) the `answer` is read ALONE,
    shown the question (`asked`), and merged over it: the path stays the question's."""
    agent_read = None
    try:
        if reminder_agent.enabled():   # EXPERIMENT (REMINDER_AGENT, document 11): the agent reads, and may ask or reply in its own words
            agent_read = reminder_agent.agent_read(conn, user["tenant_id"], agent_adapter or adapter, message_text=text if answer is None else answer, now=now, tz_name=zone_of(user),
                                                   salesperson_id=user["salesperson_id"], asked=asked, action=prior.action if prior else None, current=prior.proposed if prior else None,
                                                   conversation=conversation if answer is None else None)
            if agent_read.intent is None and not agent_read.ask and not agent_read.say:
                return _say(ResultType.UNCLEAR)   # it read nothing and said nothing: never guess a reminder
            intent = agent_read.intent or ReminderIntent(prior.action if prior else "unclear")
        else:
            intent = interpret_reminder(conn, user["tenant_id"], adapter, message_text=text if answer is None else answer, now=now, tz_name=zone_of(user),
                                        salesperson_id=user["salesperson_id"], asked=asked, action=prior.action if prior else None, current=prior.proposed if prior else None,
                                        conversation=conversation if answer is None else None)   # the FIRST message is read with what was just said; an answer is read alone, next to its question
    except llm.InvalidOutputError:
        return _say(ResultType.UNCLEAR)   # never guess a reminder
    if agent_read is not None and agent_read.say:   # its own words: nothing is set; in the middle of a question the same question stays open after them
        if prior is None:
            return _say(ResultType.GENERAL_ANSWER, text=agent_read.say)
        return _ask_data(conn, user, prior.action, text, prior, "Para el recordatorio.", f"{agent_read.say} {asked}", reminder_id=reminder_id)
    if prior is not None:
        intent = merge(prior, intent)
    if agent_read is not None and agent_read.ask:   # its question, stored like every reminder question: the answer is read alone with it in front, over what was already read
        return _ask_data(conn, user, intent.action, text, intent, "Para el recordatorio.", agent_read.ask, reminder_id=reminder_id)
    elif intent.operation_ref is None and router_ref and intent.action == "create":
        intent = ReminderIntent(intent.action, intent.text, intent.literal_when, intent.proposed, router_ref, intent.which, intent.time_only)
    return route(conn, user, intent, text, now=now, reminder_id=reminder_id)


def route(conn, user: User, intent: ReminderIntent, text: str, *, now: datetime, reminder_id: int | None = None, chosen_when: datetime | None = None) -> dict:
    try:
        if intent.action == "create":
            return create_step(conn, user, intent, text, now=now, chosen_when=chosen_when)
        if intent.action == "view":
            return view_step(conn, user, scope=intent.scope)
        if intent.action in ("change", "postpone", "remove"):
            return manage_step(conn, user, intent, text, now=now, reminder_id=reminder_id, chosen_when=chosen_when)
    except ReminderConflict as error:
        return _not_done(f"{error}.")
    return _not_done(WHAT_I_DO)


# ---- the moment ----

def moment_of(conn, user: User, intent: ReminderIntent, now: datetime):
    """The `Resolution` of the intent's when: the model's date and Duckling's, compared (REC-09)."""
    readings = parse_times(intent.literal_when, now, zone_of(user)) if intent.literal_when else None
    return resolve(intent.proposed, readings, now, time_only=intent.time_only)


def _when_or_ask(conn, user: User, path: str, text: str, intent: ReminderIntent, now: datetime, *, reminder_id: int | None = None, chosen_when: datetime | None = None):
    """(the moment and what was moved from the night, None) or (None, what to say): a question when the date is not settled."""
    if chosen_when is not None:
        done = settle(chosen_when, now)
        return ((done.when, done.moved_from_night), None) if done.when else (None, _ask_data(conn, user, path, text, intent, "Para el recordatorio.", WHEN_ASK["past"], reminder_id=reminder_id))
    res = moment_of(conn, user, intent, now)
    if res.outcome == Outcome.OK:
        return (res.when, res.moved_from_night), None
    if res.outcome == Outcome.CHOOSE:
        return None, _ask_which_when(conn, user, path, text, intent, res.options, reminder_id=reminder_id)
    return None, _ask_data(conn, user, path, text, intent, "Para el recordatorio.", WHEN_ASK[res.why], reminder_id=reminder_id)


# ---- create ----

def _which_sale(conn, user: User, intent: ReminderIntent, text: str, when: datetime, moved_from: datetime | None, found) -> dict:
    """REC-04: the words fit several sales, so the person picks (or says none), as everywhere else in the bot. The moment already settled rides in the question: it is not worked out again."""
    choices = [Option(str(m.id), m.client[:24], f"{m.destination}{'' if m.type == 'sale' else ' · cotización'}{f' · {wording.status_word(m.status)}' if wording.status_word(m.status) else ''}") for m in found[:5]] + [Option("none", "Ninguna venta")]
    subject = {"flow": FLOW, "purpose": "sale", "path": "create", "text": text, "intent": intent.to_row(), "when": when.isoformat(timespec="minutes"),
               "moved_from": moved_from.isoformat(timespec="minutes") if moved_from else None, "ask": f"Hay varias ventas que se parecen a «{intent.operation_ref}». ¿De cuál es el recordatorio?"}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, choices)
    return _ask(messages)


def _proposal(conn, user: User, intent: ReminderIntent, text: str, when: datetime, moved_from: datetime | None, operation_id: int | None, label: str | None) -> dict:
    data = {"text": intent.text, "when": when.isoformat(timespec="minutes"), "operation_id": operation_id, "operation": label, "operation_ref": intent.operation_ref,
            "moved_from": moved_from.isoformat(timespec="minutes") if moved_from else None, "source_text": text[-500:], "for_person_id": intent.for_person_id, "for_person_name": intent.for_person_name}
    proposal = confirm.create_proposal(conn, user["tenant_id"], user["salesperson_id"], ACTION_CREATE, data)
    unlinked = intent.operation_ref if intent.operation_ref and operation_id is None else None
    return _ask(confirm.proposal_messages(proposal.id, reminder_summary(text=intent.text, when=when, operation=label, moved_from=moved_from, unlinked_ref=unlinked, for_name=intent.for_person_name)))


log = logging.getLogger(__name__)


CREATOR_TEMPLATE = "aviso_equipo_v1"   # «Aviso de Voyage: {{1}} hizo esto con un recordatorio tuyo: {{2}}. Recordatorio: «{{3}}».» (document 29): the owner is told OUTSIDE the 24-hour window


def _tell_the_creator(conn, user: User, reminder_id: int, did: str, text: str, when_text: str | None = None) -> None:
    """When the person a reminder was set FOR marks it done, moves it, changes it or removes it, the OWNER who set it is told (2026-10-12, Edgar: «debería avisarme»; and 2026-10-19: «necesito enterarme de todo lo que hizo»).
    `did` is the verb phrase («marcó como hecho», «pospuso», «cambió», «quitó») and `when_text` the new moment of a postponement or change. Inside the owner's 24-hour window (they wrote to the bot in the last 23 hours) it is a
    normal message; outside it WhatsApp refuses free text, so it goes as the approved template `aviso_equipo_v1`, but ONLY once the worker was given that template's sid (until then nothing is sent, as before). Best effort:
    it never makes the action itself fail."""
    try:
        found = creator_of(conn, user["tenant_id"], reminder_id)
        if found is None:
            return
        creator, number = found
        if not number:
            return
        who = (user.get("name") or "Tu equipo").split(" ")[0]
        moment = f" para el {when_text}" if when_text else ""
        now = datetime.now(timezone.utc)
        if notify.window_is_open(conn, user["tenant_id"], creator, now):
            outbound.enqueue_message(conn, user["tenant_id"], creator, number, "text", {"type": "text", "body": f"{who} {did} el recordatorio{moment}: {text}"[:1000]})
        elif twilio_content.template_configured(CREATOR_TEMPLATE):
            variables = {"1": who, "2": f"lo {did}{moment}", "3": text[:200]}
            outbound.enqueue_message(conn, user["tenant_id"], creator, number, "template", {"template": CREATOR_TEMPLATE}, template=CREATOR_TEMPLATE, variables=variables,
                                     idempotency_key=f"creator-notice:{reminder_id}:{did}:{when_text or ''}:{now:%Y%m%d%H%M}")
    except Exception:   # the owner not being told must not undo what the person did
        conn.rollback()
        log.warning("could not tell the creator of reminder %s", reminder_id, exc_info=True)


def _who_is_it_for(conn, user: User, intent: ReminderIntent, text: str) -> tuple[ReminderIntent, dict | None]:
    """An OWNER may set a reminder for someone of their team (2026-10-12, Edgar; REC-05 said «only for whoever asks for it»: declared departure). The code decides, no model: only an owner; the person is found in THIS franchise's
    active team by the words said; one match is taken, several are ASKED, none is said; someone with no WhatsApp number cannot be told; the owner's own name is just their own reminder. Returns (the intent with the person set, None)
    or (the intent, what to say)."""
    if user["role"] != "owner":
        return intent, _not_done("solo el dueño de la franquicia puede ponerle recordatorios a otra persona. Si lo quieres para ti, dime qué te recuerdo.")
    found = team_matches(conn, user["tenant_id"], intent.for_person or "")
    if not found:   # a name that fits nobody (a typo, a dictation: «Gisela Alba» for «Gisela Alva»): the team is OFFERED, never just refused; typing the name again also works (an agent reads it, see `answer`)
        return intent, _offer_team(conn, user, intent, text, f"No encontré a «{intent.for_person}» en tu equipo. ¿Para quién es el recordatorio? Toca un nombre o escríbelo.")
    if len(found) > 1:
        choices = [Option(str(m.id), m.name[:24]) for m in found]
        subject = {"flow": FLOW, "purpose": "person", "path": "create", "text": text, "intent": intent.to_row(), "ask": f"Hay varias personas que se parecen a «{intent.for_person}». ¿Para quién es el recordatorio?"}
        _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, choices)
        return intent, _ask(messages)
    member = found[0]
    if member.id == user["salesperson_id"]:
        return replace(intent, for_person=None), None   # it is the owner's own reminder
    if not member.whatsapp:
        return intent, _not_done(f"{member.name} no tiene número de WhatsApp registrado: no puedo avisarle.")
    return replace(intent, for_person_id=member.id, for_person_name=member.name), None


def _offer_team(conn, user: User, intent: ReminderIntent, text: str, ask: str) -> dict:
    """The people of the team as buttons, with typed words also accepted (`free_text_ok`). Without anyone to offer: the plain «no encontré»."""
    team = team_members(conn, user["tenant_id"], exclude=user["salesperson_id"])
    if not team:
        return _not_done(f"no encontré a «{intent.for_person}» en tu equipo.")
    subject = {"flow": FLOW, "purpose": "person", "path": "create", "text": text, "intent": intent.to_row(), "free_text_ok": True, "ask": ask}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.WHICH_OPERATION, subject, [Option(str(m.id), m.name[:24]) for m in team])
    return _ask(messages)


def _read_typed_person(conn, adapter: llm.ProviderAdapter, user: User, intent: ReminderIntent, subject: dict, words: str, *, now: datetime) -> dict:
    """The owner TYPED who it is for. Looked for again by spelling first (no model); when that finds nobody, an agent reads the words among the people of the team (the code lists them from the database, the model picks a
    position or none, the code checks it: the pattern of the client choice). Never guesses: «none» is said, a doubt is asked."""
    words = " ".join(words.split())[:60]
    if team_matches(conn, user["tenant_id"], words):
        return create_step(conn, user, replace(intent, for_person=words, for_person_id=None, for_person_name=None), subject["text"], now=now)
    team = team_members(conn, user["tenant_id"], exclude=user["salesperson_id"], limit=20)
    try:
        decision = reminder_agent.decide_person(conn, user["tenant_id"], adapter, words=words, team=team, question=subject.get("ask"), salesperson_id=user["salesperson_id"]) if team else None
    except llm.InvalidOutputError:
        decision = None
    if decision is not None and decision.kind == "me":
        return create_step(conn, user, replace(intent, for_person=None), subject["text"], now=now)
    if decision is not None and decision.kind == "use":
        member = next(m for m in team if m.id == decision.person_id)
        return create_step(conn, user, replace(intent, for_person=member.name, for_person_id=member.id, for_person_name=member.name), subject["text"], now=now)
    if decision is not None and decision.kind == "ask":
        return _offer_team(conn, user, replace(intent, for_person=words), subject["text"], decision.text)
    return _not_done(f"no encontré a «{words}» en tu equipo.")


def create_step(conn, user: User, intent: ReminderIntent, text: str, *, now: datetime, chosen_when: datetime | None = None) -> dict:
    if intent.for_person and intent.for_person_id is None:
        intent, said = _who_is_it_for(conn, user, intent, text)
        if said:
            return said
    if not intent.text:
        return _ask_data(conn, user, "create", text, intent, "Para un recordatorio.", "¿Qué quieres que le recuerde?" if intent.for_person_id else "¿Qué quieres que te recuerde?")
    got, said = _when_or_ask(conn, user, "create", text, intent, now, chosen_when=chosen_when)
    if said:
        return said
    when, moved_from = got
    found = find_operations(conn, user["tenant_id"], intent.operation_ref or "", text=text, only_person=permissions.only_person(user)) if (intent.operation_ref or folio_in(text)) and not intent.for_person_id else []   # a reminder for someone else is not linked to a sale: they might not be allowed to see it (document 44)
    if len(found) > 1:
        return _which_sale(conn, user, intent, text, when, moved_from, found)
    one = found[0] if found else None
    return _proposal(conn, user, intent, text, when, moved_from, one.id if one else None, wording.describe_operation(one.client, one.destination, one.status).strip() if one else None)


# ---- view, change, postpone, remove ----

def _assigned_items(conn, user: User) -> tuple[list[dict], int]:
    given, total = list_assigned(conn, user["tenant_id"])
    return [{"text": r.text, "when": r.when.isoformat(timespec="minutes"), "operation": None, "person": name, "by": by, "sent": r.status != "pending"} for r, name, by in given], total


def view_step(conn, user: User, *, scope: str = "all") -> dict:
    """The list asked for: the reading says WHICH (`scope`: mine, assigned, all); the code decides who may see the assigned ones. What was set for OTHERS is visible to the OWNERS of the franchise, from any owner
    (the owners coordinate the team together, Edgar 2026-10-13); the agenda each person keeps for themselves is not part of it. «all» for someone who is not an owner is just their own list, no refusal."""
    owner = user["role"] == "owner"
    if scope == "assigned":
        if not owner:
            return _not_done("solo el dueño de la franquicia le pone recordatorios a otras personas y los ve. Tus recordatorios te los muestro cuando quieras.")
        items, total = _assigned_items(conn, user)
        return _say(ResultType.REMINDERS_LISTED, assigned=True, total=total, items=items)
    rows, total = list_reminders(conn, user["tenant_id"], user["salesperson_id"], alive=True)   # not closed: one that already went out stays until the person marks it done, moves it or removes it (Edgar, 2026-10-13)
    items = [{"text": r.text, "when": r.when.isoformat(timespec="minutes"), "operation": f"{r.client} a {r.destination}" if r.client else None, "sent": r.status != "pending"} for r in rows]
    if scope == "all" and owner:
        others, others_total = _assigned_items(conn, user)
        if others:
            return _say(ResultType.REMINDERS_LISTED, items=items, total=total, others=others, others_total=others_total)
    return _say(ResultType.REMINDERS_LISTED, items=items, total=total)


def _by_words(rows: list[ReminderRow], which: str | None) -> list[ReminderRow] | None:
    """The reminders the words point to: an ordinal ("el primero", "el 2"), or words that are in the text or in the sale's client or destination. None when the words point to nothing in
    particular ("lo", "ese", "el recordatorio": the person means the one in mind), [] when they name something that matches no reminder."""
    if not which:
        return None
    plain = normalize(which)
    for word in plain.split():
        if word in ORDINALS and ORDINALS[word] <= len(rows):
            return [rows[ORDINALS[word] - 1]]
    if "ultimo" in plain.split() and rows:
        return [rows[-1]]
    words = [w for w in plain.split() if len(w) >= 3 and w not in ("del", "las", "los", "recordatorio", "recordatorios", "ese", "esa", "con", "para")]
    if not words:
        return None
    return [r for r in rows if all(w in normalize(f"{r.text} {r.client or ''} {r.destination or ''}") for w in words)]


def manage_step(conn, user: User, intent: ReminderIntent, text: str, *, now: datetime, reminder_id: int | None = None, chosen_when: datetime | None = None) -> dict:
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    if reminder_id is not None:
        reminder = get_reminder(conn, tenant_id, person, reminder_id)
        if reminder is None:
            return _not_done(GONE)
    else:
        rows, _ = list_reminders(conn, tenant_id, person, limit=10, alive=True)
        if not rows:
            return _not_done(NONE_PENDING)
        found = _by_words(rows, intent.which)
        if found is None:   # nothing in particular was said: the only reminder there is, or the person picks
            found = rows if len(rows) == 1 else []
        if len(found) != 1:
            return _ask_which_reminder(conn, user, intent.action, text, intent, (found or rows)[:5])
        reminder = found[0]
    if intent.action == "remove":
        close_reminder(conn, tenant_id, person, reminder.id, "dismissed")
        _tell_the_creator(conn, user, reminder.id, "quitó", reminder.text)
        return _say(ResultType.REMINDER_CHANGED, kind="removed", text=reminder.text)
    wants_when = intent.literal_when is not None or intent.proposed is not None or chosen_when is not None
    if intent.action == "postpone" and not wants_when:
        return _ask_postpone(conn, user, reminder, now)
    if intent.action == "change" and not wants_when and not intent.text:   # nothing to change was said: the person names the field (two taps), and then gives its value
        subject = {"flow": FLOW, "purpose": "field", "path": "change", "text": text, "intent": intent.to_row(), "reminder_id": reminder.id,
                   "ask": f"Cambio en «{reminder.text}». ¿Qué cambio?"}
        _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.REMINDER_FIELD, subject, [Option("text", "Lo que dice"), Option("when", "Cuándo")])
        return _ask(messages)
    if not wants_when:   # a change of the text only
        change_text(conn, tenant_id, person, reminder.id, intent.text)
        return _say(ResultType.REMINDER_CHANGED, kind="changed", text=intent.text, when=reminder.when.isoformat(timespec="minutes"))
    got, said = _when_or_ask(conn, user, intent.action, text, intent, now, reminder_id=reminder.id, chosen_when=chosen_when)
    if said:
        return said
    when, moved_from = got
    reschedule(conn, tenant_id, person, reminder.id, when, text=intent.text if intent.action == "change" else None)
    _tell_the_creator(conn, user, reminder.id, "pospuso" if intent.action == "postpone" else "cambió", intent.text or reminder.text, format_moment(when))
    return _say(ResultType.REMINDER_CHANGED, kind="postponed" if intent.action == "postpone" else "changed", text=intent.text or reminder.text, when=when.isoformat(timespec="minutes"),
                moved_from=moved_from.isoformat(timespec="minutes") if moved_from else None)


# ---- the buttons of a notice ----

def button_step(conn, user: User, notice_id: int, action: str, *, now: datetime) -> dict:
    """"Hecho" and "Posponer" on a notice (REC-08): no model."""
    tenant_id, person = user["tenant_id"], user["salesperson_id"]
    reminder = get_reminder(conn, tenant_id, person, notice_id)
    if reminder is None:
        return _not_done(GONE)
    if action == "done":
        close_reminder(conn, tenant_id, person, reminder.id, "done")
        _tell_the_creator(conn, user, reminder.id, "marcó como hecho", reminder.text)
        return _say(ResultType.REMINDER_CHANGED, kind="done", text=reminder.text)
    return _ask_postpone(conn, user, reminder, now)


# ---- the confirmation ----

def reminder_executor(tenant_id: int, salesperson_id: int, *, timezone_name: str, is_owner: bool = False):
    """The `execute` for `confirm.confirm`: writes WITHOUT committing (`confirm` commits together with marking the proposal executed). A reminder FOR someone else is re-checked here: only an owner, and the person must still be in
    the team (`create_reminder`)."""
    def execute(conn, proposal: confirm.Proposal) -> dict:
        data = proposal.data
        recipient = data.get("for_person_id")
        other = bool(recipient) and recipient != salesperson_id
        if other and not is_owner:
            raise confirm.ConflictError("only an owner sets a reminder for someone else", say="Solo el dueño de la franquicia puede ponerle recordatorios a otra persona.")
        try:
            row, already = create_reminder(conn, tenant_id, recipient if other else salesperson_id, data["text"], datetime.fromisoformat(data["when"]), timezone_name, operation_id=data.get("operation_id"),
                                           idempotency_key=f"proposal:{proposal.id}", proposal_id=proposal.id, commit=False, created_by=salesperson_id if other else None)
        except ReminderConflict as error:
            raise confirm.ConflictError(str(error), say=f"{error}. Dime otra vez el recordatorio.") from error
        return {"reminder": True, "text": row.text, "when": data["when"], "operation": data.get("operation"), "moved_from": data.get("moved_from"), "already": already, "for_person": data.get("for_person_name") if other else None}
    return execute


def done(result: dict, *, already: bool) -> dict:
    return _say(ResultType.REMINDER_CREATED, text=result["text"], when=result["when"], operation=result.get("operation"), moved_from=result.get("moved_from"), already=already or result.get("already", False),
                for_person=result.get("for_person"))


def correct_proposal(conn, user: User, proposal: confirm.Proposal) -> dict:
    """`Corregir`: the proposal is set aside (nothing is written) and the person is asked what is wrong; the question carries the proposal as the reading to correct, and the answer is read alone."""
    confirm.discard(conn, user["tenant_id"], user["salesperson_id"], proposal.id)
    data = proposal.data
    prior = ReminderIntent("create", data["text"], None, parse_iso(data["when"]), data.get("operation_ref"), None, False, None, data.get("for_person_name"), data.get("for_person_id"), data.get("for_person_name"))
    subject = {"flow": FLOW, "purpose": "fix", "path": "create", "text": data.get("source_text", ""), "intent": prior.to_row(), "note": "Va, la corrijo.", "ask": FIX_ASK, "reminder_id": None}
    _, messages = afd.open_question(conn, user["tenant_id"], user["salesperson_id"], QuestionKind.FIX_WHAT, subject, [])
    return _ask(messages)


# ---- the way back in: an answered question ----

def answer(conn, adapter: llm.ProviderAdapter, user: User, outcome: AnswerOutcome, *, now: datetime, agent_adapter: llm.ProviderAdapter | None = None) -> dict:
    """What an answered question leads to. A chosen id or moment comes from the options WE stored, never from the person's words; a typed answer is read ALONE, shown the question, and merged over
    the reading the question was opened with: the path is the question's."""
    subject, chosen = outcome.subject, outcome.answer
    purpose = subject.get("purpose")
    if purpose in ("data", "fix"):
        return reminder_step(conn, adapter, user, subject["text"], now=now, prior=ReminderIntent.from_row(subject["intent"]), answer=chosen["text"], asked=subject["ask"],
                             reminder_id=subject.get("reminder_id"), agent_adapter=agent_adapter)
    if purpose == "when":
        return route(conn, user, ReminderIntent.from_row(subject["intent"]), subject["text"], now=now, reminder_id=subject.get("reminder_id"), chosen_when=parse_iso(chosen["value"]))
    if purpose == "person":   # the owner chose who it is for (the id comes from the options WE stored) or typed the name again (it is looked for again: the same checks)
        intent = ReminderIntent.from_row(subject["intent"])
        if user["role"] != "owner":
            return _not_done("solo el dueño de la franquicia puede ponerle recordatorios a otra persona.")
        if "text" in chosen:
            return _read_typed_person(conn, adapter, user, intent, subject, chosen["text"], now=now)
        member = team_member(conn, user["tenant_id"], int(chosen["value"]))
        if member is not None and member.id == user["salesperson_id"]:
            return create_step(conn, user, replace(intent, for_person=None), subject["text"], now=now)
        if member is None or not member.whatsapp:
            return _not_done("esa persona ya no está en tu equipo, o no tiene WhatsApp. Dime otra vez el recordatorio.")
        return create_step(conn, user, replace(intent, for_person_id=member.id, for_person_name=member.name), subject["text"], now=now)
    if purpose == "sale":   # the person chose the sale (or none): the moment was settled before and is not worked out again
        intent = ReminderIntent.from_row(subject["intent"])
        when, moved = parse_iso(subject["when"]), parse_iso(subject.get("moved_from"))
        if chosen["value"] == "none":
            return _proposal(conn, user, intent, subject["text"], when, moved, None, None)
        picked = next((m for m in find_operations(conn, user["tenant_id"], intent.operation_ref or "", only_person=permissions.only_person(user)) if str(m.id) == chosen["value"]), None)
        if picked is None:
            return _not_done("esa venta ya no está. Dime otra vez el recordatorio.")
        return _proposal(conn, user, intent, subject["text"], when, moved, picked.id, wording.describe_operation(picked.client, picked.destination, picked.status).strip())
    if purpose == "field":   # the field is named: now its value is asked, and the answer to THAT is read alone
        lead = "Cambio en el recordatorio."
        ask = "¿Qué debe decir ahora?" if chosen["value"] == "text" else WHEN_ASK["none"]
        return _ask_data(conn, user, "change", subject["text"], ReminderIntent.from_row(subject["intent"]), lead, ask, reminder_id=subject["reminder_id"])
    if purpose == "reminder":
        return route(conn, user, ReminderIntent.from_row(subject["intent"]), subject["text"], now=now, reminder_id=int(chosen["value"]))
    if purpose == "postpone":
        reminder = get_reminder(conn, user["tenant_id"], user["salesperson_id"], int(subject["reminder_id"]))
        if reminder is None:
            return _not_done(GONE)
        intent = ReminderIntent("postpone", which=None)
        return route(conn, user, intent, "", now=now, reminder_id=reminder.id, chosen_when=parse_iso(chosen["value"]))
    raise ValueError(f"a {FLOW} question with no known purpose: {subject}")


# ---- the graph ----

def make_reminders(get_conn, adapter: llm.ProviderAdapter, agent_adapter: llm.ProviderAdapter | None = None):
    """The (uncompiled) `StateGraph` of the subgraph. The connection is never in the state."""
    from langgraph.graph import END, START, StateGraph

    def reminders(state: State) -> dict:
        from staff_bot_v2.register_flow import local_now
        user = state["user"]
        text = (state.get("context") or {}).get("queued_text") or state["input"].get("text", "")
        shortcut = (state.get("context") or {}).get("shortcut_data") or {}
        try:
            now = local_now(state)
            if shortcut.get("notice_id") and shortcut.get("action") in ("done", "postpone"):
                return button_step(get_conn(), user, int(shortcut["notice_id"]), shortcut["action"], now=now)
            return reminder_step(get_conn(), adapter, user, text, now=now, router_ref=state.get("operation_reference"), conversation=conversation_of(get_conn(), user, state), agent_adapter=agent_adapter)
        except (spend.BudgetExceeded, spend.ProviderCapError) as error:
            control = dict(state.get("control") or {})
            control["errors"] = [*control.get("errors", []), f"reminders: {type(error).__name__}"]
            return {**_say(ResultType.NOT_AVAILABLE), "control": control}

    graph = StateGraph(State)
    graph.add_node("reminders", reminders)
    graph.add_edge(START, "reminders")
    graph.add_edge("reminders", END)
    return graph


__all__ = ["ACTIONS", "FLOW", "answer", "correct_proposal", "done", "make_reminders", "reminder_executor"]
