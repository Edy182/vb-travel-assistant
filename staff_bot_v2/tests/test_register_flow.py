# -*- coding: utf-8 -*-
"""Whole conversations of REGISTERING a quote or a sale through the parent graph, with a real Postgres and a FAKE model that plays back
scripted answers (it counts its calls: that is how "this step needs no model" is proved). What the real model does is measured
separately (`evals/staff_v2`, `evals/staff_v2/conversations_real.py`).

Each `say(...)` is one turn: a message in, what landed in the outbox out."""
import os
from decimal import Decimal

import pytest

from staff_bot_v2 import register_flow, spend
from staff_bot_v2.contracts import AnswersPending as AP
from staff_bot_v2.nodes.read_material import MaterialOutput, Read
from staff_bot_v2.nodes.resolve_supplier import normalize_supplier_name
from staff_bot_v2.tests.test_turn import Scene, bodies, route

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
NONE = Read(value=None, quote=None, unsure=False)
MESSAGE = ("Cotización para Julián Rivas Carmona a Cancún, sale el 20 de diciembre de 2026 y regresa el 27 de diciembre de 2026. "
           "La cotización fue el 10 de septiembre de 2026. "   # REG-21: the day of the quote is asked when not said, so the standard message says it
           "Precio total $48,000 MXN. Mayorista: Mayoreo Sol. Mi comisión es de $3,000 MXN.")   # 2026-10-18: a quote needs its commission too


def got(value, quote=None, unsure=False):
    return Read(value=value, quote=quote if quote is not None else value, unsure=unsure)


def reading(**kw):
    base = {name: NONE for name in MaterialOutput.model_fields if name != "price_basis"}
    return MaterialOutput(**{**base, "price_basis": "unknown", **kw})


FULL = dict(client_name=got("Julián Rivas Carmona"), destination=got("Cancún"),
            departure_date=got("2026-12-20", "sale el 20 de diciembre de 2026"), return_date=got("2026-12-27", "regresa el 27 de diciembre de 2026"),
            price=got("48000", "$48,000 MXN"), price_basis="total", supplier=got("Mayoreo Sol"), commission=got("3000", "Mi comisión es de $3,000 MXN"), operation_date=got("2026-09-10", "La cotización fue el 10 de septiembre de 2026"))

WITHOUT_COMMISSION = {**FULL, "commission": NONE}   # for the tests in which the commission is the thing being asked for


@pytest.fixture(scope="module")
def conn():
    if not DSN:
        pytest.skip("STAFF_BOT_DEV_DATABASE_URL not configured")
    from staff_bot_v2.dev import prepare_test_database
    return prepare_test_database(DSN)


@pytest.fixture(autouse=True)
def link_secret(monkeypatch):
    from staff_bot_v2 import download_links
    monkeypatch.setenv(download_links.SECRET_ENV, "s" * 32)


@pytest.fixture()
def scene(conn, tmp_path):
    return Scene(conn, tmp_path)


def supplier(scene, name):
    with scene.conn.cursor() as cur:
        cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, %s, %s) RETURNING id",
                    (scene.tenant, name, normalize_supplier_name(name)))
        (supplier_id,) = cur.fetchone()
    scene.conn.commit()
    return supplier_id


def proposal_button(sent, decision):
    """The id of the proposal's button (`c:<id>:ok|fix|no`) in what was just sent."""
    for kind, body in sent:
        for button in body.get("buttons", []):
            if button["id"].endswith(f":{decision}") and button["id"].startswith("c:"):
                return button["id"]
    raise AssertionError(f"no {decision!r} button in {sent}")


def operations(scene):
    return scene.rows("SELECT type, status, destination, COALESCE(sale_price, quoted_price), currency, supplier_id, folio_number, client_id FROM operations WHERE tenant_id = %s ORDER BY id")


def draft_status(scene):
    return [row[0] for row in scene.rows("SELECT status FROM drafts WHERE tenant_id = %s ORDER BY id")]


def proposal_status(scene):
    return [row[0] for row in scene.rows("SELECT status FROM proposals WHERE tenant_id = %s ORDER BY id")]


# --- a complete message: propose, then confirm ---

def test_a_complete_quote_is_proposed_and_confirming_writes_it_once_and_closes_the_draft(scene):
    supplier_id = supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(MESSAGE)
    assert [kind for kind, _ in sent] == ["buttons"] and "Julián Rivas Carmona" in sent[0][1]["body"]
    assert "Mayoreo Sol" in sent[0][1]["body"] and "(con duda)" not in sent[0][1]["body"]
    assert operations(scene) == []  # nothing is written before the yes

    confirmed = scene.say(button=proposal_button(sent, "ok"))
    assert scene.model.calls == 2  # the router and the reading: the confirmation itself needs no model
    assert bodies(confirmed)[0].startswith("Listo, registré la cotización de Julián Rivas Carmona a Cancún (20 dic 2026 al 27 dic 2026).")
    [(kind, status, destination, price, currency, supplier_written, folio, client_id)] = operations(scene)
    assert (kind, status, destination, price, supplier_written) == ("quote", "active", "Cancún", Decimal("48000.00"), supplier_id)
    assert draft_status(scene) == ["confirmed"] and proposal_status(scene) == ["executed"]

    again = scene.say(button=proposal_button(sent, "ok"))  # the same button tapped again
    assert "Ya estaba registrada la cotización" in bodies(again)[0] and len(operations(scene)) == 1


def test_a_typed_yes_confirms_an_open_proposal_without_the_model(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say(MESSAGE)
    calls = scene.model.calls
    sent = scene.say("sí")
    assert scene.model.calls == calls and "Listo, registré la cotización" in bodies(sent)[0] and len(operations(scene)) == 1


def test_a_yes_with_no_open_proposal_is_not_a_confirmation(scene):
    scene.model.will(route(answers=AP.NOT_APPLICABLE))  # the router reads it: nothing to confirm
    scene.say("sí")
    assert operations(scene) == []


def test_discarding_writes_nothing_and_closes_the_draft(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(MESSAGE)
    discarded = scene.say(button=proposal_button(sent, "no"))
    assert "la descarté" in bodies(discarded)[0]
    assert operations(scene) == [] and draft_status(scene) == ["discarded"] and proposal_status(scene) == ["discarded"]
    late = scene.say(button=proposal_button(sent, "ok"))  # the old Confirmar button, tapped afterwards
    assert "ya no está vigente" in bodies(late)[0] and operations(scene) == []


# --- asking for what is missing ---

def test_a_missing_price_and_then_a_missing_supplier_are_asked_in_order_and_the_supplier_is_linked_to_its_entry(scene):
    first = supplier(scene, "Mayoreo Sol")
    partial = dict(FULL, price=NONE, price_basis="unknown", supplier=NONE)
    scene.model.will(route(1), reading(**partial))
    asked = scene.say(MESSAGE.replace("Precio total $48,000 MXN. Mayorista: Mayoreo Sol.", ""))
    assert "precio total" in bodies(asked)[0] and "Ya tengo la cotización de Julián Rivas Carmona a Cancún" in bodies(asked)[0]

    scene.model.will(route(answers=AP.YES), reading(price=got("48000", "48 mil en total"), price_basis="total"))
    asked = scene.say("48 mil en total")
    assert "¿Con qué proveedor es?" in bodies(asked)[0]

    calls = scene.model.calls
    scene.model.will(route(answers=AP.YES))
    proposed = scene.say("mayoreo sol")  # typed: checked by code against the directory, no reading model
    assert scene.model.calls == calls + 1 and "Proveedor: Mayoreo Sol" in proposed[0][1]["body"]
    registered = scene.say(button=proposal_button(proposed, "ok"))
    assert "Listo, registré" in bodies(registered)[0]
    assert operations(scene)[0][3] == Decimal("48000.00") and operations(scene)[0][5] == first


def test_a_percentage_is_not_taken_as_the_commission_amount(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**dict(WITHOUT_COMMISSION, currency=got("MXN", "$48,000 MXN"))))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta"))
    assert "comisión" in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading(commission=got("10", "10%")))
    again = scene.say("10%")
    assert "monto" in bodies(again)[0] and "no el porcentaje" in bodies(again)[0]
    assert operations(scene) == []


def test_a_whole_sale_is_completed_field_by_field_and_registered(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**WITHOUT_COMMISSION))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta"))
    assert "moneda" in bodies(asked)[0]
    calls = scene.model.calls
    asked = scene.say(button=asked[0][1]["buttons"][1]["id"])  # Dólares (USD): a tap
    assert scene.model.calls == calls and "comisión" in bodies(asked)[0]

    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3,000")))
    asked = scene.say("3,000")
    assert asked[0][0] == "buttons" and "moneda es tu comisión" in bodies(asked)[0]          # a sale in dollars: is the commission in dollars or in pesos?
    asked = scene.say(button=next(b["id"] for b in asked[0][1]["buttons"] if b["label"].startswith("Dólares")))
    assert "fecha límite de pago" in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading(payment_due_date=got("2026-11-30", "30 de noviembre")))
    proposed = scene.say("30 de noviembre")
    assert "Confirmar" in str(proposed[0][1]["buttons"]) and "USD" in proposed[0][1]["body"]

    scene.say(button=proposal_button(proposed, "ok"))
    [(kind, status, destination, price, currency, supplier_id, folio, client_id)] = operations(scene)
    assert (kind, currency) == ("sale", "USD") and price == Decimal("48000.00")


def _sale_in_dollars_with_a_commission_of(scene, amount):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**WITHOUT_COMMISSION))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta"))
    asked = scene.say(button=asked[0][1]["buttons"][1]["id"])          # Dólares (USD)
    scene.model.will(route(answers=AP.YES), reading(commission=got(amount, amount)))
    return scene.say(amount)


def test_a_commission_in_pesos_on_a_sale_in_dollars_is_asked_not_compared_and_is_written_with_its_own_currency(scene):
    """Real chat, 2026-10-04: a sale in USD and a commission of 20,500 pesos were taken as the same currency and refused («no puede ser igual o mayor que el precio»)."""
    asked = _sale_in_dollars_with_a_commission_of(scene, "60000")        # more than the price (48,000 USD) as a number: only a different currency makes it possible
    assert asked[0][0] == "buttons" and "moneda es tu comisión" in bodies(asked)[0]
    assert [b["label"] for b in asked[0][1]["buttons"]] == ["Pesos (MXN)", "Dólares (USD)"]
    asked = scene.say(button=asked[0][1]["buttons"][0]["id"])           # pesos
    assert "fecha límite de pago" in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading(payment_due_date=got("2026-11-30", "30 de noviembre")))
    proposed = scene.say("30 de noviembre")
    assert "Precio: $48,000 USD" in proposed[0][1]["body"] and "Comisión: $60,000 MXN" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    assert scene.rows("SELECT currency, commission, commission_currency FROM operations WHERE tenant_id = %s") == [("USD", Decimal("60000.00"), "MXN")]


def test_a_commission_in_the_same_currency_that_is_not_below_the_price_is_still_refused(scene):
    asked = _sale_in_dollars_with_a_commission_of(scene, "60000")
    asked = scene.say(button=asked[0][1]["buttons"][1]["id"])           # dollars: now both are USD and 60,000 is not below 48,000
    assert "La comisión no puede ser igual o mayor que el precio." in bodies(asked)[0] and operations(scene) == []


def test_a_sale_in_pesos_never_asks_the_currency_of_its_commission(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**WITHOUT_COMMISSION))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta"))
    asked = scene.say(button=asked[0][1]["buttons"][0]["id"])           # Pesos (MXN)
    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3000")))
    asked = scene.say("3000")
    assert "moneda es tu comisión" not in bodies(asked)[0] and "fecha límite de pago" in bodies(asked)[0]


def test_a_return_before_the_departure_is_emptied_and_asked_again_with_the_reason(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, return_date=got("2026-12-10", "regresa el 27 de diciembre de 2026"))))
    asked = scene.say(MESSAGE)
    assert "regreso quedó antes de la de salida" in bodies(asked)[0] and "¿Qué día regresan?" in bodies(asked)[0]
    assert "Quité ese dato" not in bodies(asked)[0]  # a required value is asked again, not silently dropped
    assert operations(scene) == []


def test_an_answer_that_cannot_be_read_asks_the_same_field_again_with_a_note(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, price=NONE, price_basis="unknown")))
    scene.say(MESSAGE)
    scene.model.will(route(answers=AP.YES), reading())  # nothing readable in "no sé"
    again = scene.say("no sé")
    assert "No pude leer ese dato" in bodies(again)[0] and "precio total" in bodies(again)[0]


def test_a_name_with_no_last_name_is_asked_again_and_needs_no_model(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, client_name=NONE)))
    scene.say(MESSAGE)
    scene.model.will(route(answers=AP.YES))
    calls = scene.model.calls
    again = scene.say("Julián")
    assert scene.model.calls == calls + 1  # only the router: the name is checked by code
    assert bodies(again)[0].startswith("Necesito nombre y apellido del pasajero principal.")  # the note, not just the base question
    scene.model.will(route(answers=AP.YES))
    proposed = scene.say("Julián Rivas")
    assert "Julián Rivas" in proposed[0][1]["body"]


# --- the supplier need not be in the directory (Edgar, 2026-09-29) ---

def suppliers(scene):
    return [row[0] for row in scene.rows("SELECT name FROM suppliers WHERE tenant_id = %s ORDER BY id")]


def test_a_quote_with_a_supplier_that_is_not_in_the_directory_keeps_its_name_and_adds_nothing(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, supplier=got("Mundo Maya"))))
    sent = scene.say(MESSAGE.replace("Mayoreo Sol", "Mundo Maya"))
    assert "Proveedor: Mundo Maya" in sent[0][1]["body"] and "nuevo" not in sent[0][1]["body"]
    scene.say(button=proposal_button(sent, "ok"))
    assert scene.rows("SELECT supplier_id, supplier_name FROM operations WHERE tenant_id = %s") == [(None, "Mundo Maya")]
    assert suppliers(scene) == ["Mayoreo Sol"]


def test_a_sale_with_a_new_supplier_says_it_will_be_added_and_adds_it_only_on_confirm(scene):
    scene.model.will(route(2), reading(**dict(FULL, currency=got("MXN", "$48,000 MXN"), supplier=got("Mundo Maya"),
                                              commission=got("3000", "comisión 3000"), payment_due_date=got("2026-11-30", "pagar antes del 30 de noviembre"))))
    sent = scene.say(MESSAGE.replace("Mayoreo Sol", "Mundo Maya").replace("Cotización", "Venta") + " Comisión 3000. Pagar antes del 30 de noviembre.")
    assert "Proveedor: Mundo Maya (nuevo: se agrega a tu directorio)" in sent[0][1]["body"]
    assert suppliers(scene) == []  # nothing before the yes
    scene.say(button=proposal_button(sent, "ok"))
    assert suppliers(scene) == ["Mundo Maya"]
    [(supplier_id,)] = scene.rows("SELECT supplier_id FROM operations WHERE tenant_id = %s")
    assert supplier_id is not None


def test_a_supplier_that_matches_several_entries_is_kept_as_typed_not_guessed(scene):
    supplier(scene, "Mayoreo Sol Norte")
    supplier(scene, "Mayoreo Sol Sur")
    scene.model.will(route(1), reading(**dict(FULL, supplier=got("Mayoreo Sol"))))
    sent = scene.say(MESSAGE)
    assert "Proveedor: Mayoreo Sol" in sent[0][1]["body"] and "Norte" not in sent[0][1]["body"] and "Sur" not in sent[0][1]["body"]
    scene.say(button=proposal_button(sent, "ok"))
    assert scene.rows("SELECT supplier_id, supplier_name FROM operations WHERE tenant_id = %s") == [(None, "Mayoreo Sol")]


def test_a_supplier_answer_that_is_not_a_name_is_asked_again(scene):
    scene.model.will(route(1), reading(**dict(FULL, supplier=NONE)))
    asked = scene.say(MESSAGE.replace(" Mayorista: Mayoreo Sol.", ""))
    assert "¿Con qué proveedor es?" in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES))
    again = scene.say("x" * 150)
    assert "No pude leer el proveedor" in bodies(again)[0] and operations(scene) == []


def test_a_similar_supplier_is_taken_but_marked_as_a_doubt(scene):
    supplier(scene, "Mayoreo Sol Vacaciones")
    scene.model.will(route(1), reading(**dict(FULL, supplier=got("Mayoreo Sol"))))
    sent = scene.say(MESSAGE)
    assert "Mayoreo Sol Vacaciones" in sent[0][1]["body"] and "(con duda)" in sent[0][1]["body"]


# --- Corregir ---

def test_correcting_sets_the_proposal_aside_takes_the_new_value_and_proposes_again(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(MESSAGE)
    asked = scene.say(button=proposal_button(sent, "fix"))
    assert "¿Qué quieres corregir?" in bodies(asked)[0] and proposal_status(scene) == ["discarded"]

    scene.model.will(route(answers=AP.YES), reading(price=got("52000", "52,000"), price_basis="total"))
    proposed = scene.say("el precio total es 52,000")
    assert "52,000" in proposed[0][1]["body"] and proposal_status(scene) == ["discarded", "pending"]
    scene.say(button=proposal_button(proposed, "ok"))
    assert operations(scene)[0][3] == Decimal("52000.00") and len(operations(scene)) == 1
    assert draft_status(scene) == ["confirmed"]  # one draft all along


def test_a_typed_fix_and_a_correction_that_says_nothing_readable(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    scene.say(MESSAGE)
    asked = scene.say("corregir")
    assert "¿Qué quieres corregir?" in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading())
    again = scene.say("no sé, algo está mal")
    assert "No pude entender qué cambiar" in bodies(again)[0] and operations(scene) == []


def test_a_correction_that_gives_a_price_without_saying_it_is_the_total_asks_for_the_total(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(MESSAGE)
    scene.say(button=proposal_button(sent, "fix"))
    scene.model.will(route(answers=AP.YES), reading(price=got("52000", "52,000"), price_basis="unknown"))
    asked = scene.say("52,000")
    assert "no me dice si es el total" in bodies(asked)[0] and operations(scene) == []


# --- what is not the message's text ---

def test_a_pdf_that_cannot_be_read_is_said_with_its_reason_and_an_exported_chat_is_read(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading())  # the words alone say nothing about a trip: the data was in the file
    said = scene.say("registra esta cotización", files=[("cotizacion.pdf", "application/pdf", b"%PDF-1.4\n%%EOF\n")])
    assert bodies(said)[0] == "No lo hice: no leí «cotizacion.pdf»: no pude abrirlo. Pásame el texto (puedes copiar y pegar los datos del viaje)." and draft_status(scene) == []

    scene.model.will(route(1), reading(**FULL))
    proposed = scene.say("registra esta cotización", files=[("chat.txt", "text/plain", MESSAGE.encode())])
    assert "Julián Rivas Carmona" in proposed[0][1]["body"]


def test_a_quote_in_a_pdf_with_text_is_read_from_its_text_and_proposed(scene):
    """The text of the PDF reaches the model as material (and is what `read_material` checks every value against); the person gets the usual summary."""
    import pathlib
    supplier(scene, "Mayoreo Sol")
    pdf = (pathlib.Path(__file__).resolve().parents[2] / "evals" / "crm" / "casos" / "cotizacion_megatravel.pdf").read_bytes()
    from_the_pdf = dict(client_name=got("Lorena Gutierrez Mena"), destination=got("Riviera Maya"), departure_date=got("2027-02-12", "12 de febrero de 2027"),
                        return_date=got("2027-02-18", "18 de febrero de 2027"), price=got("74350", "$ 74,350.00 MXN"), price_basis="total", supplier=got("Mayoreo Sol", "Mayoreo Sol"),
                        commission=got("3000", "mi comisión es de $3,000 MXN"), operation_date=got("2026-09-10", "la cotización fue el 10 de septiembre de 2026"))
    scene.model.will(route(1), reading(**from_the_pdf))
    sent = scene.say("registra esta cotización, la cotización fue el 10 de septiembre de 2026, y el mayorista es Mayoreo Sol, mi comisión es de $3,000 MXN", files=[("cotizacion.pdf", "application/pdf", pdf)])
    assert "Lorena Gutierrez Mena" in scene.model.shown[-1] and "Bahia Principe Grand Coba" in scene.model.shown[-1]
    assert any(body.get("buttons") for _, body in sent) and "Lorena Gutierrez Mena" in bodies(sent)[-1] and "74,350" in bodies(sent)[-1]


def seen(*texts, readable=True, sensitive=False):
    """What `transcribe_document` returns for a message's pictures, in order."""
    from staff_bot_v2.nodes.transcribe_document import FileTranscription, TranscriptionOutput
    return TranscriptionOutput(files=[FileTranscription(number=i, text=t, readable=readable, sensitive=sensitive) for i, t in enumerate(texts, start=1)])


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40


def test_a_screenshot_is_transcribed_first_and_then_read_like_any_text_with_the_check_note(scene):
    """The picture goes to `transcribe_document` ONCE (before the instruction, labelled), and what it returns is the material `read_material` checks every value against."""
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), seen(MESSAGE), reading(**FULL))
    sent = scene.say("registra esta cotización", files=[("captura.png", "image/png", PNG)])
    assert scene.model.calls == 3 and [len(a) for a in scene.model.attachments] == [0, 1, 0]
    shown = scene.model.attachments[1][0]
    assert (shown.kind, shown.media_type, shown.label, shown.data) == ("image", "image/png", "Archivo 1", PNG)
    assert "[Archivo: captura.png (leído de una imagen)]" in scene.model.shown[2] and "Julián Rivas Carmona" in scene.model.shown[2]
    assert bodies(sent)[0].startswith("Leí el archivo de una imagen: revisa las cifras contra el original.") and any(body.get("buttons") for _, body in sent)


def test_a_scanned_pdf_goes_to_the_model_as_a_document(scene):
    from staff_bot_v2.tests.test_prepare_material import blank_pdf
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), seen(MESSAGE), reading(**FULL))
    scene.say("registra esta cotización", files=[("escaneo.pdf", "application/pdf", blank_pdf(1))])
    assert scene.model.attachments[1][0].kind == "pdf" and scene.model.attachments[1][0].media_type == "application/pdf"


def test_a_picture_that_cannot_be_read_and_one_that_is_an_identity_document_are_said_and_nothing_is_guessed(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), seen("", readable=False), reading())   # the words alone say nothing about a trip
    said = scene.say("registra esta cotización", files=[("borrosa.png", "image/png", PNG)])
    assert bodies(said)[0] == "No lo hice: no leí «borrosa.png»: no se alcanza a leer; mándalo más claro o pásame el texto. Pásame el texto (puedes copiar y pegar los datos del viaje)." and draft_status(scene) == []
    scene.model.will(route(1), seen("Nombre: Julián Rivas Carmona, Pasaporte G12345678", sensitive=True), reading())
    said = scene.say("registra esta cotización", files=[("IMG_0042.png", "image/png", PNG)])             # nothing in its name gave it away: the model recognised it
    assert "no leí «IMG_0042.png»: parece una identificación" in bodies(said)[0] and "G12345678" not in bodies(said)[0] and draft_status(scene) == []
    assert all("G12345678" not in shown for shown in scene.model.shown[2:])                              # and its text never reached the extractor


def test_a_transcription_that_does_not_cover_the_files_reads_none_and_says_so(scene):
    """The model answered about the wrong files twice (the retry included): no text is attributed to any file, the person is told which ones were not read."""
    from staff_bot_v2 import llm
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), llm.InvalidOutputError("wrong files"), llm.InvalidOutputError("wrong files"), reading())
    said = scene.say("registra esta cotización", files=[("captura.png", "image/png", PNG)])
    assert bodies(said)[0] == "No lo hice: no leí «captura.png»: no pude leerlo. Pásame el texto (puedes copiar y pegar los datos del viaje)." and draft_status(scene) == []


def test_a_file_named_like_an_identity_document_is_not_even_sent_to_the_model(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading())
    said = scene.say("registra esta cotización", files=[("pasaporte_julian.png", "image/png", PNG)])
    assert scene.model.calls == 2 and "parece una identificación" in bodies(said)[0] and all(not a for a in scene.model.attachments)


def test_a_turn_that_ran_before_does_not_look_at_the_pictures_again(scene):
    """The idempotency check comes BEFORE the model call that costs: the same turn run twice (the process died and the message was handed back) pays for the pictures once."""
    from datetime import date
    from staff_bot_v2.operation_data import Kind
    supplier(scene, "Mayoreo Sol")
    scene.model.will(seen(MESSAGE), reading(**FULL))
    picture = scene._file("captura.png", "image/png", PNG)
    args = (scene.conn, scene.model, scene.person_state(), "registra esta cotización", [picture], Kind.QUOTE)
    register_flow.register_step(*args, today=date(2026, 9, 29), turn_key="turn-that-dies")
    assert scene.model.calls == 2
    register_flow.register_step(*args, today=date(2026, 9, 29), turn_key="turn-that-dies")
    assert scene.model.calls == 2 and scene.rows("SELECT count(*) FROM drafts WHERE tenant_id = %s AND source_turn = 'turn-that-dies'")[0][0] == 1


def test_a_message_with_no_trip_data_creates_no_draft(scene):
    scene.model.will(route(1), reading())
    said = scene.say("registra una cotización")
    assert "no vi datos de un viaje" in bodies(said)[0] and draft_status(scene) == []


# --- failures ---

def test_a_spend_limit_while_reading_the_first_message_is_said_and_nothing_is_created(scene):
    scene.model.will(route(1), spend.BudgetExceeded("daily cap"))
    said = scene.say(MESSAGE)
    assert "Algo falló de mi lado" in bodies(said)[0] and draft_status(scene) == []


def test_a_spend_limit_while_reading_an_answer_asks_the_same_question_again(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, price=NONE, price_basis="unknown")))
    scene.say(MESSAGE)
    scene.model.will(route(answers=AP.YES), spend.BudgetExceeded("daily cap"))
    again = scene.say("48 mil en total")
    assert "no pude leer tu respuesta" in bodies(again)[0] and "precio total" in bodies(again)[0]
    assert scene.question_id() is not None  # the question is open again: the person's answer is not lost silently


def test_a_reading_that_is_invalid_twice_asks_the_field_again(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, price=NONE, price_basis="unknown")))
    scene.say(MESSAGE)
    from staff_bot_v2.tests.test_turn import TWICE
    scene.model.will(route(answers=AP.YES), *TWICE)
    again = scene.say("48 mil en total")
    assert "No pude leer eso" in bodies(again)[0] and "precio total" in bodies(again)[0]


# --- the two people of one franchise, and two franchises ---

def test_someone_elses_proposal_cannot_be_confirmed(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(MESSAGE)
    from staff_bot_v2.tests._factories import make_salesperson
    intruder = make_salesperson(scene.conn, scene.tenant)
    tapped = scene.say(button=proposal_button(sent, "ok"), person=intruder)
    assert "ya no está vigente" in bodies(tapped)[0] and operations(scene) == []


def test_the_folio_counts_up_per_franchise_and_a_repeat_is_said_once_but_still_confirmable(scene):
    supplier(scene, "Mayoreo Sol")
    summaries = []
    for _ in range(2):
        scene.model.will(route(1), reading(**FULL))
        sent = scene.say(MESSAGE)
        summaries.append(sent[0][1]["body"])
        scene.say(button=proposal_button(sent, "ok"))
    folios = [row[6] for row in operations(scene)]
    assert folios == [folios[0], folios[0] + 1]
    assert "Ojo: ya hay" not in summaries[0] and "Ojo: ya hay una cotización de Julián Rivas Carmona a Cancún" in summaries[1]


# --- pieces of the flow that a conversation cannot reach one by one ---

def test_the_local_day_is_the_franchises_not_the_servers():
    from datetime import date
    from staff_bot_v2 import register_flow
    at_night = {"user": {"timezone": "America/Mexico_City"}, "input": {"received_at": "2026-09-30T03:00:00Z"}}
    assert register_flow.local_today(at_night) == date(2026, 9, 29)  # 21:00 on the 29th there, already the 30th in UTC
    unknown_zone = {"user": {"timezone": "Nowhere/Land"}, "input": {"received_at": "2026-09-30T03:00:00Z"}}
    assert register_flow.local_today(unknown_zone) == date(2026, 9, 29)  # falls back to Mexico City's offset


def test_every_problem_the_rules_can_report_has_a_way_to_be_settled():
    """`_settle_problems` looks each problem's field up in `CLEARED_BY`: a code with no entry would crash a turn (or loop asking)."""
    from datetime import date
    from staff_bot_v2 import register_flow
    from staff_bot_v2.operation_data import Kind, OperationData, problems
    day = date(2026, 12, 20)
    bad = [dict(departure_date=day, return_date=date(2026, 12, 1)), dict(price=Decimal("0")), dict(commission=Decimal("-1")),
           dict(price=Decimal("10"), commission=Decimal("10")), dict(currency="XXX"), dict(departure_date=day, payment_due_date=date(2027, 1, 1)),
           dict(adults=-1), dict(children=-1), dict(children=2, children_ages=(1,)), dict(children=1, children_ages=(30,))]
    codes = set()
    for fields in bad:
        found = problems(OperationData(kind=Kind.SALE, **fields))
        assert found, fields
        for problem in found:
            codes.add(problem.code)
            assert problem.field in register_flow.CLEARED_BY, problem
            assert problem.code in register_flow.PROBLEM_NOTE, problem
    today = date(2026, 9, 29)   # the two rules about dates (2026-10-22): one needs today, the other needs a QUOTE
    for kind, fields in ((Kind.SALE, dict(operation_date=date(2030, 1, 1))), (Kind.QUOTE, dict(operation_date=today, departure_date=date(2026, 2, 5)))):
        found = problems(OperationData(kind=kind, **fields), today)
        assert found, fields
        for problem in found:
            codes.add(problem.code)
            assert problem.field in register_flow.CLEARED_BY, problem
            assert problem.code in register_flow.PROBLEM_NOTE, problem
    assert codes == set(register_flow.PROBLEM_NOTE)  # and no note is left over for a code that no longer exists


def test_a_wrong_value_the_operation_does_not_require_is_removed_and_said_not_asked(scene):
    supplier(scene, "Mayoreo Sol")
    late = dict(FULL, payment_due_date=got("2027-01-05", "pagar antes del 5 de enero de 2027"))
    scene.model.will(route(1), reading(**late))
    sent = scene.say(MESSAGE + " Pagar antes del 5 de enero de 2027.")
    assert [kind for kind, _ in sent] == ["text", "buttons"]
    assert "quedó después de la salida. Quité ese dato." in sent[0][1]["body"]
    scene.say(button=proposal_button(sent, "ok"))
    assert scene.rows("SELECT payment_due_date FROM operations WHERE tenant_id = %s") == [(None,)]


def test_a_supplier_removed_between_the_summary_and_the_tap_is_a_conflict_nothing_is_written(scene):
    supplier_id = supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(MESSAGE)
    with scene.conn.cursor() as cur:
        cur.execute("UPDATE suppliers SET deleted_at = now() WHERE id = %s", (supplier_id,))
    scene.conn.commit()
    tapped = scene.say(button=proposal_button(sent, "ok"))
    assert "algo cambió mientras confirmabas" in bodies(tapped)[0]
    assert operations(scene) == [] and proposal_status(scene) == ["discarded"]


def test_the_worst_case_of_notices_and_a_waiting_request_still_fits_the_three_messages_of_a_turn(scene):
    """An unread attachment, a removed optional value, the question/summary AND the queued second request: four things to say. The texts
    must merge (respond.apply_limits refuses more than 3 messages instead of dropping any)."""
    supplier(scene, "Mayoreo Sol")
    late = dict(FULL, payment_due_date=got("2027-01-05", "pagar antes del 5 de enero de 2027"))
    scene.model.will(route(1, 8), reading(**late))
    sent = scene.say(MESSAGE + " Pagar antes del 5 de enero de 2027. Y mándame el itinerario de Julián.",
                     files=[("chat.zip", "application/zip", b"PK\x03\x04")])
    assert [kind for kind, _ in sent] == ["text", "buttons", "buttons"]  # notices merged, the summary, the queue's "¿Sigo con eso?"
    assert "No leí «chat.zip»" in sent[0][1]["body"] and "Quité ese dato" in sent[0][1]["body"]


def test_correcting_the_supplier_relinks_it_to_the_new_entry_and_never_keeps_the_old_id(scene):
    first, second = supplier(scene, "Mayoreo Sol"), supplier(scene, "Turismo Azteca")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(MESSAGE)
    scene.say(button=proposal_button(sent, "fix"))
    scene.model.will(route(answers=AP.YES), reading(supplier=got("Turismo Azteca", "Turismo Azteca")))
    proposed = scene.say("el proveedor es Turismo Azteca")
    assert "Proveedor: Turismo Azteca" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    assert scene.rows("SELECT supplier_id, supplier_name FROM operations WHERE tenant_id = %s") == [(second, "Turismo Azteca")] and first != second


# --- PED-04 (document 15, decision 1): one question that combines what is missing, up to three pieces of data ---

def test_what_is_missing_is_asked_in_one_question_and_one_reply_completes_it(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, return_date=NONE, price=NONE, price_basis="unknown", supplier=NONE)))
    asked = scene.say("Cotización para Julián Rivas Carmona a Cancún, sale el 20 de diciembre de 2026, la cotización fue el 10 de septiembre de 2026, mi comisión es de $3,000 MXN")
    assert len(asked) == 1 and "Me falta la fecha de regreso, el precio total del viaje, para todos y el proveedor." in bodies(asked)[0]

    scene.model.will(route(answers=AP.YES), reading(return_date=got("2026-12-27", "regresan el 27 de diciembre"), price=got("48000", "48 mil en total"),
                                                    price_basis="total", supplier=got("Mayoreo Sol", "con Mayoreo Sol")))
    proposed = scene.say("regresan el 27 de diciembre, 48 mil en total, con Mayoreo Sol")
    assert scene.model.calls == 4 and "Precio: $48,000 MXN" in proposed[0][1]["body"] and "Mayoreo Sol" in proposed[0][1]["body"]  # router + reading, twice
    scene.say(button=proposal_button(proposed, "ok"))
    assert len(operations(scene)) == 1


def test_a_partial_reply_is_progress_and_the_rest_is_asked_again(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, return_date=NONE, price=NONE, price_basis="unknown", supplier=NONE)))
    scene.say("Cotización para Julián Rivas Carmona a Cancún, sale el 20 de diciembre de 2026, la cotización fue el 10 de septiembre de 2026, mi comisión es de $3,000 MXN")
    scene.model.will(route(answers=AP.YES), reading(return_date=got("2026-12-27", "regresan el 27 de diciembre")))
    again = scene.say("regresan el 27 de diciembre")
    assert "Me falta el precio total del viaje, para todos y el proveedor." in bodies(again)[0] and "regreso" not in bodies(again)[0]
    assert scene.rows("SELECT payload->>'return_date' FROM drafts WHERE tenant_id = %s") == [("2026-12-27",)]


def test_a_reply_with_nothing_readable_asks_the_same_group_again_with_a_note(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, return_date=NONE, price=NONE, price_basis="unknown", supplier=NONE)))
    scene.say("Cotización para Julián Rivas Carmona a Cancún, sale el 20 de diciembre de 2026, la cotización fue el 10 de septiembre de 2026, mi comisión es de $3,000 MXN")
    scene.model.will(route(answers=AP.YES), reading())
    again = scene.say("no sé")
    assert "No pude leer esos datos. Me falta la fecha de regreso" in bodies(again)[0]


def test_never_more_than_three_pieces_of_data_in_one_question(scene):
    scene.model.will(route(1), reading(destination=got("Cancún")))
    asked = scene.say("Cotización a Cancún")
    text = bodies(asked)[0]
    assert "el nombre y apellido del pasajero principal, la fecha de salida y la fecha de regreso" in text
    assert "precio" not in text and "proveedor" not in text


def test_two_amounts_are_never_asked_together_so_a_bare_number_cannot_be_the_wrong_one(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**dict(WITHOUT_COMMISSION, price=NONE, price_basis="unknown", currency=got("MXN", "MXN"))))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta") + " MXN")
    text = bodies(asked)[0]
    assert "el precio total" in text and "comisión" not in text
    assert "Me falta" not in text  # a single field is asked as a plain question


def test_the_currency_is_asked_alone_with_its_options_and_ends_the_group(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**dict(WITHOUT_COMMISSION, price=NONE, price_basis="unknown", supplier=NONE)))
    asked = scene.say("Venta a Julián Rivas Carmona a Cancún, sale el 20 de diciembre de 2026 y regresa el 27 de diciembre de 2026")
    assert "Me falta el precio total del viaje, para todos y el proveedor." in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading(price=got("48000", "48 mil en total"), price_basis="total", supplier=got("Mayoreo Sol", "Mayoreo Sol")))
    currency = scene.say("48 mil en total, Mayoreo Sol")
    assert currency[0][0] == "buttons" and "moneda" in bodies(currency)[0] and len(currency[0][1]["buttons"]) == 3


# --- PED-02: a question always says which operation it is about ---

def test_a_question_names_the_operation_even_when_nothing_is_known_yet(scene):
    scene.model.will(route(1), reading(destination=got("Cancún")))
    assert bodies(scene.say("Cotización a Cancún"))[0].startswith("Sobre la cotización que estás registrando.")
    scene.model.will(route(2), reading(destination=got("Cancún")))
    assert bodies(scene.say("Venta a Cancún"))[0].startswith("Sobre la venta que estás registrando.")


def test_with_two_drafts_each_question_names_its_own_client(scene):
    scene.model.will(route(1), reading(**dict(FULL, price=NONE, price_basis="unknown", supplier=NONE)))
    first = scene.say(MESSAGE)
    scene.model.will(route(1), reading(**dict(FULL, client_name=got("Marisol Ruiz Vega"), destination=got("Cancún"), price=NONE, price_basis="unknown",
                                              supplier=NONE)))
    second = scene.say(MESSAGE.replace("Julián Rivas Carmona", "Marisol Ruiz Vega"))
    assert "Julián Rivas Carmona" in bodies(first)[0] and "Marisol Ruiz Vega" in bodies(second)[0]


def test_a_doubt_the_model_had_about_a_value_the_reply_did_not_change_is_not_added_to_the_summary(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, return_date=NONE, price=NONE, price_basis="unknown", supplier=NONE)))
    scene.say("Cotización para Julián Rivas Carmona a Cancún, sale el 20 de diciembre de 2026, la cotización fue el 10 de septiembre de 2026, mi comisión es de $3,000 MXN")
    # the reply also mentions another departure date, unsure: the draft keeps ITS date, so that doubt describes nothing that is in the draft
    scene.model.will(route(answers=AP.YES), reading(return_date=got("2026-12-27", "regresan el 27 de diciembre"), price=got("48000", "48 mil en total"),
                                                    price_basis="total", supplier=got("Mayoreo Sol", "con Mayoreo Sol"),
                                                    departure_date=got("2026-12-21", "el 21 de diciembre", unsure=True)))
    proposed = scene.say("regresan el 27 de diciembre, 48 mil en total, con Mayoreo Sol, no sé si el 21 de diciembre")
    assert "Salida: 20 dic 2026\n" in proposed[0][1]["body"] and "(con duda)" not in proposed[0][1]["body"]


def test_a_terse_reply_is_read_with_the_question_it_answers_so_bare_values_mean_something(scene):
    """Found in the first real use (2026-09-30): "1 de enero, 55 mil, hoteldo" filled nothing because the model saw the words without the question."""
    scene.model.will(route(1), reading(**dict(FULL, return_date=NONE, price=NONE, price_basis="unknown", supplier=NONE)))
    scene.say("Cotización para Julián Rivas Carmona a Cancún, sale el 20 de diciembre de 2026, la cotización fue el 10 de septiembre de 2026, mi comisión es de $3,000 MXN")
    scene.model.will(route(answers=AP.YES), reading(return_date=got("2027-01-01", "1 de enero"), price=got("55000", "55 mil"), price_basis="total",
                                                    supplier=got("hoteldo", "hoteldo")))
    proposed = scene.say("1 de enero, 55 mil, hoteldo")
    shown = scene.model.shown[-1]
    assert "Context: the text is the salesperson's REPLY" in shown and '"la fecha de regreso"' in shown and '"el proveedor"' in shown
    assert shown.endswith('Text: "1 de enero, 55 mil, hoteldo"')
    body = proposed[0][1]["body"]
    assert "Regreso: 1 ene 2027" in body and "Precio: $55,000 MXN" in body and "Proveedor: hoteldo" in body


def test_a_single_field_question_does_not_add_the_context_to_the_reading(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, price=NONE, price_basis="unknown")))
    scene.say(MESSAGE)
    scene.model.will(route(answers=AP.YES), reading(price=got("48000", "48 mil en total"), price_basis="total"))
    scene.say("48 mil en total")
    assert "Context:" not in scene.model.shown[-1] and "Precio total del viaje: 48 mil en total" in scene.model.shown[-1]


def test_a_correction_is_read_with_the_kind_of_summary_it_corrects(scene):
    """Found by the messy-session scenarios (2026-09-30): after Corregir a bare "52 mil" was not taken as the price."""
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**FULL))
    sent = scene.say(MESSAGE)
    scene.say(button=proposal_button(sent, "fix"))
    scene.model.will(route(answers=AP.YES), reading(price=got("52000", "52 mil"), price_basis="total"))
    proposed = scene.say("52 mil")
    shown = scene.model.shown[-1]
    assert "CORRECTION of the summary of a quote" in shown and shown.endswith('Text: "52 mil"')
    assert "Precio: $52,000 MXN" in proposed[0][1]["body"]


def test_a_sale_said_to_be_paid_is_registered_with_its_payment_in_one_tap(scene):
    """Real chat, 2026-10-04: «y ya está liquidado» was kept as a note and the panel showed the whole price as owed. Edgar, 2026-10-05: the summary already says «Pago: Liquidado», a second question about the payment was
    noise: the payment of the whole price is written WITH the sale, in the same transaction."""
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**dict(WITHOUT_COMMISSION, paid_in_full=got("true", "ya está liquidado"))))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta") + " y ya está liquidado")
    asked = scene.say(button=asked[0][1]["buttons"][0]["id"])                      # Pesos (MXN)
    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3,000")))
    proposed = scene.say("3,000")                                                  # a settled sale has no due date to ask for (2026-10-05)
    assert "Pago: Liquidado ($48,000 MXN)" in proposed[0][1]["body"]
    assert scene.rows("SELECT count(*) FROM payments WHERE tenant_id = %s") == [(0,)]                # nothing recorded before the tap

    done = scene.say(button=proposal_button(proposed, "ok"))
    assert len(bodies(done)) == 1 and bodies(done)[0].startswith("Listo, registré la venta") and "Registré también su pago de $48,000 MXN: queda liquidada." in bodies(done)[0]
    assert scene.rows("SELECT amount, currency FROM payments WHERE tenant_id = %s") == [(Decimal("48000.00"), "MXN")]


def test_paid_said_as_the_answer_to_the_due_date_question_registers_the_sale_with_no_due_date_and_its_payment(scene):
    """Real chat, 2026-10-05 (Gisela, a trip already taken): the bot asked «¿Cuál es la fecha límite de pago?», she answered «Ya está liquidada» and was told it still needed the date. A settled sale has none: it is registered
    without it, the summary says «Liquidado», and the payment of the whole price is proposed. NOT a rule about words: the reading marks the sale as paid, and `missing` excuses only the due date."""
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**WITHOUT_COMMISSION))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta"))
    asked = scene.say(button=asked[0][1]["buttons"][0]["id"])                      # Pesos (MXN)
    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3,000")))
    asked = scene.say("3,000")
    assert "fecha límite" in bodies(asked)[0] and "Si ya está liquidada, dímelo" in bodies(asked)[0]   # the way out is in the question
    scene.model.will(route(answers=AP.YES), reading(paid_in_full=got("true", "ya está liquidada")))
    proposed = scene.say("Ya está liquidada")
    assert "Pago: Liquidado" in proposed[0][1]["body"] and "Pago límite" not in proposed[0][1]["body"]
    done = scene.say(button=proposal_button(proposed, "ok"))
    assert bodies(done)[0].startswith("Listo, registré la venta") and "Registré también su pago de $48,000 MXN" in bodies(done)[0]
    assert scene.rows("SELECT type, payment_due_date, settled_on_registration FROM operations WHERE tenant_id = %s") == [("sale", None, True)]
    assert scene.rows("SELECT amount FROM payments WHERE tenant_id = %s") == [(Decimal("48000.00"),)]


def test_a_sale_not_said_to_be_paid_proposes_no_payment(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**WITHOUT_COMMISSION))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta"))
    asked = scene.say(button=asked[0][1]["buttons"][0]["id"])
    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3,000")))
    scene.say("3,000")
    scene.model.will(route(answers=AP.YES), reading(payment_due_date=got("2026-11-30", "30 de noviembre")))
    proposed = scene.say("30 de noviembre")
    assert "Pago: Liquidado" not in proposed[0][1]["body"]
    done = scene.say(button=proposal_button(proposed, "ok"))
    assert len(done) == 1 and scene.rows("SELECT count(*) FROM payments WHERE tenant_id = %s") == [(0,)]


PAST = (MESSAGE.replace("20 de diciembre de 2026", "15 de septiembre de 2026").replace("27 de diciembre de 2026", "26 de septiembre de 2026").replace("Cotización", "Venta")
        .replace("La cotización fue el 10 de septiembre de 2026. ", ""))      # the day of the sale is NOT said: it is asked
PAST_FULL = dict(WITHOUT_COMMISSION, departure_date=got("2026-09-15", "sale el 15 de septiembre de 2026"), return_date=got("2026-09-26", "regresa el 26 de septiembre de 2026"), operation_date=NONE)


def _past_sale_until_the_due_date(scene, **extra):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**{**PAST_FULL, **extra}))
    asked = scene.say(PAST + (" Vendí el 10 de septiembre." if "operation_date" in extra else ""))
    assert "¿la venta ya está liquidada?" in bodies(asked)[0]                       # a past trip: paid or not comes first (2026-10-05)
    asked = scene.say(button=asked[0][1]["buttons"][1]["id"])                      # No, aún se debe
    asked = scene.say(button=asked[0][1]["buttons"][0]["id"])                      # Pesos (MXN)
    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3,000")))
    scene.say("3,000")
    scene.model.will(route(answers=AP.YES), reading(payment_due_date=got("2026-08-15", "15 de agosto")))
    return scene.say("15 de agosto")


def test_a_sale_of_a_trip_that_already_happened_asks_the_day_it_was_sold_and_keeps_it(scene):
    """Real chat, 2026-10-04: a sale of September registered in October counted as October's (the bot assumed today). The booking date is asked, not assumed (REG-20, now for every quote and sale: REG-21)."""
    asked = _past_sale_until_the_due_date(scene)
    assert "¿Qué día se vendió?" in bodies(asked)[0] and "Si no te acuerdas del día, dime al menos el mes." in bodies(asked)[0] and operations(scene) == []
    scene.model.will(route(answers=AP.YES), reading(operation_date=got("2026-09-10", "10 de septiembre de 2026")))
    proposed = scene.say("10 de septiembre de 2026")
    assert "Fecha: 10 sep 2026" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    from datetime import date
    assert scene.rows("SELECT sale_date FROM operations WHERE tenant_id = %s") == [(date(2026, 9, 10),)]


def test_a_sale_that_already_says_the_day_it_was_closed_does_not_ask_it(scene):
    proposed = _past_sale_until_the_due_date(scene, operation_date=got("2026-09-10", "Vendí el 10 de septiembre"))
    assert "¿Qué día se vendió?" not in bodies(proposed)[0]


# REG-21 (Edgar, 2026-10-06): the day is asked ALWAYS when it was not said, for a quote, a sale of a trip still to come and a conversion: it used to be asked only for a sale of a trip that already happened.

def test_a_quote_asks_the_day_it_was_made_when_it_was_not_said(scene):
    supplier(scene, "Mayoreo Sol")
    # a quote of a trip still to come (2026-10-22: with the trip already gone the quote cannot be «today»: `departure_before_the_quote`, test_date_rules.py)
    scene.model.will(route(1), reading(**dict(WITHOUT_COMMISSION, operation_date=NONE, commission=FULL["commission"])))
    asked = scene.say(MESSAGE.replace("La cotización fue el 10 de septiembre de 2026. ", ""))
    assert "¿Qué día se hizo la cotización?" in bodies(asked)[0] and "¿Qué día se vendió?" not in bodies(asked)[0] and operations(scene) == []
    scene.model.will(route(answers=AP.YES), reading(operation_date=got("2026-09-29", "hoy")))
    proposed = scene.say("hoy")
    assert "Fecha: 29 sep 2026" in proposed[0][1]["body"]                           # «hoy» is today of the scene, said by the person


def test_a_sale_of_a_trip_still_to_come_asks_the_day_it_was_sold_too(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**dict(WITHOUT_COMMISSION, operation_date=NONE)))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta").replace("La cotización fue el 10 de septiembre de 2026. ", ""))
    asked = scene.say(button=asked[0][1]["buttons"][0]["id"])                      # Pesos (MXN)
    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3,000")))
    asked = scene.say("3,000")
    scene.model.will(route(answers=AP.YES), reading(payment_due_date=got("2026-11-30", "30 de noviembre")))
    asked = scene.say("30 de noviembre")
    assert "¿Qué día se vendió?" in bodies(asked)[0] and operations(scene) == []   # nothing is assumed to be today


def test_a_quote_of_which_the_person_does_not_remember_even_the_month_is_not_registered_until_the_month_is_said(scene):
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(1), reading(**dict(FULL, operation_date=NONE)))
    scene.say(MESSAGE.replace("La cotización fue el 10 de septiembre de 2026. ", ""))
    scene.model.will(route(answers=AP.YES), reading(sale_date_unknown=got("true", "no me acuerdo")))
    asked = scene.say("no me acuerdo")
    assert "Necesito al menos el mes" in bodies(asked)[0] and "¿En qué mes fue?" in bodies(asked)[0] and operations(scene) == []
    scene.model.will(route(answers=AP.YES), reading(operation_date=got("2026-09", "septiembre")))
    proposed = scene.say("septiembre")
    assert "Fecha: sep 2026 (solo el mes)" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    from datetime import date
    assert scene.rows("SELECT quote_date, sale_date_precision FROM operations WHERE tenant_id = %s") == [(date(2026, 9, 1), "month")]


def test_a_sale_of_a_trip_that_already_happened_can_be_dated_by_its_month_and_is_saved_and_shown_as_one(scene):
    """Edgar, 2026-10-05: they do not always remember the day. The month is enough: saved as the first of it with its precision, shown as a month."""
    asked = _past_sale_until_the_due_date(scene)
    assert "¿Qué día se vendió?" in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading(operation_date=got("2026-09", "en septiembre")))
    proposed = scene.say("en septiembre")
    assert "Fecha: sep 2026 (solo el mes)" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    from datetime import date
    assert scene.rows("SELECT sale_date, sale_date_precision FROM operations WHERE tenant_id = %s") == [(date(2026, 9, 1), "month")]


def test_not_remembering_the_sale_date_is_not_accepted_the_bot_asks_for_at_least_the_month_and_never_makes_one_up(scene):
    """REG-21 (Edgar, 2026-10-06; it used to take the month of the trip, REG-20): that month is always the same or later than the real one and flowed into «how much was sold each month». «No me acuerdo» is read by the
    model (no word list); the person is asked for the month, and nothing is saved before it."""
    _past_sale_until_the_due_date(scene)
    scene.model.will(route(answers=AP.YES), reading(sale_date_unknown=got("true", "no me acuerdo")))
    asked = scene.say("no me acuerdo")
    assert "Necesito al menos el mes" in bodies(asked)[0] and "¿En qué mes fue?" in bodies(asked)[0] and operations(scene) == []
    scene.model.will(route(answers=AP.YES), reading(sale_date_unknown=got("true", "ni el mes")))
    again = scene.say("ni el mes")
    assert "¿En qué mes fue?" in bodies(again)[0] and operations(scene) == []      # asked again: it is the one thing that cannot be left out
    scene.model.will(route(answers=AP.YES), reading(operation_date=got("2026-09", "septiembre")))
    proposed = scene.say("septiembre")
    assert "Fecha: sep 2026 (solo el mes)" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    from datetime import date
    assert scene.rows("SELECT sale_date, sale_date_precision FROM operations WHERE tenant_id = %s") == [(date(2026, 9, 1), "month")]


def _settled_past_sale(scene, **drop):
    """A sale of a past trip, said (with the button) to be settled; returns what the bot asks next."""
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**{k: v for k, v in PAST_FULL.items() if k not in drop}))
    asked = scene.say(PAST)
    assert "¿la venta ya está liquidada?" in bodies(asked)[0] and [b["label"] for b in asked[0][1]["buttons"]] == ["Sí, liquidada", "No, aún se debe"]
    return scene.say(button=asked[0][1]["buttons"][0]["id"])                       # Sí, liquidada


def _settled_past_sale_until_the_commission(scene):
    asked = _settled_past_sale(scene)
    return scene.say(button=asked[0][1]["buttons"][0]["id"])                       # Pesos (MXN)


def test_a_settled_sale_of_a_past_trip_asks_the_commission_and_the_supplier_with_a_way_out_and_is_saved_without_them(scene):
    """Edgar, 2026-10-05: they are still asked (a good culture) but a person who does not remember is not stuck: «sin dato», the sale is marked as settled on registration, and its payment is written with it (dated the month of the sale)."""
    asked = _settled_past_sale(scene, supplier=None)
    assert "proveedor" in bodies(asked)[0] and "Si no te acuerdas, dímelo." in bodies(asked)[0] and "fecha límite" not in bodies(asked)[0]   # a settled sale has no due date to ask for
    scene.model.will(route(answers=AP.YES), reading(not_remembered=got("true", "no me acuerdo")))
    asked = scene.say("no me acuerdo")
    asked = scene.say(button=asked[0][1]["buttons"][0]["id"])                      # the currency: Pesos (MXN)
    assert "tu comisión" in bodies(asked)[0] and "Si no te acuerdas, dímelo." in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading(not_remembered=got("true", "tampoco me acuerdo")))
    asked = scene.say("tampoco me acuerdo")
    assert "¿Qué día se vendió?" in bodies(asked)[0]
    scene.model.will(route(answers=AP.YES), reading(operation_date=got("2026-09", "en septiembre")))
    proposed = scene.say("en septiembre")
    body = proposed[0][1]["body"]
    assert "• Comisión: sin dato" in body and "• Proveedor: sin dato" in body and "Pago: Liquidado ($48,000 MXN)" in body and "Fecha: sep 2026 (solo el mes)" in body
    done = scene.say(button=proposal_button(proposed, "ok"))
    assert "Registré también su pago de $48,000 MXN" in bodies(done)[0]
    from datetime import date
    assert scene.rows("SELECT commission, supplier_id, payment_due_date, sale_date, sale_date_precision, settled_on_registration FROM operations WHERE tenant_id = %s") == [(None, None, None, date(2026, 9, 1), "month", True)]
    assert scene.rows("SELECT amount, date FROM payments WHERE tenant_id = %s") == [(Decimal("48000.00"), date(2026, 9, 1))]


def test_a_settled_sale_that_gives_what_it_is_asked_is_saved_complete_and_marked_only_for_what_it_lacks(scene):
    asked = _settled_past_sale_until_the_commission(scene)
    assert "tu comisión" in bodies(asked)[0] and "Si no te acuerdas, dímelo." in bodies(asked)[0] and "el proveedor" not in bodies(asked)[0]   # the supplier came in the message: not asked
    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3,000")))
    asked = scene.say("3,000")
    scene.model.will(route(answers=AP.YES), reading(operation_date=got("2026-09-10", "10 de septiembre")))
    proposed = scene.say("10 de septiembre")
    assert "• Comisión: $3,000 MXN" in proposed[0][1]["body"] and "sin dato" not in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    assert scene.rows("SELECT commission, payment_due_date, settled_on_registration FROM operations WHERE tenant_id = %s") == [(Decimal("3000.00"), None, True)]   # no due date: marked


def test_a_past_sale_that_is_not_settled_is_asked_everything_as_any_sale(scene):
    asked = _past_sale_until_the_due_date(scene)
    assert "¿Qué día se vendió?" in bodies(asked)[0]                                # the due date was asked and given: «No» changes nothing


def test_with_pesos_only_a_sale_is_never_asked_its_currency_and_is_saved_in_pesos(scene, monkeypatch):
    monkeypatch.setenv("PESOS_ONLY", "1")
    supplier(scene, "Mayoreo Sol")
    scene.model.will(route(2), reading(**WITHOUT_COMMISSION))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta"))
    assert "moneda" not in bodies(asked)[0].lower() and "tu comisión" in bodies(asked)[0]      # the currency question is gone: the commission comes first
    scene.model.will(route(answers=AP.YES), reading(commission=got("3000", "3,000")))
    asked = scene.say("3,000")
    scene.model.will(route(answers=AP.YES), reading(payment_due_date=got("2026-11-30", "30 de noviembre")))
    proposed = scene.say("30 de noviembre")
    assert "Precio: $48,000 MXN" in proposed[0][1]["body"]
    scene.say(button=proposal_button(proposed, "ok"))
    assert scene.rows("SELECT currency, commission_currency FROM operations WHERE tenant_id = %s") == [("MXN", None)]


def test_with_pesos_only_a_price_in_dollars_is_answered_with_only_pesos_and_asked_again(scene, monkeypatch):
    monkeypatch.setenv("PESOS_ONLY", "1")
    supplier(scene, "Mayoreo Sol")
    dollars = {k: v for k, v in FULL.items() if k != "price"}
    scene.model.will(route(2), reading(**dollars, price=got("48000", "48,000 dólares"), currency=got("USD", "dólares")))
    asked = scene.say(MESSAGE.replace("Cotización", "Venta").replace("$48,000 MXN", "48,000 dólares"))
    assert "Por ahora solo manejo pesos" in bodies(asked)[0] and "dólares" in bodies(asked)[0] and operations(scene) == []
