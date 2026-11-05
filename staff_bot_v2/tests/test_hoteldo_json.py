# -*- coding: utf-8 -*-
"""HotelDO's own list (`hoteldo_json`) and its use by the runner. The JSON is synthetic, shaped like the fields read live on 2026-11-04 (Edgar's Cancún package search for 3 people: 31 hotels, 21 on the page, commission 3,371 for the whole trip)."""
from types import SimpleNamespace

from staff_bot_v2 import hoteldo_json as hj, portal_packages as pk
from staff_bot_v2.portal_runner import Runner

URL = "https://ag.example/s-accommodations/api/accommodations/trip/PR1?from=MEX&from=CUN&limit=21&page=1&stepNum=2"
NOTICE = {"title": "Para tener en cuenta", "notices": [{"title": "Cargos adicionales", "messages": [
    {"text": "Al hacer el check-in, el hospedaje te cobrará 1,156 MXN adicionales por la estadía. No puedes usar tus puntos para pagar tasas y cargos cobrados por el alojamiento.", "is_list_item": False},
    {"text": "427 MXN Tasa eco-ambiental", "is_list_item": True}, {"text": "729 MXN Tasa de servicio", "is_list_item": True},
    {"text": "El monto puede variar según la habitación seleccionada y el tipo de cambio al momento del pago.", "is_list_item": False}]}]}


def item(name, main, commission, *, notice=True, stars=5.0, tags=("flexible_cancellation_policy",), main_text="Precio final por persona"):
    return {"accommodation": {"name": name, "stars": stars, "reviews": {"rating": 6.4}, "pictures": ["p1", "p2"]}, "accommodation_tags": list(tags),
            "prices": {"main": main, "main_text": main_text, "charges_at_destination_categorized_notice": NOTICE if notice else None}, "agency": {"commission": commission, "commission_percentage": 11}}


def row(name, price, commission=0):
    return {"hotel_name": name, "photos": [], "stars": 5, "rating": "6.4", "board": "Todo Incluido", "price_client": price, "price_base": 0, "commission_amount": commission, "price_currency": "MXN",
            "nights": 5, "people": 3, "price_basis": "per_person", "product": "Vuelo + Alojamiento", "taxes_included": True}


def test_money():
    assert hj.money("3,371") == 3371.0 and hj.money(31901) == 31901.0 and hj.money("1,234.50") == 1234.5
    assert hj.money(None) is None and hj.money("abc") is None and hj.money(True) is None


def test_names_lose_html_entities_and_match_across_spellings():
    assert hj.clean_name("The Royal Sands Resort &amp; Spa") == "The Royal Sands Resort & Spa"
    assert hj.key("The Royal Sands Resort &amp; Spa") == hj.key("The Royal Sands Resort & Spa") == hj.key("the royal sands resort y spa")
    assert hj.key("Cancún") == hj.key("Cancun")


def test_page_url_keeps_repeated_parameters():
    url = hj.page_url(URL, 2)
    assert url.count("from=") == 2 and "page=2" in url and "page=1" not in url and "limit=21" in url


def test_pages_missing_from_paging():
    assert hj.pages_missing({"paging": {"page": 1, "limit": 21, "total": 31}}) == [2]
    assert hj.pages_missing({"paging": {"page": 1, "limit": 21, "total": 21}}) == []
    assert hj.pages_missing({"paging": {"page": 1, "limit": 10, "total": 1000}}) == [2, 3, 4, 5]   # bounded
    assert hj.pages_missing({"paging": "odd"}) == [] and hj.pages_missing({}) == []


def test_the_notice_is_the_portals_sentence_with_its_list_and_without_its_closing_remark():
    text = hj.notice_text(item("A", "10,633", "3,371"))
    assert text == "Al hacer el check-in, el hospedaje te cobrará 1,156 MXN adicionales por la estadía (427 MXN Tasa eco-ambiental, 729 MXN Tasa de servicio)."
    assert hj.notice_text(item("A", "10,633", "3,371", notice=False)) == "" and hj.notice_text({}) == ""


def test_enrich_gives_the_commission_per_person_of_a_package_and_the_notice():
    hotels = [row("The Grand Oasis Cancún", 10633), row("Other", 12000, commission=500)]
    filled = hj.enrich(hotels, [item("The Grand Oasis Cancún", "10,633", "3,371"), item("Other", "12,000", "9,999")], party=3, package=True)
    assert filled == 1 and hotels[0]["commission_amount"] == round(3371 / 3, 2) and hotels[0]["notice"].startswith("Al hacer el check-in")
    assert hotels[1]["commission_amount"] == 500   # a commission the card gave is never overwritten
    stay = [row("The Grand Oasis Cancún", 31901)]
    hj.enrich(stay, [item("The Grand Oasis Cancún", "31,901", "3,371")], party=3, package=False)
    assert stay[0]["commission_amount"] == 3371   # a hotel-only search: the whole stay


def test_the_portals_own_label_says_the_price_is_per_person_when_the_card_did_not():
    """Edgar's Acapulco search of 2026-11-05: the card's first message came up empty, every hotel was read as «stay_total» and the whole platform was left out of the options."""
    hotels = [{**row("Ritz", 11107), "price_basis": "stay_total"}, {**row("Other", 12000), "price_basis": "stay_total"}, {**row("Third", 13000), "price_basis": "stay_total"}]
    hj.enrich(hotels, [item("Ritz", "11,107", "4,066"), item("Other", "12,000", "1", main_text="Precio final del paquete"), item("Third", "99,999", "1")], party=3, package=True)
    assert hotels[0]["price_basis"] == "per_person"
    assert hotels[1]["price_basis"] == "stay_total"   # the label does not say «por persona»: nothing is assumed
    assert hotels[2]["price_basis"] == "stay_total"   # the figure is not the one the card gave: the label is about another price
    stay = [{**row("Ritz", 31901), "price_basis": "stay_total"}]
    hj.enrich(stay, [item("Ritz", "31,901", "3,371")], party=3, package=False)
    assert stay[0]["price_basis"] == "stay_total"   # a hotel-only search is not touched


def test_enrich_cleans_the_name():
    hotels = [row("The Royal Sands Resort &amp; Spa", 10000)]
    hj.enrich(hotels, [item("The Royal Sands Resort &amp; Spa", "10,000", "5,097")], party=3, package=True)
    assert hotels[0]["hotel_name"] == "The Royal Sands Resort & Spa" and hotels[0]["commission_amount"] == round(5097 / 3, 2)


def test_extra_rows_add_the_hotels_the_page_did_not_show():
    hotels = [row("Known", 10000)]
    availability = [item("Known", "10,000", "3,000"), item("Expensive One", "20,000", "6,000", tags=()), item("No price", "", "1")]
    rows = hj.extra_rows(hotels, availability, party=3, all_inclusive=True)
    assert [r["hotel_name"] for r in rows] == ["Expensive One"]
    extra = rows[0]
    assert extra["price_client"] == 20000 and extra["commission_amount"] == 2000.0 and extra["board"] == "Todo Incluido" and extra["free_cancellation"] is False
    assert extra["nights"] == 5 and extra["price_basis"] == "per_person" and extra["photos"] == ["p1", "p2"] and extra["rating"] == "6.4" and extra["notice"]
    assert hj.extra_rows(hotels, availability, party=3, all_inclusive=False)[0]["board"] == ""   # not claimed unless the search asked for it
    assert hj.extra_rows([], availability, party=3, all_inclusive=True) == []


class FakePage:
    def __init__(self, second):
        self.second, self.asked = second, []

    def on(self, *_):
        pass

    def evaluate(self, _script, url):
        self.asked.append(url)
        return self.second


def runner_with(listing, second=None):
    runner = Runner.__new__(Runner)
    runner.page, runner._listing = FakePage(second), listing
    return runner


REQUEST = {"mode": "packages", "adults": 2, "childAges": [7], "filters": {"all_inclusive": True}}


def test_runner_completes_the_page_with_the_second_page_of_the_service():
    data = {"availability": [item("Known", "10,000", "3,000")], "paging": {"page": 1, "limit": 1, "total": 2}}
    runner = runner_with((URL, data), second={"availability": [item("Expensive One", "20,000", "6,000")]})
    out = runner._complete([row("Known", 10000)], REQUEST)
    assert [h["hotel_name"] for h in out] == ["Known", "Expensive One"] and out[0]["commission_amount"] == 1000.0 and out[1]["commission_amount"] == 2000.0
    assert "page=2" in runner.page.asked[0]


def test_runner_leaves_the_page_read_alone_when_the_service_was_not_seen_or_fails():
    hotels = [row("Known", 10000)]
    assert runner_with(None)._complete(hotels, REQUEST) == hotels
    broken = runner_with((URL, {"availability": [object()], "paging": {"page": 1, "limit": 1, "total": 2}}), second=None)
    assert broken._complete([row("Known", 10000)], REQUEST)[0]["hotel_name"] == "Known"


def test_a_hotel_only_search_is_not_completed_with_extra_rows():
    data = {"availability": [item("Known", "31,000", "3,000"), item("Other", "40,000", "4,000")], "paging": {"page": 1, "limit": 1, "total": 2}}
    runner = runner_with((URL, data))
    out = runner._complete([row("Known", 31000)], {**REQUEST, "mode": "hotels"})
    assert [h["hotel_name"] for h in out] == ["Known"] and runner.page.asked == []


def test_the_client_copy_carries_the_notice():
    notice = hj.notice_text(item("A", "1", "1"))
    request = {"destination": "Cancún", "checkIn": "2026-12-15", "checkOut": "2026-12-20", "adults": 2, "childAges": [7]}
    hotel = {"hotel_name": "Hotel Uno", "stars": 5, "board": "Todo Incluido", "rating": 8.1, "free_cancellation": True, "notice": notice}
    text = pk.render_client_copy(request, {}, {"hotel": hotel, "total": 31901, "legs": []})
    assert notice in text and "Hotel Uno" in text
    hotel["notice"] = ""
    assert "check-in" not in pk.render_client_copy(request, {}, {"hotel": hotel, "total": 31901, "legs": []})
