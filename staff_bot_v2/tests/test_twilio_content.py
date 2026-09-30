# -*- coding: utf-8 -*-
"""Real WhatsApp buttons (`twilio_content`, `outbound.TwilioSendProvider`). Pure: a fake Twilio client and a fake HTTP, no network. What the documentation says
(twilio.com/docs, 2026-09-30) is asserted here as the contract; what the live account does is checked once by hand (`create-content`, then a message)."""
import json

import pytest
from twilio.base.exceptions import TwilioRestException

from staff_bot_v2 import outbound, twilio_content
from staff_bot_v2.contracts import ButtonsMessage, ListMessage, ListRow, MessageButton, TextMessage

SID1, SID2, SID3 = ("HX" + c * 32 for c in "abc")
ALL = {"quick_reply_1": SID1, "quick_reply_2": SID2, "quick_reply_3": SID3}


# --- the templates ---

@pytest.mark.parametrize("n", [1, 2, 3])
def test_a_template_is_a_quick_reply_with_a_body_variable_and_a_title_and_an_id_variable_per_button(n):
    template = twilio_content.template_for(n)
    quick = template["types"]["twilio/quick-reply"]
    assert quick["body"] == "{{1}}" and template["language"] == "es" and template["friendly_name"] == f"voyage_buttons_{n}"
    assert quick["actions"] == [{"title": "{{%d}}" % (2 + 2 * i), "id": "{{%d}}" % (3 + 2 * i)} for i in range(n)]
    assert set(template["variables"]) == {str(i) for i in range(1, 2 + 2 * n)}  # a sample for every variable the body and the actions use


@pytest.mark.parametrize("n", [0, 4, 10])
def test_there_is_no_template_for_more_than_three_buttons_or_none(n):
    with pytest.raises(ValueError):
        twilio_content.template_for(n)


def test_the_variables_of_a_message_number_the_body_then_each_title_and_id():
    assert twilio_content.variables_for("¿La registro así?", [("Confirmar", "c:5:ok"), ("Corregir", "c:5:fix"), ("Descartar", "c:5:no")]) == {
        "1": "¿La registro así?", "2": "Confirmar", "3": "c:5:ok", "4": "Corregir", "5": "c:5:fix", "6": "Descartar", "7": "c:5:no"}


# --- the configuration ---

def test_the_sids_are_optional_and_a_malformed_value_is_refused_at_start():
    assert twilio_content.parse_sids(None) == {} and twilio_content.parse_sids("") == {} and twilio_content.parse_sids("  ") == {}
    assert twilio_content.parse_sids(json.dumps(ALL)) == ALL
    for bad in ("{not json", "[]", json.dumps({"quick_reply_4": SID1}), json.dumps({"quick_reply_1": "HXshort"}), json.dumps({"quick_reply_1": 5}),
                json.dumps({"list_4": SID1})):
        with pytest.raises(RuntimeError):
            twilio_content.parse_sids(bad)


def test_a_message_becomes_a_content_request_only_when_it_has_buttons_and_its_template():
    body = {"body": "¿La registro así?", "buttons": [{"id": "c:5:ok", "label": "Confirmar"}, {"id": "c:5:no", "label": "Descartar"}]}
    assert twilio_content.message_request("buttons", body, ALL) == (SID2, {"1": "¿La registro así?", "2": "Confirmar", "3": "c:5:ok", "4": "Descartar", "5": "c:5:no"})
    assert twilio_content.message_request("buttons", body, {"quick_reply_3": SID3}) is None   # no template for two buttons
    assert twilio_content.message_request("buttons", body, {}) is None
    assert twilio_content.message_request("list", body, ALL) is None and twilio_content.message_request("text", body, ALL) is None


# --- creating them (a fake HTTP) ---

class Response:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeHttp:
    def __init__(self, existing=(), pages=None, fail_on=None):
        self.posted, self.gets, self.existing, self.pages, self.fail_on = [], [], list(existing), pages, fail_on

    def get(self, url, auth, timeout):
        self.gets.append((url, auth))
        if self.pages:
            return Response(self.pages[len(self.gets) - 1])
        return Response({"contents": [{"friendly_name": n, "sid": s} for n, s in self.existing], "meta": {"next_page_url": None}})

    def post(self, url, json, auth, timeout):
        self.posted.append((url, json, auth))
        if self.fail_on == len(self.posted):
            return Response({}, 400)
        return Response({"sid": "HX" + str(len(self.posted)) * 32})


def test_creating_makes_the_three_templates_and_returns_the_value_of_the_variable():
    http = FakeHttp()
    sids = twilio_content.create_templates("AC1", "token", http)
    assert sids == {"quick_reply_1": "HX" + "1" * 32, "quick_reply_2": "HX" + "2" * 32, "quick_reply_3": "HX" + "3" * 32}
    assert [p[0] for p in http.posted] == [twilio_content.CONTENT_URL] * 3 and all(p[2] == ("AC1", "token") for p in http.posted)
    assert [p[1]["friendly_name"] for p in http.posted] == ["voyage_buttons_1", "voyage_buttons_2", "voyage_buttons_3"]
    assert twilio_content.parse_sids(json.dumps(sids)) == sids  # what it prints is something the worker accepts


def test_running_it_twice_reuses_the_templates_instead_of_making_copies():
    http = FakeHttp(existing=[("voyage_buttons_1", SID1), ("voyage_buttons_2", SID2), ("otra", "HX" + "9" * 32)])
    sids = twilio_content.create_templates("AC1", "token", http)
    assert sids["quick_reply_1"] == SID1 and sids["quick_reply_2"] == SID2 and sids["quick_reply_3"] == "HX" + "1" * 32
    assert len(http.posted) == 1 and http.posted[0][1]["friendly_name"] == "voyage_buttons_3"


def test_the_existing_templates_are_read_across_pages():
    pages = [{"contents": [{"friendly_name": "voyage_buttons_1", "sid": SID1}], "meta": {"next_page_url": "https://content.twilio.com/v1/Content?Page=1"}},
             {"contents": [{"friendly_name": "voyage_buttons_2", "sid": SID2}, {"friendly_name": "voyage_buttons_3", "sid": SID3}], "meta": {"next_page_url": None}}]
    http = FakeHttp(pages=pages)
    assert twilio_content.create_templates("AC1", "token", http) == ALL and http.posted == [] and len(http.gets) == 2


def test_a_refusal_by_twilio_stops_with_an_error_and_nothing_is_returned():
    with pytest.raises(RuntimeError):
        twilio_content.create_templates("AC1", "token", FakeHttp(fail_on=2))


# --- sending ---

class FakeClient:
    def __init__(self, errors=()):
        self.sent, self.errors = [], list(errors)
        self.messages = self

    def create(self, **kwargs):
        self.sent.append(kwargs)
        if self.errors:
            error = self.errors.pop(0)
            if error:
                raise error

        class Result:
            sid = f"SM{len(self.sent)}"
        return Result()


def provider(client, sids=ALL):
    return outbound.TwilioSendProvider("AC1", "token", "+14155238886", client=client, content_sids=sids)


def buttons(n=3, body="¿La registro así?"):
    labels = ["Confirmar", "Corregir", "Descartar"][:n]
    return ButtonsMessage(body=body, buttons=[MessageButton(id=f"c:5:{k}", label=l) for l, k in zip(labels, ("ok", "fix", "no"))])


def send(p, message):
    return p.send({"type": message.type, "destination": "5215500000000", "body": message.model_dump()})


def rejected(status=400, code=63016):
    return TwilioRestException(status, "https://api.twilio.com", msg="refused", code=code)


def test_a_buttons_message_goes_out_as_real_buttons_with_its_template_and_no_text_body():
    client = FakeClient()
    assert send(provider(client), buttons()) == "SM1"
    [call] = client.sent
    assert call["content_sid"] == SID3 and call["from_"] == "whatsapp:+14155238886" and call["to"] == "whatsapp:+5215500000000"
    assert "body" not in call  # the text lives in the template's variables
    assert json.loads(call["content_variables"]) == {"1": "¿La registro así?", "2": "Confirmar", "3": "c:5:ok", "4": "Corregir", "5": "c:5:fix", "6": "Descartar", "7": "c:5:no"}


@pytest.mark.parametrize("n, sid", [(1, SID1), (2, SID2), (3, SID3)])
def test_each_number_of_buttons_uses_its_own_template(n, sid):
    client = FakeClient()
    send(provider(client), buttons(n))
    assert client.sent[0]["content_sid"] == sid


def test_without_the_sids_the_message_goes_out_as_the_numbered_text_it_always_did():
    client = FakeClient()
    send(provider(client, sids={}), buttons())
    [call] = client.sent
    assert "content_sid" not in call and call["body"].endswith("Responde: 1) Confirmar  2) Corregir  3) Descartar")


def test_a_shape_without_a_template_falls_back_to_text():
    client = FakeClient()
    send(provider(client, sids={"quick_reply_3": SID3}), buttons(2))
    assert "content_sid" not in client.sent[0]
    assert client.sent[0]["body"].endswith("Responde: 1) Confirmar  2) Corregir")


def test_when_twilio_refuses_the_template_the_same_message_goes_out_as_text_and_nothing_is_lost():
    client = FakeClient(errors=[rejected(), None])
    assert send(provider(client), buttons()) == "SM2"
    assert len(client.sent) == 2 and "content_sid" in client.sent[0] and "content_sid" not in client.sent[1]
    assert client.sent[1]["body"].endswith("Responde: 1) Confirmar  2) Corregir  3) Descartar")


def test_a_failure_on_twilios_side_is_raised_so_the_outbox_retries_it_and_no_text_is_sent_meanwhile():
    client = FakeClient(errors=[rejected(status=503, code=20500)])
    with pytest.raises(TwilioRestException):
        send(provider(client), buttons())
    assert len(client.sent) == 1


def test_a_network_error_is_not_swallowed_either():
    client = FakeClient(errors=[ConnectionError("down")])
    with pytest.raises(ConnectionError):
        send(provider(client), buttons())


def test_text_attachments_and_lists_are_not_affected_by_the_templates():
    client = FakeClient()
    p = provider(client)
    send(p, TextMessage(body="Hola"))
    send(p, ListMessage(body="¿Cuál?", button="Ver opciones", rows=[ListRow(id=f"l:1:{i}", label=f"Opción {i}") for i in range(5)]))
    assert all("content_sid" not in call for call in client.sent)
    assert client.sent[0]["body"] == "Hola" and "Escribe el número o el nombre." in client.sent[1]["body"]


def test_a_long_title_and_a_long_id_fit_what_the_template_accepts():
    """Twilio: title 20, id 200. `MessageButton` already refuses more, so a message that exists can be sent as buttons."""
    with pytest.raises(ValueError):
        MessageButton(id="x" * 201, label="ok")
    with pytest.raises(ValueError):
        MessageButton(id="x", label="y" * 21)
    client = FakeClient()
    send(provider(client), ButtonsMessage(body="b" * 1024, buttons=[MessageButton(id="i" * 200, label="t" * 20)]))
    assert len(json.loads(client.sent[0]["content_variables"])["1"]) == 1024
