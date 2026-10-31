const test = require("node:test");
const assert = require("node:assert");
const L = require("../lib.js");

const GOOD = { mode: "hotels", destination: "Cancún", origin: "Ciudad de Mexico", checkIn: "2026-11-12", checkOut: "2026-11-17", adults: 2, childAges: [5] };
const token = (o) => L.encodeJobFragment(o).slice(3);

test("a search link round-trips, accents included", () => {
  assert.ok(L.encodeJobFragment(GOOD).startsWith("#v="));
  assert.deepStrictEqual(L.parseJobFragment(token(GOOD)), GOOD);
});

test("a link is rebuilt field by field: anything unexpected is refused or dropped", () => {
  assert.strictEqual(L.parseJobFragment("no es base64 !!"), null);
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, mode: "other" })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, checkOut: "2026-11-12" })), null); // not after the check-in
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, checkOut: "2027-06-01" })), null); // more than 60 nights
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, adults: 0 })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, adults: "2" })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, childAges: [1, 2, 3, 4, 5, 6, 7] })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, childAges: [30] })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, destination: "x" })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, mode: "packages", origin: "" })), null); // a package needs its origin
  const sneaky = L.parseJobFragment(token({ ...GOOD, destination: "Can<script>cun", extra: "x", url: "https://evil.example/" }));
  assert.strictEqual(sneaky.destination, "Canscriptcun"); // markup characters are stripped
  assert.deepStrictEqual(Object.keys(sneaky).sort(), ["adults", "checkIn", "checkOut", "childAges", "destination", "mode", "origin"]); // nothing else is carried over
});

test("searchUrl builds either mode's results URL and the expected landing path matches it", () => {
  const portal = "https://ag1-hoteldo.e-agencias.com";
  const city = { code: "CIT_1569" };
  assert.strictEqual(L.searchUrl(portal, GOOD, city, null), `${portal}/accommodations/results/CIT_1569/2026-11-12/2026-11-17/2-5?from=SB2&facet=city&reSearch=true`);
  assert.match(L.searchUrl(portal, { ...GOOD, mode: "packages" }, city, { code: "CIT_4474" }), /\/trip\/start\/FH\/CIT_4474\/CIT_1569\//);
  assert.ok(new RegExp(L.resultsPathPattern("hotels")).test("/accommodations/results/CIT_1569/x"));
  assert.ok(new RegExp(L.resultsPathPattern("packages")).test("/trip/accommodations/results/PR123"));
});

const SERVER = "https://staff-bot-web-production.up.railway.app";
const WITH_POST = { ...GOOD, job: 7, token: "a".repeat(43), callback: `${SERVER}/api/portal-quotes/7/results` };

test("a link from Voyage carries where to post the result, the job and the single-use token", () => {
  assert.deepStrictEqual(L.parseJobFragment(token(WITH_POST)), { ...GOOD, post: { job: 7, token: "a".repeat(43), url: `${SERVER}/api/portal-quotes/7/results` } });
});

test("a link that names another server, another job's route or an incomplete post is refused whole", () => {
  assert.strictEqual(L.parseJobFragment(token({ ...WITH_POST, callback: "https://evil.example/api/portal-quotes/7/results" })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...WITH_POST, callback: `${SERVER}.evil.example/api/portal-quotes/7/results` })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...WITH_POST, callback: `${SERVER}/api/portal-quotes/8/results` })), null);           // another job's route
  assert.strictEqual(L.parseJobFragment(token({ ...WITH_POST, callback: `${SERVER}/api/portal-quotes/7/results?x=1` })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...WITH_POST, callback: `http://staff-bot-web-production.up.railway.app/api/portal-quotes/7/results` })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...WITH_POST, token: "short" })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...WITH_POST, job: "7" })), null);
  const { callback, ...noCallback } = WITH_POST;
  assert.strictEqual(L.parseJobFragment(token(noCallback)), null);
});

test("a link may carry the portal filters and sort: only the four known parameters with their known values", () => {
  const query = { stars: ["5", "4"], meal_plans: ["A"], rate_score: ["9"], sorting: ["total_price_ascending"] };
  assert.deepStrictEqual(L.parseJobFragment(token({ ...GOOD, query })).query, query);
  assert.strictEqual(L.parseJobFragment(token(GOOD)).query, undefined);                          // no query: nothing is added
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, query: {} })).query, undefined);
  for (const bad of [{ stars: ["9"] }, { stars: [] }, { stars: ["5", "5"] }, { stars: "5" }, { meal_plans: ["Z"] }, { sorting: ["price_descending"] }, { sorting: ["x&evil=1"] }, { zones: ["1"] }, { redirect: ["https://evil.example"] }, ["stars"], "stars=5"]) {
    assert.strictEqual(L.parseJobFragment(token({ ...GOOD, query: bad })), null, JSON.stringify(bad));   // a link that asks for anything else is refused whole
  }
});

test("the search URL carries the portal parameters, repeating the parameter for several values", () => {
  const portal = "https://ag1-hoteldo.e-agencias.com";
  const query = { stars: ["4", "5"], meal_plans: ["A"], sorting: ["total_price_ascending"] };
  assert.strictEqual(L.searchUrl(portal, { ...GOOD, query }, { code: "CIT_1569" }, null),
    `${portal}/accommodations/results/CIT_1569/2026-11-12/2026-11-17/2-5?from=SB2&facet=city&reSearch=true&stars=4&stars=5&meal_plans=A&sorting=total_price_ascending`);
  assert.match(L.searchUrl(portal, { ...GOOD, mode: "packages", query }, { code: "CIT_1569" }, { code: "CIT_4474" }), /\?from=PSB&nw=true&reSearch=true&stars=4&stars=5&meal_plans=A&sorting=total_price_ascending$/);
  assert.strictEqual(L.searchUrl(portal, GOOD, { code: "CIT_1569" }, null).endsWith("reSearch=true"), true);   // without a query the URL is exactly what it was
});

test("the budget and free cancellation are portal parameters too, with their exact shapes", () => {
  const query = { total_price_range: ["0-40000"], roompack_tags: ["free_cancellation"], stars: ["5"] };
  assert.deepStrictEqual(L.parseJobFragment(token({ ...GOOD, query })).query, query);
  for (const bad of [{ total_price_range: ["40000"] }, { total_price_range: ["0-40000", "0-50000"] }, { total_price_range: ["50000-40000"] }, { total_price_range: ["0-4000x"] }, { total_price_range: "0-40000" }, { total_price_range: ["0-40000&evil=1"] }, { roompack_tags: ["refundable"] }, { roompack_tags: ["free_cancellation", "free_cancellation"] }]) {
    assert.strictEqual(L.parseJobFragment(token({ ...GOOD, query: bad })), null, JSON.stringify(bad));
  }
  assert.match(L.searchUrl("https://x.e-agencias.com", { ...GOOD, query }, { code: "CIT_1" }, null), /reSearch=true&total_price_range=0-40000&roompack_tags=free_cancellation&stars=5$/);
});

test("paying in instalments is one more portal parameter, with its only value", () => {
  const query = { payment_type: ["prepaid_installments"], stars: ["5"] };
  assert.deepStrictEqual(L.parseJobFragment(token({ ...GOOD, query })).query, query);
  for (const bad of [{ payment_type: ["cash"] }, { payment_type: ["prepaid_installments", "prepaid_installments"] }, { payment_type: "prepaid_installments" }]) {
    assert.strictEqual(L.parseJobFragment(token({ ...GOOD, query: bad })), null, JSON.stringify(bad));
  }
  assert.match(L.searchUrl("https://x.e-agencias.com", { ...GOOD, query }, { code: "CIT_1" }, null), /reSearch=true&payment_type=prepaid_installments&stars=5$/);
});

test("a flight-only search needs the departure city and opens the portal's flight page with the airport codes and the travellers split", () => {
  const flights = { ...GOOD, mode: "flights", origin: "Ciudad de México", destination: "Cancún" };
  assert.strictEqual(L.parseJobFragment(token(flights)).mode, "flights");
  assert.strictEqual(L.parseJobFragment(token({ ...flights, origin: "" })), null);
  const url = L.searchUrl("https://x.e-agencias.com", { ...flights, adults: 2, childAges: [1, 6] }, { iata: "CUN" }, { iata: "MEX" });
  assert.match(url, /^https:\/\/x\.e-agencias\.com\/shop\/flights\/results\/roundtrip\/MEX\/CUN\/\d{4}-\d{2}-\d{2}\/\d{4}-\d{2}-\d{2}\/2\/1\/1\?from=SB&di=1&reSearch=true$/);
  assert.strictEqual(L.searchUrl("https://x.e-agencias.com", flights, { iata: "" }, { iata: "MEX" }), null);   // the portal gave no airport code
  assert.strictEqual(L.resultsPathPattern("flights"), "^/shop/flights/results/");
});

test("a flight link carries what to tick in the flight page's sidebar, by the boxes' own values, and nothing else", () => {
  const flights = { ...GOOD, mode: "flights", origin: "Ciudad de México", destination: "Cancún" };
  const query = { stops: ["NONE"], airlines: ["Aeroméxico", "Viva"], outboundAirports: ["MEX", "NLU"], baggage: ["checked"] };
  assert.deepStrictEqual(L.parseJobFragment(token({ ...flights, query })).query, query);
  for (const bad of [{ stops: ["TWO"] }, { baggage: ["big"] }, { outboundAirports: ["AICM"] }, { outboundAirports: ["mex"] }, { airlines: ["<b>x</b>"] }, { airlines: [] }, { airlines: ["Viva", "Viva"] }, { cabinClass: ["ECONOMY"] }, { stars: ["5"] }, { stops: "NONE" }]) {
    assert.strictEqual(L.parseJobFragment(token({ ...flights, query: bad })), null, JSON.stringify(bad));
  }
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, query: { stops: ["NONE"] } })), null);   // a hotel link cannot ask for flight boxes
});

test("the flight picker of a package is opened from the package's own address, with the path swapped and nothing else changed", () => {
  const results = "https://x.e-agencias.com/trip/accommodations/results/PR8f2f6dc3?searchParams=abc%3D&tripItem=H1&searchId=s1&stepNum=0&abcv=zz&currency=MXN&flow=FH&pageviewId=old#frag";
  const url = new URL(L.flightPickerUrl(results, "11111111-2222-4333-8444-555555555555"));
  assert.strictEqual(url.pathname, "/trip/flight/PR8f2f6dc3");
  const p = url.searchParams;
  assert.deepStrictEqual([p.get("searchParams"), p.get("searchId"), p.get("abcv"), p.get("currency"), p.get("flow")], ["abc=", "s1", "zz", "MXN", "FH"]);
  assert.deepStrictEqual([p.get("tripItem"), p.get("stepNum"), p.get("real_traffic_4"), p.get("real_traffic")], ["F0", "1", "true", "true"]);
  assert.strictEqual(p.get("pageviewId"), "shopping-accommodations-it-11111111-2222-4333-8444-555555555555");
  assert.strictEqual(url.hash, "");
  for (const bad of ["https://x.e-agencias.com/accommodations/results/CIT_1/2026-11-12/2026-11-17/2", "https://evil.example.com/trip/accommodations/results/PR1?a=b", "not a url"]) {
    assert.strictEqual(L.flightPickerUrl(bad, "11111111-2222-4333-8444-555555555555"), null, bad);
  }
  assert.strictEqual(L.flightPickerUrl(results, "<script>"), null);
});

test("only a package link may carry what to tick in the picker", () => {
  const pkg = { ...GOOD, mode: "packages", origin: "Ciudad de México", destination: "Cancún" };
  const flightQuery = { stops: ["NONE"], outboundAirports: ["MEX"] };
  assert.deepStrictEqual(L.parseJobFragment(token({ ...pkg, flightQuery })).flightQuery, flightQuery);
  assert.strictEqual(L.parseJobFragment(token({ ...pkg, flightQuery: { stops: ["TWO"] } })), null);
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, flightQuery })), null);                                   // a hotel-only link cannot
  assert.strictEqual(L.parseJobFragment(token({ ...pkg, query: { stops: ["NONE"] } })), null);                     // and a package's hotel query still refuses flight keys
});

test("only a flight-only link may ask for the fares of one flight, and only with the option's price and legs", () => {
  const flights = { ...GOOD, mode: "flights", origin: "Ciudad de México", destination: "Cancún" };
  const faresFor = { price_total: 6687, currency: "MXN", legs: [{ from: "MEX", to: "CUN", depart: "20:05", arrive: "23:38", airline: "Aeroméxico" }, { from: "CUN", to: "MEX", depart: "10:34", arrive: "11:56" }] };
  const parsed = L.parseJobFragment(token({ ...flights, faresFor }));
  assert.deepStrictEqual(parsed.faresFor, { price_total: 6687, currency: "MXN", legs: [{ from: "MEX", to: "CUN", depart: "20:05", arrive: "23:38" }, { from: "CUN", to: "MEX", depart: "10:34", arrive: "11:56" }] });
  for (const bad of [{ ...faresFor, price_total: 0 }, { ...faresFor, currency: "EUR" }, { ...faresFor, legs: [] }, { ...faresFor, legs: [{ from: "mex", to: "CUN", depart: "20:05", arrive: "23:38" }] }, { ...faresFor, legs: [{ from: "MEX", to: "CUN", depart: "8pm", arrive: "23:38" }] }, "x"]) {
    assert.strictEqual(L.parseJobFragment(token({ ...flights, faresFor: bad })), null, JSON.stringify(bad));
  }
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, faresFor })), null);                                      // a hotel link cannot
});

// ---- HotelDO's own quotation: the link carries ONE package to quote, and no other kind of link may

const QUOTE = { hotel: "Grand Park Royal Cancún", legs: [{ from: "MEX", to: "CUN", depart: "18:55", arrive: "22:31", airline: "Aeroméxico" }, { from: "CUN", to: "MEX", depart: "06:01", arrive: "07:35", airline: "Aeroméxico" }], freeCancellation: false, total: 37902, currency: "MXN" };
const QUOTE_LINK = { ...GOOD, mode: "quote", childAges: [], query: { stars: ["5"] }, quote: QUOTE };

test("a quotation link round-trips and keeps the hotel, the flight, the rate kind and the total", () => {
  const request = L.parseJobFragment(token(QUOTE_LINK));
  assert.strictEqual(request.mode, "quote");
  assert.deepStrictEqual(request.quote, { ...QUOTE, hotelOnly: false, flightOnly: false, agent: {} });
  assert.deepStrictEqual(request.query, { stars: ["5"] });
  assert.strictEqual(L.searchUrl("https://ag1.e-agencias.com", request, { code: "CIT_1569" }, { code: "CIT_4474" }), "https://ag1.e-agencias.com/trip/start/FH/CIT_4474/CIT_1569/2026-11-12/2026-11-17/CIT_1569/2026-11-12/2026-11-17/2?from=PSB&nw=true&reSearch=true&stars=5");   // a package search first
  assert.strictEqual(L.resultsPathPattern("quote"), "^/trip/accommodations/results/");
});

test("a quotation link without its package, with a malformed one, or on another kind of link is refused", () => {
  assert.strictEqual(L.parseJobFragment(token({ ...QUOTE_LINK, quote: undefined })), null);
  for (const bad of [{ ...QUOTE, hotel: "" }, { ...QUOTE, legs: [] }, { ...QUOTE, legs: [{ ...QUOTE.legs[0], from: "mex" }] }, { ...QUOTE, legs: [{ ...QUOTE.legs[0], depart: "8pm" }] }, { ...QUOTE, total: 0 }, { ...QUOTE, total: "37902" }, { ...QUOTE, currency: "EUR" }, "x"]) {
    assert.strictEqual(L.parseJobFragment(token({ ...QUOTE_LINK, quote: bad })), null, JSON.stringify(bad));
  }
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, quote: QUOTE })), null);                                  // a hotel search cannot carry one
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, mode: "packages", quote: QUOTE })), null);
});

// ---- the moment a link stops working

test("a link keeps its expiry and refuses a malformed one", () => {
  const exp = 1793000000;
  assert.strictEqual(L.parseJobFragment(token({ ...GOOD, exp })).exp, exp);
  assert.strictEqual(L.parseJobFragment(token(GOOD)).exp, undefined);                                  // an older link has none
  for (const bad of ["soon", 1.5, 12, -1, 9999999999999]) {
    assert.strictEqual(L.parseJobFragment(token({ ...GOOD, exp: bad })), null, String(bad));
  }
});
