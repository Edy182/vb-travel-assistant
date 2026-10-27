# -*- coding: utf-8 -*-
"""`scripts/meta_crear_plantillas.py`: the 11 templates it creates in Meta match the table of `meta_whatsapp.TEMPLATES` and the texts `notify.py` already uses, follow the rules Meta applies to a body, and the script shows before it sends. No network: the HTTP
layer is a fake."""
import importlib.util
import json
import pathlib
import re

import pytest

from staff_bot_v2 import meta_whatsapp as meta
from staff_bot_v2 import notify

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "meta_crear_plantillas.py"
spec = importlib.util.spec_from_file_location("meta_crear_plantillas", SCRIPT)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def test_the_script_creates_exactly_the_templates_the_sender_knows():
    assert set(script.PLANTILLAS) == set(meta.TEMPLATES)


@pytest.mark.parametrize("name", sorted(script.PLANTILLAS))
def test_each_template_has_the_variables_the_buttons_and_the_shape_the_sender_sends(name):
    body, samples, buttons = script.PLANTILLAS[name]
    body_count, actions = meta.TEMPLATES[name]
    numbers = [int(n) for n in re.findall(r"\{\{(\d+)\}\}", body)]
    assert numbers == list(range(1, body_count + 1)), "numbered with no gaps, in order, and the notice id (only the buttons carry it) is not in the body"
    assert len(samples) == body_count and all(samples)
    assert len(buttons) == len(actions)
    assert all(len(title) <= 25 for title in buttons) and len(body) <= 1024   # Meta's limits for a template's quick-reply title and body
    assert not body.startswith("{{") and not body.rstrip().endswith("}}")   # a variable at the very start or the very end of the body is refused by Meta (text after it, even a closing quote and a full stop, is fine)
    assert not re.search(r"\}\}\s*\{\{", body)                                   # nor two side by side (document 29)
    assert re.fullmatch(r"[a-z0-9_]+", name)


def test_the_texts_and_the_button_titles_are_the_ones_notify_sends_as_a_normal_message_inside_the_window():
    for name, (text, buttons) in notify.FREE_TEXT_IN_WINDOW.items():
        assert script.PLANTILLAS[name][0] == text and script.PLANTILLAS[name][2] == [title for title, _ in buttons], name


def test_the_creation_json_has_the_fields_of_metas_documentation():
    created = script.cuerpo_de_creacion("pago_vencido_v1")
    assert created["name"] == "pago_vencido_v1" and created["language"] == "es_MX" and created["category"] == "UTILITY"
    assert [c["type"] for c in created["components"]] == ["BODY", "BUTTONS"]
    assert created["components"][0]["example"] == {"body_text": [["Julián Rivas", "Cancún", "2"]]}
    assert created["components"][1]["buttons"] == [{"type": "QUICK_REPLY", "text": t} for t in ("Apuntar abono", "Cancelar venta", "Entendido")]
    assert [c["type"] for c in script.cuerpo_de_creacion("aviso_equipo_v1")["components"]] == ["BODY"]   # no buttons: no BUTTONS component


class Reply:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body if body is not None else {}

    def json(self):
        return self._body


class FakeHttp:
    def __init__(self, existing=(), rejected=()):
        self.posts, self.gets, self._existing, self._rejected = [], [], list(existing), set(rejected)

    def get(self, url, params=None, headers=None, timeout=None):
        self.gets.append({"url": url, "params": params, "headers": headers})
        return Reply(200, {"data": [{"name": n, "status": s, "category": "UTILITY", "language": "es_MX"} for n, s in self._existing]})

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append({"url": url, "json": json, "headers": headers})
        if json["name"] in self._rejected:
            return Reply(400, {"error": {"code": 100, "error_user_msg": "el cuerpo no es válido"}})
        return Reply(200, {"id": "1", "status": "PENDING", "category": "UTILITY"})


@pytest.fixture()
def credentials(monkeypatch):
    monkeypatch.setenv("META_ACCESS_TOKEN", "EAAB-token-that-must-never-be-printed")
    monkeypatch.setenv("META_WABA_ID", "102290129340398")


def test_without_enviar_it_only_shows_and_needs_no_token(monkeypatch, capsys):
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    http = FakeHttp()
    assert script.principal([], http=http) == 0
    shown = capsys.readouterr().out
    assert "checkin_vuelo_v1" in shown and "no se mandó nada" in shown and http.posts == [] and http.gets == []


def test_enviar_creates_each_template_once_and_skips_the_ones_that_exist(credentials, capsys):
    http = FakeHttp(existing=[("checkin_vuelo_v1", "APPROVED")])
    assert script.principal(["--enviar"], http=http) == 0
    created = [post["json"]["name"] for post in http.posts]
    assert sorted(created) == sorted(set(script.PLANTILLAS) - {"checkin_vuelo_v1"}) and len(created) == len(set(created))
    assert http.posts[0]["url"] == f"{script.GRAPH}/102290129340398/message_templates" and http.posts[0]["headers"] == {"Authorization": "Bearer EAAB-token-that-must-never-be-printed"}
    assert "ya existe (APPROVED)" in capsys.readouterr().out


def test_a_template_meta_rejects_is_reported_with_its_reason_and_the_exit_code_says_so(credentials, capsys):
    http = FakeHttp(rejected={"viaje_proximo_v1"})
    assert script.principal(["--enviar", "--solo", "viaje_proximo_v1", "--solo", "checkin_vuelo_v1"], http=http) == 1
    out = capsys.readouterr().out
    assert "viaje_proximo_v1: Meta la RECHAZÓ (400): código 100: el cuerpo no es válido" in out and "checkin_vuelo_v1: creada, estado PENDING" in out
    assert "EAAB" not in out   # the token is never printed


def test_estado_lists_the_approved_ones_as_the_json_the_worker_needs(credentials, capsys):
    http = FakeHttp(existing=[("checkin_vuelo_v1", "APPROVED"), ("aviso_equipo_v1", "PENDING"), ("recordatorio_v1", "APPROVED")])
    assert script.principal(["--estado"], http=http) == 0
    out = capsys.readouterr().out
    assert 'META_APPROVED_TEMPLATES = ["checkin_vuelo_v1", "recordatorio_v1"]' in out and "no existe" in out
    assert http.posts == []
    assert meta.approved_templates(json.dumps(["checkin_vuelo_v1", "recordatorio_v1"])) == {"checkin_vuelo_v1", "recordatorio_v1"}   # the line is what the worker accepts


def test_without_the_credentials_or_with_a_bad_waba_id_it_refuses_before_any_call(monkeypatch, capsys):
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("META_WABA_ID", raising=False)
    http = FakeHttp()
    assert script.principal(["--enviar"], http=http) == 2
    monkeypatch.setenv("META_ACCESS_TOKEN", "t")
    monkeypatch.setenv("META_WABA_ID", "../me")
    assert script.principal(["--enviar"], http=http) == 2 and http.gets == [] and http.posts == []
