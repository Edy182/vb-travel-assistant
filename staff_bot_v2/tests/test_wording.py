# -*- coding: utf-8 -*-
"""Tests for wording.py: what the bot says for each result. Pure. The exact
Spanish is a first draft (Edgar and Gisela will correct it), so most checks look
for the facts a sentence must carry, not for every comma."""
import pytest

from staff_bot_v2 import wording
from staff_bot_v2.contracts import AttachmentMessage, DocumentType, Result, ResultType, TextMessage


def _say(kind, **data):
    return wording.result_messages(Result(type=kind, data=data))


# --- documents saved and waiting ---

def test_a_saved_document_says_what_it_is_and_whose_sale():
    [m] = _say(ResultType.DOCUMENT_SAVED, document_type="voucher", client="Julián Rivas", destination="Japón")
    assert m.body == "Guardé el voucher en la venta de Julián Rivas a Japón."


def test_saving_a_file_that_was_already_there_says_so_and_does_not_claim_to_have_saved_it():
    [m] = _say(ResultType.DOCUMENT_SAVED, document_type="itinerary", client="Julián Rivas", destination="Japón",
               already_had_it=True)
    assert "Ya tenía ese itinerario" in m.body and "no lo dupliqué" in m.body and "Guardé" not in m.body


def test_a_waiting_file_asks_whose_it_is():
    [m] = _say(ResultType.DOCUMENT_PENDING, file_name="itinerario_japon.pdf")
    assert m.body == "Guardé itinerario_japon.pdf sin dueño. ¿De quién es?"


def test_an_operation_without_destination_is_named_by_the_client_alone():
    [m] = _say(ResultType.DOCUMENT_SAVED, document_type="voucher", client="Marisol Ruiz", destination="")
    assert m.body == "Guardé el voucher en la venta de Marisol Ruiz."


@pytest.mark.parametrize("doc_type, saved, had", [
    ("itinerary", "Guardé el itinerario", "Ya tenía ese itinerario"),
    ("quote", "Guardé la cotización", "Ya tenía esa cotización"),                   # feminine
    ("id_document", "Guardé la identificación", "Ya tenía esa identificación"),       # feminine
    ("voucher", "Guardé el voucher", "Ya tenía ese voucher"),
    ("payment_proof", "Guardé el comprobante de pago", "Ya tenía ese comprobante de pago"),
    ("passport", "Guardé el pasaporte", "Ya tenía ese pasaporte"),
    ("other", "Guardé el documento", "Ya tenía ese documento"),
])
def test_the_article_agrees_with_the_noun(doc_type, saved, had):
    [a] = _say(ResultType.DOCUMENT_SAVED, document_type=doc_type, client="X", destination="Y")
    [b] = _say(ResultType.DOCUMENT_SAVED, document_type=doc_type, client="X", destination="Y", already_had_it=True)
    assert a.body.startswith(saved + " en la venta") and b.body.startswith(had + " en la venta")
    delivered, _ = _say(ResultType.DOCUMENT_DELIVERED, document_type=doc_type, client="X", destination="Y",
                        file_name="f.pdf", delivery={"mode": "attachment", "url": "https://u.test/d/1"})
    assert delivered.body.startswith("Aquí está " + saved.split(" ", 1)[1])


# --- delivering ---

def test_an_attachment_is_a_text_and_a_separate_attachment_message():
    text, attachment = _say(
        ResultType.DOCUMENT_DELIVERED, document_type="itinerary", client="Julián Rivas", destination="Japón",
        file_name="itin.pdf", delivery={"mode": "attachment", "url": "https://bot.example.test/d/abc", "valid_seconds": 600})
    assert isinstance(text, TextMessage) and "Aquí está el itinerario de Julián Rivas a Japón." == text.body
    assert isinstance(attachment, AttachmentMessage)
    assert (attachment.url, attachment.name) == ("https://bot.example.test/d/abc", "itin.pdf")


def test_several_documents_of_that_kind_says_it_sent_the_most_recent():
    text, _ = _say(ResultType.DOCUMENT_DELIVERED, document_type="itinerary", client="X", destination="Y",
                   file_name="a.pdf", has_more=True,
                   delivery={"mode": "attachment", "url": "https://u.test/d/1", "valid_seconds": 600})
    assert "más reciente" in text.body


@pytest.mark.parametrize("seconds, expected", [(3600, "1 hora"), (86400, "24 horas")])
def test_a_download_link_says_how_long_it_works(seconds, expected):
    [m] = _say(ResultType.DOCUMENT_DELIVERED, document_type="passport", client="Norma Reyes", destination="Cancún",
               file_name="p.pdf", delivery={"mode": "download_link", "url": "https://u.test/d/xyz", "valid_seconds": seconds})
    assert "https://u.test/d/xyz" in m.body and f"funciona {expected}" in m.body and "caduca" in m.body


def test_a_web_link_document_gives_the_address_and_promises_no_expiry():
    [m] = _say(ResultType.DOCUMENT_DELIVERED, document_type="itinerary", client="Julián Rivas", destination="Japón",
               file_name="x", delivery={"mode": "web_link", "url": "https://mayorista.example/it/1"})
    assert "https://mayorista.example/it/1" in m.body and "caduca" not in m.body


def test_an_unknown_delivery_mode_is_an_error_not_a_guess():
    with pytest.raises(ValueError):
        _say(ResultType.DOCUMENT_DELIVERED, document_type="itinerary", client="X", destination="Y", file_name="a",
             delivery={"mode": "carrier_pigeon", "url": "u"})


@pytest.mark.parametrize("seconds, expected", [(60, "1 minuto"), (600, "10 minutos"), (3600, "1 hora"),
                                               (7200, "2 horas"), (86400, "24 horas")])
def test_humanize_seconds(seconds, expected):
    assert wording.humanize_seconds(seconds) == expected


# --- saying what there is (DOC-11) ---

def test_none_of_that_kind_says_so_and_offers_what_there_is():
    [m] = _say(ResultType.DOCUMENTS_LISTED, client="Julián Rivas", destination="Japón", requested_type="itinerary",
               available=[{"type": "voucher", "count": 2}, {"type": "quote", "count": 1}])
    assert m.body == ("No tengo itinerarios de Julián Rivas a Japón. Sí tengo: 2 vouchers, 1 cotización. ¿Te mando alguno?")


def test_no_kind_named_lists_what_there_is():
    [m] = _say(ResultType.DOCUMENTS_LISTED, client="Julián Rivas", destination="Japón", requested_type=None,
               available=[{"type": "itinerary", "count": 1}, {"type": "passport", "count": 3}])
    assert m.body == "De Julián Rivas a Japón tengo: 1 itinerario, 3 pasaportes. ¿Cuál te mando?"


def test_an_operation_with_no_documents_says_so():
    [m] = _say(ResultType.DOCUMENTS_LISTED, client="Julián Rivas", destination="Japón", requested_type="voucher",
               available=[])
    assert "no tiene documentos guardados" in m.body and "registrado" not in m.body      # with no card there is nothing more to say


def test_an_operation_with_no_documents_shows_its_card_when_it_has_one():
    [m] = _say(ResultType.DOCUMENTS_LISTED, client="Julián Rivas", destination="Japón", requested_type=None, available=[], card="*Referencia 3: Julián Rivas*\nVenta activa")
    assert m.body.endswith("no tiene documentos guardados. Esto es lo que tengo registrado:\n\n*Referencia 3: Julián Rivas*\nVenta activa")


@pytest.mark.parametrize("doc_type", list(DocumentType))
def test_every_document_type_has_a_singular_and_a_plural_label(doc_type):
    assert wording.count_phrase(doc_type, 1) != wording.count_phrase(doc_type, 2)
    assert wording.count_phrase(doc_type, 1).startswith("1 ") and wording.count_phrase(doc_type, 2).startswith("2 ")


# --- the generic answers ---

def test_the_generic_answers():
    assert "No encontré esa venta" in _say(ResultType.NOT_FOUND)[0].body
    assert _say(ResultType.NO_PERMISSION)[0].body == "Eso solo lo puede hacer el dueño de la franquicia."
    assert "solo lo puede hacer Gisela" in _say(ResultType.NO_PERMISSION, who="Gisela")[0].body
    assert "Algo falló de mi lado" in _say(ResultType.NOT_AVAILABLE)[0].body
    assert _say(ResultType.NOT_DONE, reason="esa venta ya está cancelada")[0].body == "No lo hice: esa venta ya está cancelada"


def test_a_result_type_with_no_template_yet_says_so_loudly():
    with pytest.raises(NotImplementedError, match="no_such_type"):
        wording.result_messages(Result.model_construct(type="no_such_type", data={}))


def test_registered_says_what_was_written_without_repeating_its_number_and_does_not_duplicate_on_a_repeat():
    def say(**data):
        return wording.result_messages(Result(type=ResultType.REGISTERED, data=data))[0].body
    sale = dict(kind="sale", folio_number=12, client="Julián Rivas", destination="Cancún")
    assert say(**sale) == "Listo, registré la venta de Julián Rivas a Cancún."  # a result stored before the dates were carried
    dated = dict(sale, departure_date="2026-12-20", return_date="2026-12-27")
    assert say(**dated) == "Listo, registré la venta de Julián Rivas a Cancún (20 dic 2026 al 27 dic 2026)."  # document 20, section 5
    assert say(**{**sale, "kind": "quote"}).startswith("Listo, registré la cotización de ")
    again = say(already=True, **sale)
    assert "Ya estaba registrada la venta" in again and "referencia 12" in again and "No la dupliqué" in again


def test_the_queue_prompt_quotes_the_waiting_request_and_cuts_a_long_one():
    assert "«ya pagó Valentina»" in wording.queue_prompt_text("  ya  pagó   Valentina ")
    long = wording.queue_prompt_text("palabra " * 100)
    assert "…»" in long and len(long) < 260


def test_no_template_output_exceeds_whatsapps_limits_even_with_long_names():
    huge = "Nombre " * 100
    for messages in (
        _say(ResultType.DOCUMENT_SAVED, document_type="voucher", client=huge, destination=huge),
        _say(ResultType.DOCUMENTS_LISTED, client=huge, destination=huge, requested_type="voucher",
             available=[{"type": t.value, "count": 5} for t in DocumentType]),
    ):
        assert all(len(m.body) <= 4096 for m in messages)


def test_every_reason_a_file_can_be_refused_has_a_sentence_for_it():
    from staff_bot_v2.documents import FileRejection
    for rejection in FileRejection:
        reason = wording.rejection_reason(rejection)
        assert reason and reason[0].islower()  # it follows "No lo hice: "
    assert "16 MB" in wording.rejection_reason(FileRejection.TOO_LARGE)
