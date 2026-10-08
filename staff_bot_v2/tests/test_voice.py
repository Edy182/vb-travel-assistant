# -*- coding: utf-8 -*-
"""Voice notes (document 41): the transcription before the graph, what is said back, and every failure with its own message. A fake transcriber and a fake provider: no real audio, no real model."""
import pytest

from staff_bot_v2 import alerts, llm, runner, spend, voice
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_runner import World, text_of, world  # noqa: F401
from staff_bot_v2.tests.test_turn import route  # noqa: F401

AUDIO = {"url": "https://api.twilio.com/m/voice", "mime": "audio/ogg", "name": "audio"}


class Voice:
    """A fake transcriber: says what it is told, counts what it was asked."""
    provider, model = "google", "gemini-2.5-flash"

    def __init__(self, *texts, cost=0.0009):
        self.texts, self.cost, self.calls = list(texts), cost, 0

    def transcribe(self, audio, mime, terms=None):
        self.calls += 1
        self.terms = terms
        item = self.texts.pop(0)
        if isinstance(item, Exception):
            raise item
        return voice.Heard(item, 700, 30, self.cost, 0.4)


def note(text="", **kw):
    return {"text": text, "source": "audio", "attachment": AUDIO, **kw}


def say(world, *messages, transcriber):
    world.files[AUDIO["url"]] = kw_bytes(messages)
    before = len(world.outbox())
    batch = world.burst(*messages)
    assert runner.run_turn(world.conn, world.graph, world.tenant, world.person, batch, fetch=world.fetch, staging_root=str(world.stage), transcriber=transcriber) == "ok"
    return world.outbox()[before:]


def kw_bytes(messages):
    return b"OggS" + b"x" * 2000


# ---- what a transcription is allowed to say ----

def test_a_transcription_goes_on_only_when_it_is_whole_and_the_rest_says_why():
    assert voice.classify("  Norma abonó quince mil  pesos ayer. ").text == "Norma abonó quince mil pesos ayer."
    assert voice.classify("[sin voz]").say == voice.NOT_HEARD and voice.classify("").say == voice.NOT_HEARD
    assert voice.classify("Norma abonó [inaudible] pesos").say.startswith("No alcancé a oír bien una parte") and "[inaudible]" in voice.classify("Norma abonó [inaudible] pesos").say


def test_the_models_audio_prices_are_the_ones_of_the_pricing_page():
    assert voice.AUDIO_PRICES["gemini-3.5-transcribe"] == (2.00, 12.00) and voice.AUDIO_PRICES["gemini-3.1-flash-lite"] == (0.50, 1.50)


# ---- the provider ----

class Answer:
    def __init__(self, status, payload=None):
        self.status_code, self._payload = status, payload or {}

    def json(self):
        return self._payload


def test_gemini_gets_the_audio_the_language_and_the_terms_with_the_key_in_a_header_and_returns_the_text_and_its_cost(monkeypatch):
    seen = {}
    reply = {"status": "completed", "steps": [{"type": "model_output", "content": [{"type": "text", "text": "Cuánto debe Norma."}]}],
             "usage": {"total_input_tokens": 304, "model_invocation_token_counts": [{"prompt_tokens_details": [{"modality": "text", "tokens": 411}, {"modality": "audio", "tokens": 300}],
                                                                                    "candidates_tokens_details": [{"modality": "text", "tokens": 6}]}]}}

    def post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, headers=headers, body=json)
        return Answer(200, reply)

    monkeypatch.setattr(voice.requests, "post", post)
    heard = voice.GeminiTranscriber("k-secret").transcribe(b"audio", "audio/ogg", ["Valerie Bala Duarte", "Mayoreo Sol"])
    assert heard.text == "Cuánto debe Norma." and heard.cost_usd == pytest.approx((300 * 2.00 + 6 * 12.00) / 1_000_000)        # the audio tokens, not the instruction's
    assert seen["url"].endswith("/v1beta/interactions") and "k-secret" not in seen["url"] and seen["headers"]["x-goog-api-key"] == "k-secret"          # a URL is logged, a header is not
    config = seen["body"]["generation_config"]["transcription_config"]
    assert seen["body"]["model"] == "gemini-3.5-transcribe" and config["language_codes"] == ["es-419"] and config["custom_vocabulary"] == ["Valerie Bala Duarte", "Mayoreo Sol"]
    assert seen["body"]["input"][0]["type"] == "audio" and seen["body"]["input"][0]["mime_type"] == "audio/ogg"


def test_no_terms_means_no_vocabulary_and_never_more_than_the_limit(monkeypatch):
    bodies = []
    monkeypatch.setattr(voice.requests, "post", lambda url, headers=None, json=None, timeout=None: bodies.append(json) or Answer(200, {"status": "completed", "steps": [{"type": "model_output", "content": [{"text": "hola"}]}]}))
    voice.GeminiTranscriber("k").transcribe(b"a", "audio/ogg")
    voice.GeminiTranscriber("k").transcribe(b"a", "audio/ogg", [f"Nombre {i}" for i in range(voice.MAX_TERMS + 50)])
    assert "custom_vocabulary" not in bodies[0]["generation_config"]["transcription_config"]
    assert len(bodies[1]["generation_config"]["transcription_config"]["custom_vocabulary"]) == voice.MAX_TERMS


def test_the_provider_is_asked_again_once_when_it_is_busy_and_a_second_failure_is_an_error(monkeypatch):
    monkeypatch.setattr(voice.time, "sleep", lambda _s: None)
    good = Answer(200, {"status": "completed", "steps": [{"type": "model_output", "content": [{"text": "ok"}]}]})
    answers = [Answer(429), good]
    monkeypatch.setattr(voice.requests, "post", lambda *a, **k: answers.pop(0))
    assert voice.GeminiTranscriber("k").transcribe(b"a", "audio/ogg").text == "ok"
    monkeypatch.setattr(voice.requests, "post", lambda *a, **k: Answer(500))
    with pytest.raises(voice.TranscriptionError):
        voice.GeminiTranscriber("k").transcribe(b"a", "audio/ogg")


def test_the_expected_terms_are_the_franchises_own_latest_clients_suppliers_and_destinations_without_repeats(world):
    from staff_bot_v2.tests._factories import make_operation, make_salesperson, make_tenant
    first = make_operation(world.conn, world.tenant, "Valerie Bala Duarte", "Cancún", salesperson_id=world.person)
    second = make_operation(world.conn, world.tenant, "Javier Zaragoza Burgos", "Punta Cana", salesperson_id=world.person)
    make_operation(world.conn, world.tenant, "Ana Duarte", "Cancún", salesperson_id=world.person)        # another client to the same destination: the destination once
    with world.conn.cursor() as cur:
        cur.execute("UPDATE operations SET updated_at = now() - interval '30 days' WHERE id = %s", (first,))
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol')", (world.tenant,))
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name, deleted_at) VALUES (%s, 'Proveedor Borrado', 'proveedor borrado', now())", (world.tenant,))
    world.conn.commit()
    other = make_tenant(world.conn)
    make_operation(world.conn, other, "Cliente Ajeno Ajeno", "Roma", salesperson_id=make_salesperson(world.conn, other))
    terms = voice.expected_terms(world.conn, world.tenant)
    assert terms.count("Valerie Bala Duarte") == 1 and terms.count("Cancún") == 1 and "Ana Duarte" in terms
    assert {"Javier Zaragoza Burgos", "Mayoreo Sol", "Punta Cana"} <= set(terms)
    assert "Cliente Ajeno Ajeno" not in terms and "Roma" not in terms and "Proveedor Borrado" not in terms          # nothing of another franchise, nothing deleted
    assert len(voice.expected_terms(world.conn, world.tenant, limit=2)) == 2
    assert second and terms.index("Javier Zaragoza Burgos") < terms.index("Valerie Bala Duarte")                      # the most recently touched client first


def test_the_terms_of_the_franchise_reach_the_provider_when_a_note_is_heard(world):
    from staff_bot_v2.tests._factories import make_operation
    make_operation(world.conn, world.tenant, "Valerie Bala Duarte", "Cancún", salesperson_id=world.person)
    asked = Voice("Hola")
    say(world, note(), transcriber=asked)
    assert "Valerie Bala Duarte" in asked.terms


def test_voice_is_on_only_when_the_key_is_there():
    assert voice.from_env({}) is None and voice.from_env({"GEMINI_API_KEY": " "}) is None
    assert voice.from_env({"GEMINI_API_KEY": "k"}).model == voice.GEMINI_MODEL


# ---- the turn ----

def test_a_voice_note_is_heard_said_back_and_attended_as_text_marked_audio(world):
    sent = say(world, note(), transcriber=Voice("Hola"))
    assert text_of(sent).startswith("Entendí: «Hola»") and "soy Voyage" in text_of(sent)              # what was understood first, then the answer of the graph
    assert world.rows("SELECT text FROM inbox WHERE tenant_id = %s ORDER BY id DESC LIMIT 1") == [("Hola",)]          # the transcript is the message's text; the audio is not kept
    assert world.rows("SELECT node, provider FROM llm_traces WHERE tenant_id = %s AND node = 'transcribe_audio'") == [("transcribe_audio", "google")]


def test_the_graph_receives_the_transcript_as_text_marked_audio(world):
    batch = world.burst(note())
    world.files[AUDIO["url"]] = kw_bytes(None)
    kept, said = voice.prepare(world.conn, runner.load_user(world.conn, world.tenant, world.person), batch, world.fetch, Voice("Cuánto debe Norma"))
    built = runner.build_input(kept, world.fetch, str(world.stage))
    assert (built["text"], built["channel_source"], "files" not in built) == ("Cuánto debe Norma", "audio", True) and said == ["Entendí: «Cuánto debe Norma»"]


def test_a_note_that_is_not_understood_says_why_and_never_reaches_the_graph(world):
    sent = say(world, note(), transcriber=Voice("[sin voz]"))
    assert text_of(sent) == voice.NOT_HEARD and world.model.calls == 0
    sent = say(world, note(), transcriber=Voice("Norma abonó [inaudible] pesos"))
    assert "No alcancé a oír bien" in text_of(sent) and world.model.calls == 0


def test_a_failed_provider_a_long_note_and_no_voice_each_have_their_own_message(world):
    assert text_of(say(world, note(), transcriber=Voice(voice.TranscriptionError("down")))) == voice.FAILED
    asked = Voice("no se usa")
    world.files[AUDIO["url"]] = b"x" * (voice.MAX_AUDIO_BYTES + 1)
    batch = world.burst(note())
    assert runner.run_turn(world.conn, world.graph, world.tenant, world.person, batch, fetch=world.fetch, staging_root=str(world.stage), transcriber=asked) == "ok"
    assert text_of(world.outbox()[-1:]) == voice.TOO_LONG and asked.calls == 0                       # too long: not even sent to the provider
    assert text_of(say(world, note(), transcriber=None)) == voice.AUDIO_NOT_UNDERSTOOD               # voice off: the old honest sentence


def test_failed_notes_alert_the_administrator_after_three_and_a_rejected_key_at_once(world):
    sent = []
    alerts.configure(alerts.Alerts(type("Sender", (), {"send": lambda self, text: sent.append(text)})()))
    try:
        for _ in range(2):
            say(world, note(), transcriber=Voice(voice.TranscriptionError("the provider did not answer: ReadTimeout")))
        assert sent == []                                                          # one or two are the network
        say(world, note(), transcriber=Voice(voice.TranscriptionError("the provider did not answer: ReadTimeout")))
        assert len(sent) == 1 and "3 notas de voz" in sent[0]
        say(world, note(), transcriber=Voice(voice.TranscriptionError("the provider answered HTTP 401")))
        assert len(sent) == 2 and "rechazó la llave" in sent[1]
    finally:
        alerts.configure(None)


def test_a_note_whose_download_fails_is_a_failed_note_not_a_failed_turn(world):
    batch = world.burst(note())
    sent_before = len(world.outbox())
    assert runner.run_turn(world.conn, world.graph, world.tenant, world.person, batch, fetch=lambda a: (_ for _ in ()).throw(OSError("gone")),
                           staging_root=str(world.stage), transcriber=Voice("no se usa")) == "ok"
    assert text_of(world.outbox()[sent_before:]) == voice.FAILED


def test_a_spent_budget_is_said_and_the_provider_is_not_called(world, monkeypatch):
    monkeypatch.setattr(spend, "check_budget", lambda conn, tenant: (_ for _ in ()).throw(spend.BudgetExceeded("daily cap")))
    asked = Voice("no se usa")
    assert text_of(say(world, note(), transcriber=asked)) == voice.UNAVAILABLE and asked.calls == 0


def test_a_burst_with_a_text_and_a_failed_note_goes_on_with_the_text(world):
    sent = say(world, "Hola", note(), transcriber=Voice("[sin voz]"))
    assert voice.NOT_HEARD in text_of(sent) and "soy Voyage" in text_of(sent)


def test_a_replayed_burst_says_the_same_things_once(world):
    batch = world.burst(note())
    world.files[AUDIO["url"]] = kw_bytes(None)
    run = lambda: runner.run_turn(world.conn, world.graph, world.tenant, world.person, batch, fetch=world.fetch, staging_root=str(world.stage), transcriber=Voice("[sin voz]"))
    run()
    first = len(world.outbox())
    run()
    assert len(world.outbox()) == first            # the outbox keys of the turn: nothing is sent twice


def test_the_service_reads_the_optional_key_from_the_whole_environment_not_from_the_required_ones(monkeypatch):
    """Found 2026-10-07 on the first real start: the worker passed `voice.from_env` the dictionary of the variables it REQUIRES, which never holds an optional key, so voice stayed off with the key set."""
    import inspect
    from staff_bot_v2 import service
    monkeypatch.setenv("GEMINI_API_KEY", "k-test")
    assert voice.from_env().model == voice.GEMINI_MODEL
    assert "voice.from_env()" in inspect.getsource(service) and "voice.from_env(env)" not in inspect.getsource(service)
