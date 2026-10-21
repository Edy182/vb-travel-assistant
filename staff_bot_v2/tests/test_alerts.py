# -*- coding: utf-8 -*-
"""Failure alerts to the administrator (staff_bot_v2/alerts.py, document 43): when they go out, when they do not, and what they never carry."""
import pytest

from staff_bot_v2 import alerts
from staff_bot_v2.alerts import Alerts, SlackWebhook, from_env, where


class Outbox:
    def __init__(self):
        self.texts = []

    def send(self, text):
        self.texts.append(text)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def after(self, seconds):
        self.now += seconds


@pytest.fixture()
def rig():
    outbox, clock = Outbox(), Clock()
    return Alerts(outbox, clock), outbox, clock


def failure(message="boom"):
    try:
        raise ValueError(message)
    except ValueError as error:
        return error


def test_an_unexpected_failure_says_the_franchise_the_class_and_the_place_and_nothing_else(rig):
    alert, outbox, _ = rig
    assert alert.notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=failure("Julián Rivas pagó 48,000 y su teléfono es 5512345678"))
    [text] = outbox.texts
    assert "Polaris" in text and "ValueError" in text and "test_alerts.py" in text
    for leaked in ("Julián", "48,000", "5512345678", "pagó"):
        assert leaked not in text                         # the exception's MESSAGE never leaves: it can carry a name, an amount or a SQL value


def test_the_same_failure_inside_its_quiet_period_is_one_alert_and_it_comes_back_after_it(rig):
    alert, outbox, clock = rig
    assert alert.notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=failure())
    clock.after(700)                                      # outside the 10-minute window of the burst, inside the 30 of the quiet period
    assert not alert.notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=failure())
    clock.after(1200)
    assert alert.notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=failure())
    assert len(outbox.texts) == 2


def test_a_different_class_of_failure_or_another_franchise_is_not_silenced_by_the_first(rig):
    alert, outbox, _ = rig
    alert.notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=failure())
    assert alert.notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=KeyError("x"))
    assert alert.notify("unexpected_failure", franchise="Otra", tenant_id=2, error=failure())
    assert len(outbox.texts) == 3


def test_three_failures_in_ten_minutes_become_the_alert_to_act_on(rig):
    alert, outbox, clock = rig
    for _ in range(3):
        alert.notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=failure())
        clock.after(60)
    assert "3 fallos" in outbox.texts[-1] and "Polaris" in outbox.texts[-1]
    sent = len(outbox.texts)
    alert.notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=failure())      # a fourth: still inside the quiet period of the burst alert
    assert len(outbox.texts) == sent


def test_failures_far_apart_never_make_a_burst(rig):
    alert, outbox, clock = rig
    for _ in range(4):
        alert.notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=failure())
        clock.after(2000)
    assert all("fallos del bot en" not in text for text in outbox.texts)


def test_provider_cap_is_one_alert_for_all_franchises_every_six_hours_and_a_budget_is_one_per_franchise(rig):
    alert, outbox, clock = rig
    assert alert.notify("provider_cap", franchise="Polaris", tenant_id=1)
    assert not alert.notify("provider_cap", franchise="Otra", tenant_id=2)             # it is Anthropic's cap, the same for everyone
    assert alert.notify("budget_exceeded", franchise="Polaris", tenant_id=1, scope="diario")
    assert alert.notify("budget_exceeded", franchise="Otra", tenant_id=2, scope="diario")
    assert not alert.notify("budget_exceeded", franchise="Polaris", tenant_id=1, scope="diario")
    clock.after(6 * 3600 + 1)
    assert alert.notify("provider_cap", franchise="Polaris", tenant_id=1)
    assert "TODAS las franquicias" in outbox.texts[0]


def test_a_dead_letter_alert_does_not_claim_the_message_was_lost(rig):
    alert, outbox, _ = rig
    alert.notify("dead_letter", franchise="Polaris", tenant_id=1)
    assert "No se perdió" in outbox.texts[0]


def test_a_sender_that_fails_never_raises_into_the_turn(rig):
    class Broken:
        def send(self, text):
            raise ConnectionError("Slack is down")
    assert Alerts(Broken()).notify("unexpected_failure", franchise="Polaris", tenant_id=1, error=failure()) is False


def test_the_module_level_call_is_a_no_op_while_the_alerts_are_off_and_never_raises():
    alerts.configure(None)
    alerts.notify("unexpected_failure", None, 1, error=failure())
    alerts.configure(Alerts(type("Broken", (), {"send": lambda self, text: 1 / 0})()))
    try:
        alerts.notify("unexpected_failure", object(), 1, error=failure())          # a connection that does not even work: still no exception
    finally:
        alerts.configure(None)


def test_from_env_is_off_without_the_variable_and_refuses_an_address_that_is_not_https():
    assert from_env({}) is None and from_env({"ALERT_WEBHOOK_URL": "  "}) is None
    assert from_env({"ALERT_WEBHOOK_URL": "http://hooks.slack.com/services/x"}) is None
    assert isinstance(from_env({"ALERT_WEBHOOK_URL": "https://hooks.slack.com/services/x"})._sender, SlackWebhook)


def test_the_slack_sender_posts_the_text_and_treats_anything_but_200_as_a_failure(monkeypatch):
    posted = {}

    class Response:
        status_code = 200

    def post(url, json, timeout):
        posted.update(url=url, json=json, timeout=timeout)
        return Response()

    monkeypatch.setattr(alerts.requests, "post", post)
    SlackWebhook("https://hooks.slack.com/services/x").send("hola")
    assert posted == {"url": "https://hooks.slack.com/services/x", "json": {"text": "hola"}, "timeout": 5.0}
    Response.status_code = 500
    with pytest.raises(RuntimeError):
        SlackWebhook("https://hooks.slack.com/services/x").send("hola")


def test_where_points_at_our_code_not_at_a_library():
    assert "test_alerts.py" in where(failure())


def test_three_failed_voice_notes_in_ten_minutes_alert_and_one_or_two_do_not(rig):
    alert, outbox, clock = rig
    for _ in range(2):
        assert not alert.notify("voice_failure", franchise="Polaris", tenant_id=1, error=failure(), scope="the provider did not answer: ReadTimeout")
        clock.after(30)
    assert alert.notify("voice_failure", franchise="Polaris", tenant_id=1, error=failure(), scope="the provider did not answer: ReadTimeout")
    assert "3 notas de voz" in outbox.texts[0] and "ReadTimeout" in outbox.texts[0] and "Polaris" in outbox.texts[0]


def test_a_rejected_voice_key_alerts_at_once_for_every_franchise_and_only_every_six_hours(rig):
    alert, outbox, clock = rig
    assert alert.notify("voice_failure", franchise="Polaris", tenant_id=1, error=failure(), scope="the provider answered HTTP 401", urgent=True)
    assert not alert.notify("voice_failure", franchise="Otra", tenant_id=2, error=failure(), scope="the provider answered HTTP 401", urgent=True)
    assert "NINGUNA franquicia" in outbox.texts[0]
    clock.after(6 * 3600 + 1)
    assert alert.notify("voice_failure", franchise="Polaris", tenant_id=1, error=failure(), scope="the provider answered HTTP 403", urgent=True)


def test_a_web_error_says_the_route_the_class_and_the_place_and_nothing_of_the_request(rig):
    alert, outbox, _ = rig
    assert alert.notify("web_error", franchise="Polaris", tenant_id=1, error=failure("Julián Rivas 5512345678"), scope="PATCH /api/crm/ventas/<int:operation_id>")
    [text] = outbox.texts
    assert "PATCH /api/crm/ventas/<int:operation_id>" in text and "ValueError" in text and "Julián" not in text and "5512345678" not in text


def test_an_outbound_failure_alert_says_the_person_got_no_message_and_where_it_waits(rig):
    alert, outbox, _ = rig
    assert alert.notify("outbound_failed", franchise="Polaris", tenant_id=1, scope="HTTP 503")
    assert "no salió" in outbox.texts[0] and "HTTP 503" in outbox.texts[0] and "outbox" in outbox.texts[0]
    assert alert.notify("outbound_failed", franchise="Polaris", tenant_id=1, scope="HTTP 503") is False   # one alert per half hour for the same reason
