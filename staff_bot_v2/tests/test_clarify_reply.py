"""`CLARIFY_REPLY=1` (2026-10-16): the `unclear` and `out_of_scope` replies written for the message, with the fixed templates as the fallback for everything that can go wrong."""
import pytest

from staff_bot_v2 import spend
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes import compose_clarification as clarify
from staff_bot_v2.nodes.classify_request import ClassifyRequestOutput
from staff_bot_v2.tests.test_register_flow import conn  # noqa: F401
from staff_bot_v2.tests.test_turn import TWICE, link_secret, scene  # noqa: F401


def special(kind):
    return ClassifyRequestOutput(answers_pending=AP.NOT_APPLICABLE, requests=[], special=kind, operation_reference=None)


def text_of(sent):
    return " / ".join(body.get("body", "") for _, body in sent)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(clarify.ENV_FLAG, "1")


def test_off_by_default_the_fixed_template_is_sent_and_the_model_is_called_once(scene):
    scene.model.will(special("unclear"))
    assert "No estoy seguro de lo que necesitas" in text_of(scene.say("lo mismo de ayer")) and scene.model.calls == 1


def test_an_unclear_message_gets_a_question_written_for_it_and_not_the_menu(scene, on):
    scene.model.will(special("unclear"), clarify.ClarificationText(text="¿Quieres apuntar otro abono o poner un recordatorio?"))
    text = text_of(scene.say("lo mismo de ayer"))
    assert text == "¿Quieres apuntar otro abono o poner un recordatorio?" and "Registrar cotizaciones" not in text and scene.model.calls == 2
    assert '"lo mismo de ayer"' in scene.model.shown[1] and "<kind>unclear</kind>" in scene.model.shown[1]


def test_an_out_of_scope_message_gets_its_own_polite_reply(scene, on):
    scene.model.will(special("out_of_scope"), clarify.ClarificationText(text="Eso no lo manejo, pero te ayudo con cotizaciones, ventas, abonos y recordatorios."))
    assert "Eso no lo manejo" in text_of(scene.say("cuéntame un chiste"))


@pytest.mark.parametrize("bad", ["Hoy hay 30 grados en Cancún. ¿Algo más?", "Mira https://ejemplo.mx ¿sí?", "• Cotizar\n• Vender\n¿Cuál?", "Eso no lo manejo, pero dime qué necesitas de tus ventas (sin pregunta)"])
def test_a_text_that_does_not_pass_the_checks_is_replaced_by_the_fixed_template(scene, on, bad):
    scene.model.will(special("unclear"), clarify.ClarificationText(text=bad))
    assert "No estoy seguro de lo que necesitas" in text_of(scene.say("lo mismo de ayer"))


def test_a_model_that_cannot_fill_the_schema_leaves_the_fixed_template(scene, on):
    scene.model.will(special("out_of_scope"), *TWICE)
    assert "Con eso no te puedo ayudar" in text_of(scene.say("cuéntame un chiste"))


def test_a_spent_budget_leaves_the_fixed_template(scene, on):
    scene.model.will(special("unclear"), spend.BudgetExceeded("daily cap"))
    assert "No estoy seguro de lo que necesitas" in text_of(scene.say("lo mismo de ayer"))


def test_what_the_code_requires_of_the_text():
    assert clarify.acceptable("¿Es un abono o un recordatorio?", "unclear")
    assert not clarify.acceptable("Es un abono o un recordatorio.", "unclear")             # unclear takes a question
    assert clarify.acceptable("Eso no lo manejo; te ayudo con tus ventas.", "out_of_scope")
    assert not clarify.acceptable("Te cuesta $500, ¿va?", "unclear")                         # no figure of any kind
    assert not clarify.acceptable("x" * (clarify.MAX_CHARS + 1) + "?", "unclear")
    assert not clarify.acceptable("*Cotizar* o *vender*, ¿cuál?", "unclear")                 # no bold
    assert not clarify.acceptable("¿Quieres que marque como hecho el recordatorio?", "unclear")   # an offer of something the bot does not do
    assert clarify.acceptable("Reservar vuelos no es algo que haga, pero te ayudo con tus cotizaciones.", "out_of_scope")   # a refusal may NAME it


# --- the two switches TOGETHER, as production has them (2026-10-18, Adriana's chat) ---

@pytest.fixture
def register_agent_on(monkeypatch):
    monkeypatch.setenv("REGISTER_AGENT", "1")


def test_with_the_register_agent_on_a_thanks_still_gets_the_reply_written_for_it(scene, on, register_agent_on):
    """The real chat: «Gracias» and «Ayudame con una venta» got the fixed menu because, with `REGISTER_AGENT=1`, an `unclear` went to the assistant (nothing to do with no draft open) and from there straight to `respond`:
    the written reply was unreachable for `unclear`, and every test turned on one switch at a time."""
    scene.model.will(special("unclear"), clarify.ClarificationText(text="¿Hay algo más que necesites, como apuntar un abono o poner un recordatorio?"))
    text = text_of(scene.say("Gracias"))
    assert text == "¿Hay algo más que necesites, como apuntar un abono o poner un recordatorio?" and "No estoy seguro de lo que necesitas" not in text and scene.model.calls == 2


def test_with_the_register_agent_on_the_fixed_template_is_still_the_net(scene, on, register_agent_on):
    scene.model.will(special("unclear"), spend.BudgetExceeded("daily cap"))
    assert "No estoy seguro de lo que necesitas" in text_of(scene.say("Gracias"))
