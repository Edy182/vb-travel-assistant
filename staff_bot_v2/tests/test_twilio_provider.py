# -*- coding: utf-8 -*-
"""Tests for `outbound.TwilioSendProvider` and `text_for_channel`, with a fake Twilio client that records what it was
asked to send. Pure: no network, no database."""
import pytest

from staff_bot_v2 import outbound
from staff_bot_v2.contracts import AttachmentMessage, ButtonsMessage, ListMessage, MessageButton, ListRow, TextMessage
from staff_bot_v2.nodes import ask_for_data as afd
from staff_bot_v2.nodes.ask_for_data import Option, QuestionKind


class FakeClient:
    def __init__(self):
        self.sent = []
        self.messages = self

    def create(self, **kwargs):
        self.sent.append(kwargs)

        class Result:
            sid = f"SM{len(self.sent)}"
        return Result()


def _provider():
    client = FakeClient()
    return outbound.TwilioSendProvider("AC1", "token", "+14155238886", client=client), client


def _send(provider, message):
    return provider.send({"type": message.type, "destination": "5215500000000", "body": message.model_dump()})


def test_a_contract_text_message_goes_out_with_its_text_not_empty():
    provider, client = _provider()
    _send(provider, TextMessage(body="Guardé el voucher."))
    assert client.sent == [{"body": "Guardé el voucher.", "from_": "whatsapp:+14155238886", "to": "whatsapp:+5215500000000"}]


def test_the_older_text_key_still_works():
    provider, client = _provider()
    provider.send({"type": "text", "destination": "+5215500000000", "body": {"text": "hi"}})
    assert client.sent[0]["body"] == "hi"


def test_an_attachment_goes_out_as_media_with_the_url():
    provider, client = _provider()
    _send(provider, AttachmentMessage(url="https://bot.example/d/abc", name="itinerario.pdf"))
    assert client.sent[0]["media_url"] == ["https://bot.example/d/abc"] and client.sent[0]["body"] == ""


def test_a_question_with_options_goes_out_as_text_the_person_can_answer_by_number():
    provider, client = _provider()
    options = [Option("101", "Marisol Ruiz", "Cancún"), Option("205", "Julián Rivas Carmona", "Japón")]
    [question] = afd.build_question(QuestionKind.WHICH_OPERATION, {"file_name": "a.pdf"}, options, question_id=7)
    _send(provider, question)
    text = client.sent[0]["body"]
    assert "1. Marisol Ruiz — Cancún" in text and "2. Julián Rivas Carmona — Japón" in text
    assert text.count("1. Marisol") == 1  # the body already numbered them: not numbered twice
    assert "media_url" not in client.sent[0]


def test_buttons_without_numbered_options_get_them_appended():
    text = outbound.text_for_channel("buttons", ButtonsMessage(body="¿Sigo con eso?", buttons=[
        MessageButton(id="q:1:go", label="Sí, sigue"), MessageButton(id="q:1:drop", label="Ya no")]).model_dump())
    assert text.endswith("Responde: 1) Sí, sigue  2) Ya no")


def test_a_list_goes_out_numbered_with_its_descriptions():
    rows = [ListRow(id=f"l:9:{i}", label=name, description=place) for i, (name, place) in
            enumerate([("Marisol Ruiz", "Cancún"), ("Julián Rivas", "Japón"), ("Fernando Zapata", "Punta Cana"),
                       ("Ana Duarte", "Oaxaca")])]
    text = outbound.text_for_channel("list", ListMessage(body="¿De cuál?", button="Ver opciones", rows=rows).model_dump())
    assert "3. Fernando Zapata — Punta Cana" in text and text.endswith("Escribe el número o el nombre.")


def test_a_template_the_worker_was_not_given_is_refused_not_sent_as_text():
    provider, client = _provider()
    with pytest.raises(RuntimeError, match="not in TWILIO_TEMPLATE_SIDS"):
        provider.send({"type": "template", "destination": "+5215500000000", "body": {}, "template": "recordatorio_v1", "variables": {}})
    assert client.sent == []                                                                  # nothing went out: not as a template and not as plain text


def test_a_non_interactive_message_is_not_a_channel_fallback_case():
    with pytest.raises(ValueError):
        outbound.text_for_channel("text", {"body": "x"})


def test_every_kind_of_send_asks_twilio_to_report_back_when_an_address_is_given():
    client = FakeClient()
    provider = outbound.TwilioSendProvider("AC1", "token", "+14155238886", client=client, template_sids={"recordatorio_v1": "HX" + "a" * 32}, status_callback="https://bot.example/webhook/whatsapp/status")
    provider.send({"type": "text", "destination": "+5215500000000", "body": {"text": "hola"}})
    provider.send({"type": "attachment", "destination": "+5215500000000", "body": {"url": "https://bot.example/d/abc"}})
    provider.send({"type": "buttons", "destination": "+5215500000000", "body": {"body": "¿Así?", "buttons": [{"id": "c:1:ok", "label": "Confirmar"}]}})
    provider.send({"type": "template", "destination": "+5215500000000", "template": "recordatorio_v1", "variables": {"1": "x"}, "body": {}})
    assert len(client.sent) == 4 and all(call["status_callback"] == "https://bot.example/webhook/whatsapp/status" for call in client.sent)


def test_without_an_address_nothing_is_added_to_the_send():
    provider, client = _provider()
    _send(provider, TextMessage(body="hola"))
    assert "status_callback" not in client.sent[0]


def test_a_text_longer_than_twilios_limit_goes_out_in_pieces_in_order_and_the_last_message_is_the_rows():
    provider, client = _provider()
    paragraphs = [f"Párrafo {i}: " + "texto " * 60 for i in range(9)]            # about 3,700 characters, in paragraphs
    sid = _send(provider, TextMessage(body="\n\n".join(paragraphs)))
    bodies = [call["body"] for call in client.sent]
    assert len(bodies) >= 3 and all(len(b) <= outbound.TWILIO_TEXT_CHARS for b in bodies)      # Twilio refuses more than 1,600 (error 21617)
    assert "\n\n".join(bodies) == "\n\n".join(paragraphs)                                     # nothing lost, cut only at paragraph breaks, same order
    assert sid == f"SM{len(bodies)}"                                                          # the status that matters is the last message's


def test_a_short_text_still_goes_out_as_one_message():
    provider, client = _provider()
    _send(provider, TextMessage(body="Hola"))
    assert [c["body"] for c in client.sent] == ["Hola"]


def test_wait_until_sent_polls_twilios_status_until_the_message_has_left_and_never_raises(monkeypatch):
    """Measured on 2026-10-31: Twilio hands a picture to WhatsApp 1 to 2 s after creating it; the next message waits for that (document 55)."""
    statuses = iter(["queued", "queued", "sending", "sent"])
    calls = []

    class Fetched:
        def __init__(self, status):
            self.status = status

    class Message:
        def fetch(self):
            calls.append(1)
            return Fetched(next(statuses))

    class Client:
        def messages(self, sid):
            assert sid == "MM1"
            return Message()

    monkeypatch.setattr(outbound.time, "sleep", lambda seconds: None)
    provider = outbound.TwilioSendProvider("AC1", "token", "+14155238886", client=Client())
    assert provider.wait_until_sent("MM1") is True and len(calls) == 4          # queued, queued, sending, then sent: it left

    class Broken:
        def messages(self, sid):
            raise RuntimeError("no status")
    assert outbound.TwilioSendProvider("AC1", "token", "+14155238886", client=Broken()).wait_until_sent("MM1") is False   # the answer goes on

