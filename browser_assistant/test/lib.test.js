const test = require("node:test");
const assert = require("node:assert");
const L = require("../lib.js");

test("occupancy lists adults and then one age per child", () => {
  assert.strictEqual(L.occupancy(2, []), "2");
  assert.strictEqual(L.occupancy(2, [5, 8]), "2-5-8");
});

test("the result URLs follow the shapes the server-side scraper used", () => {
  const o = "https://ag1-hoteldo.e-agencias.com";
  assert.strictEqual(L.hotelResultsUrl(o, "CIT_1", "2027-02-12", "2027-02-17", "2-5"), `${o}/accommodations/results/CIT_1/2027-02-12/2027-02-17/2-5?from=SB2&facet=city&reSearch=true`);
  assert.strictEqual(L.packageResultsUrl(o, "CIT_4474", "CIT_9", "2027-02-12", "2027-02-17", "2"), `${o}/trip/start/FH/CIT_4474/CIT_9/2027-02-12/2027-02-17/CIT_9/2027-02-12/2027-02-17/2?from=PSB&nw=true&reSearch=true`);
});

test("isIsoDate rejects impossible dates", () => {
  assert.ok(L.isIsoDate("2027-02-12"));
  assert.ok(!L.isIsoDate("2027-02-30"));
  assert.ok(!L.isIsoDate("12/02/2027"));
});

test("parseMoney reads the portal's price text", () => {
  assert.deepStrictEqual(L.parseMoney("Final 3 personas MXN$ 29,945"), { currency: "MXN", amount: 29945 });
  assert.deepStrictEqual(L.parseMoney("USD 1,250.50"), { currency: "USD", amount: 1250.5 });
  assert.strictEqual(L.parseMoney("sin precio"), null);
});

test("the client message names the stay, quotes the portal's Final cliente 'desde' and keeps the order it is given", () => {
  const text = L.quoteMessage({
    destination: "Cancún",
    checkIn: "2027-02-12",
    checkOut: "2027-02-17",
    adults: 2,
    children: 1,
    mode: "hotels",
    options: [
      { hotel_name: "Hotel Uno", stars: 5, board: "Todo Incluido", price_client: 24000, price_base: 20000, taxes_included: true, price_currency: "MXN" },
      { hotel_name: "Hotel Dos", stars: 4, board: "", price_client: 30000, price_base: 25000, taxes_included: false, price_currency: "MXN" },
    ],
  });
  assert.match(text, /12 de febrero de 2027 al 17 de febrero de 2027 \(5 noches, 2 adultos y 1 menor\)/);
  assert.match(text, /1\) Hotel Uno ★★★★★ · Todo Incluido\n {3}Total desde \$24,000 MXN \(impuestos incluidos\)/);
  assert.match(text, /2\) Hotel Dos ★★★★\n {3}Total desde \$30,000 MXN\n/);
  assert.match(text, /sujetos a disponibilidad/);
});

test("a package option is quoted per person, with a total only when no children travel", () => {
  const option = { hotel_name: "Riu Dunamar", stars: 4, board: "Todo Incluido", price_client: 17389, price_base: 13309, price_basis: "per_person", taxes_included: true, price_currency: "MXN" };
  const base = { destination: "Cancún", checkIn: "2026-11-05", checkOut: "2026-11-10", mode: "packages", options: [option] };
  const adultsOnly = L.quoteMessage({ ...base, adults: 2, children: 0 });
  assert.match(adultsOnly, /paquete de vuelo y hotel/);
  assert.match(adultsOnly, /Desde \$17,389 MXN por persona \(impuestos incluidos\)\n {3}\(2 personas: \$34,778 MXN\)/);
  const withChildren = L.quoteMessage({ ...base, adults: 2, children: 1 });
  assert.doesNotMatch(withChildren, /2 personas:/);
  assert.match(withChildren, /precio con menores se confirma al reservar/);
});

test("the flight block names each leg, the next-day arrival and the baggage once when both legs match", () => {
  const baggage = ["Incluye una mochila o bolsa", "No incluye equipaje de mano", "No incluye equipaje para documentar"];
  const flight = [
    { airline: "Aeroméxico", from: "MEX", depart: "21:00", stops: "Directo", to: "CUN", arrive: "00:32", days_later: 1, baggage },
    { airline: "Aeroméxico", from: "CUN", depart: "06:04", stops: "Directo", to: "MEX", arrive: "07:40", days_later: 0, baggage },
  ];
  assert.deepStrictEqual(L.flightLines(flight), [
    "Vuelo (referencia del portal):",
    "Ida: Aeroméxico MEX 21:00 → CUN 00:32 (+1 día), directo",
    "Regreso: Aeroméxico CUN 06:04 → MEX 07:40, directo",
    "Equipaje: incluye una mochila o bolsa; No incluye equipaje de mano; No incluye equipaje para documentar",
  ]);
  assert.deepStrictEqual(L.flightLines([]), []);
});

test("a leg without a stops label has no trailing comma", () => {
  const leg = { airline: "Aeroméxico", from: "CUN", depart: "10:34", stops: "", to: "NLU", arrive: "11:56", days_later: 0, baggage: [] };
  assert.deepStrictEqual(L.flightLines([leg]), ["Vuelo (referencia del portal):", "Vuelo: Aeroméxico CUN 10:34 → NLU 11:56"]);
});

// ---- HotelDO's own quotation: the closed list of clicks and the pure choices of the walk

test("only the buttons of the walk are pressed, each on its own page, and never the purchase", () => {
  const ok = (label, path) => L.clickAllowed(label, path);
  assert.ok(ok("Ver detalle", "/trip/accommodations/results/PR1") && ok("Seleccionar", "/trip/accommodations/detail/PR1") && ok("Siguiente", "/trip/flight/PR1") && ok("Comprar", "/trips/xs/PR1"));
  assert.ok(ok("Generar cotización", "/checkout/PRabc123/form") && ok("Generar", "/checkout/PRabc123/form"));
  assert.ok(!ok("Comprar", "/checkout/PRabc123/form"));                       // the form's own «Comprar» is the purchase
  assert.ok(!ok("Comprar", "/trip/flight/PR1") && !ok("Comprar", "/trip/accommodations/detail/PR1"));
  assert.ok(!ok("Siguiente", "/checkout/PRabc123/form") && !ok("Seleccionar", "/trips/xs/PR1"));
  assert.ok(!ok("Pagar", "/checkout/PRabc123/form") && !ok("Generar cotización", "/checkout/PRabc123/form/payment") && !ok("Generar", undefined));
  assert.deepStrictEqual(L.CLICKS.map((c) => c.label), ["Ver detalle", "Seleccionar", "Siguiente", "Siguiente", "Ver opciones", "Seleccionar", "Continuar", "Comprar", "Siguiente", "Seleccionar", "Ver opciones", "Continuar", "Generar cotización", "Generar"]);   // the whole list: adding a button is a change of this test
});

test("the quotation's address is the checkout's id on the agency's own portal, and nothing else", () => {
  assert.strictEqual(L.quotationUrl("https://ag1.e-agencias.com", "/checkout/PRb77237f/form"), "https://ag1.e-agencias.com/quotations/PRb77237f");
  assert.strictEqual(L.quotationUrl("https://evil.example.test", "/checkout/PRb77237f/form"), null);
  assert.strictEqual(L.quotationUrl("https://ag1.e-agencias.com", "/trips/xs/PRb77237f"), null);
});

test("the hotel is told apart ignoring accents and case, the flight by airports and times, and the rate by kind and price", () => {
  assert.ok(L.sameHotel("Grand Park Royal Cancún", " grand park royal  cancun ") && !L.sameHotel("Riu Ventura", "Riu Dunamar") && !L.sameHotel("", ""));
  const leg = (from, to, depart, arrive, airline) => ({ from, to, depart, arrive, airline });
  const aero = { price_total: 37902, legs: [leg("MEX", "CUN", "18:55", "22:31", "Aeroméxico"), leg("CUN", "MEX", "06:01", "07:35", "Aeroméxico")] };
  const viva = { price_total: 38000, legs: [leg("MEX", "CUN", "18:55", "22:31", "Viva"), leg("CUN", "MEX", "06:01", "07:35", "Viva")] };
  const other = { price_total: 40000, legs: [leg("NLU", "CUN", "13:30", "16:56", "Aeroméxico"), leg("CUN", "NLU", "07:01", "08:35", "Aeroméxico")] };
  assert.strictEqual(L.pickFlight([other, viva, aero], aero.legs), aero);                                        // the same times: the airline decides
  assert.strictEqual(L.pickFlight([other, viva], [leg("MEX", "CUN", "18:55", "22:31", "Aeromexico"), leg("CUN", "MEX", "06:01", "07:35", "Aeromexico")]), viva);   // none of that airline: still the flight at those times
  assert.strictEqual(L.pickFlight([other], aero.legs), null);
  assert.strictEqual(L.pickFlight([{ price_total: 1, legs: [aero.legs[0]] }], aero.legs), null);                  // a one-way is not a round trip
  const rates = [{ final: 20665, cancel: true }, { final: 18851, cancel: false }, { final: 22050, cancel: true }, { final: 19001, cancel: false }];
  assert.strictEqual(L.chooseRate(rates, false).final, 18851);                                                   // the cheapest of the kind the card showed
  assert.strictEqual(L.chooseRate(rates, true).final, 20665);
  assert.strictEqual(L.chooseRate([{ final: 5000, cancel: false }], true).final, 5000);                          // no rate of that kind: the cheapest of all
  assert.strictEqual(L.chooseRate([{ final: 0, cancel: false }], false), null);
});

test("the portal's total agrees with Voyage's within rounding and not beyond", () => {
  assert.ok(L.totalsAgree(37902, 37902) && L.totalsAgree(37930, 37902) && !L.totalsAgree(39000, 37902) && !L.totalsAgree(undefined, 37902) && !L.totalsAgree(37902, 0));
});


// ---- hotel-only quotation and the agent's own data

const HOTEL_ONLY_QUOTE = { hotel: "Urban Hotel", legs: [], hotelOnly: true, freeCancellation: true, total: 4602, currency: "MXN", agent: { name: "Edgar Duarte", phone: "5512345678", email: "edgar@example.test" } };

test("the buttons of a hotel-only trip are pressed on their own pages: the insurance step only for its choice, and the purchase still never", () => {
  const ok = (label, path) => L.clickAllowed(label, path);
  assert.ok(ok("Ver detalle", "/accommodations/results/CIT_1569/2026-12-12/2026-12-17/2") && ok("Seleccionar", "/accommodations/detail/265543/2026-12-12/2026-12-17/2"));
  assert.ok(ok("Siguiente", "/trips/xs/PR1") && ok("Siguiente", "/trips/xs/insurances/PR1") && ok("Seleccionar", "/trips/xs/insurances/PR1"));
  assert.ok(!ok("Seleccionar", "/trips/xs/PR1") && !ok("Siguiente", "/checkout/PRabc123/form") && !ok("Comprar", "/checkout/PRabc123/form"));
});

test("a hotel-only quotation link carries no flight and no departure city, and its search is the hotel list", () => {
  const request = L.parseJobFragment(L.encodeJobFragment({ mode: "quote", destination: "Yucatán", origin: "", checkIn: "2026-12-17", checkOut: "2026-12-20", adults: 2, childAges: [], query: {}, quote: HOTEL_ONLY_QUOTE }).slice(3));
  assert.deepStrictEqual(request.quote, { ...HOTEL_ONLY_QUOTE, flightOnly: false });
  assert.strictEqual(L.searchUrl("https://ag1.e-agencias.com", request, { code: "CIT_1569" }, null), "https://ag1.e-agencias.com/accommodations/results/CIT_1569/2026-12-17/2026-12-20/2?from=SB2&facet=city&reSearch=true");
  assert.strictEqual(L.resultsPathPattern("quote", true), "^/accommodations/results/");
  assert.strictEqual(L.resultsPathPattern("quote", false), "^/trip/accommodations/results/");   // a package quotation waits for the list, not for the loading page
  assert.ok(!new RegExp(L.resultsPathPattern("quote", false)).test("/trip/start/FH/CIT_4474/CIT_1569/2026-12-12/2026-12-17/CIT_1569/2026-12-12/2026-12-17/2-5"));
  assert.ok(new RegExp(L.resultsPathPattern("quote", false)).test("/trip/accommodations/results/PRcc31b3501"));
  assert.strictEqual(L.resultsPathPattern("packages"), "^/trip/");
});

test("a package quotation still needs its flight and its departure city, and a hotel-only one cannot carry a flight", () => {
  const enc = (o) => L.parseJobFragment(L.encodeJobFragment(o).slice(3));
  const base = { mode: "quote", destination: "Cancún", checkIn: "2026-12-12", checkOut: "2026-12-17", adults: 2, childAges: [], query: {} };
  const leg = { from: "MEX", to: "CUN", depart: "18:55", arrive: "22:31", airline: "Aeroméxico" };
  assert.strictEqual(enc({ ...base, origin: "", quote: { ...HOTEL_ONLY_QUOTE, hotelOnly: false } }), null);                              // no flight and not hotel-only: refused
  assert.strictEqual(enc({ ...base, origin: "Ciudad de Mexico", quote: { ...HOTEL_ONLY_QUOTE, hotelOnly: false, legs: [leg] } }).quote.hotelOnly, false);
  assert.strictEqual(enc({ ...base, origin: "", quote: { ...HOTEL_ONLY_QUOTE, legs: [leg] } }), null);                                    // hotel-only with a flight: refused
});

test("only a well-formed name, phone and e-mail of the agent survive, and nothing else of that object", () => {
  const clean = (agent) => L.cleanQuote({ ...HOTEL_ONLY_QUOTE, agent }).agent;
  assert.deepStrictEqual(clean({ name: "Edgar Duarte", phone: "5512345678", email: "edgar@example.test", password: "x" }), { name: "Edgar Duarte", phone: "5512345678", email: "edgar@example.test" });
  assert.deepStrictEqual(clean({ name: "E", phone: "55-1234", email: "not an email" }), {});
  assert.deepStrictEqual(clean("x"), {});
  assert.deepStrictEqual(L.cleanQuote({ ...HOTEL_ONLY_QUOTE, agent: undefined }).agent, {});
});


// ---- flight-only quotation

const FLIGHT_ONLY_QUOTE = { hotel: "Vuelo Ciudad de Mexico - Cancun", legs: [{ from: "MEX", to: "CUN", depart: "13:30", arrive: "16:56", airline: "Aeroméxico" }, { from: "CUN", to: "NLU", depart: "10:34", arrive: "11:56", airline: "Aeroméxico" }], flightOnly: true, freeCancellation: false, total: 3628, currency: "MXN" };

test("the flight-only quotation opens the flight results of its search and presses only the fares dialog's two buttons, on that page", () => {
  const request = L.parseJobFragment(L.encodeJobFragment({ mode: "quote", destination: "Cancún", origin: "Ciudad de Mexico", checkIn: "2026-12-12", checkOut: "2026-12-17", adults: 1, childAges: [], query: {}, quote: FLIGHT_ONLY_QUOTE }).slice(3));
  assert.strictEqual(request.quote.flightOnly, true);
  assert.strictEqual(L.searchUrl("https://ag1.e-agencias.com", request, { iata: "CUN" }, { iata: "MEX" }), "https://ag1.e-agencias.com/shop/flights/results/roundtrip/MEX/CUN/2026-12-12/2026-12-17/1/0/0?from=SB&di=1&reSearch=true");
  assert.strictEqual(L.resultsPathPattern("quote", false, true), "^/shop/flights/results/");
  assert.ok(L.clickAllowed("Ver opciones", "/shop/flights/results/roundtrip/MEX/CUN/2026-12-12/2026-12-17/1/0/0"));
  assert.ok(L.clickAllowed("Continuar", "/shop/flights/results/roundtrip/MEX/CUN/2026-12-12/2026-12-17/1/0/0"));
  assert.ok(!L.clickAllowed("Continuar", "/checkout/PRabc123/form") && !L.clickAllowed("Comprar", "/shop/flights/results/roundtrip/MEX/CUN/2026-12-12/2026-12-17/1/0/0") && !L.clickAllowed("Ver opciones", "/trips/xs/PR1"));
});

test("a flight-only quotation needs its legs and its departure city, and cannot also be hotel-only", () => {
  const enc = (o) => L.parseJobFragment(L.encodeJobFragment(o).slice(3));
  const base = { mode: "quote", destination: "Cancún", checkIn: "2026-12-12", checkOut: "2026-12-17", adults: 1, childAges: [], query: {} };
  assert.strictEqual(enc({ ...base, origin: "", quote: FLIGHT_ONLY_QUOTE }), null);                                       // no departure city: refused
  assert.strictEqual(enc({ ...base, origin: "Ciudad de Mexico", quote: { ...FLIGHT_ONLY_QUOTE, legs: [] } }), null);      // no legs: refused
  assert.strictEqual(enc({ ...base, origin: "Ciudad de Mexico", quote: { ...FLIGHT_ONLY_QUOTE, hotelOnly: true } }), null);
});

test("a walk is active while a job or a queue was touched in the last half hour", () => {
  const now = 10_000_000_000;
  assert.strictEqual(L.walkActive({}, now), false);
  assert.strictEqual(L.walkActive({ job: { at: now - 60_000 } }, now), true);
  assert.strictEqual(L.walkActive({ job: { at: now - 31 * 60_000 } }, now), false);
  assert.strictEqual(L.walkActive({ queue: { items: ["a"], at: now - 1000 } }, now), true);
  assert.strictEqual(L.walkActive({ queue: { items: [], at: now } }, now), false);
});

test("the link that hands the session over is not a walk, so the tone does not play for it (Edgar, 2026-11-03)", () => {
  const now = 10_000_000_000;
  const good = { mode: "session", job: 7, token: "t".repeat(30), callback: "https://staff-bot-web-production.up.railway.app/api/portal-quotes/7/results" };
  const token = Buffer.from(JSON.stringify(good)).toString("base64url");
  assert.ok(L.parseSessionFragment(token));
  assert.strictEqual(L.walkActive({ pendingLink: { token, at: now - 1000 } }, now), false);                              // waiting for the person to sign in: no tone
  assert.strictEqual(L.walkActive({ pendingLink: { token: "not-a-session-link-but-a-search-token", at: now } }, now), true);   // a search link still is a walk
});

test("the remote config can only replace a known selector with a well-formed one", () => {
  assert.strictEqual(L.sel("flightCard"), ".cluster-container");
  const cleaned = L.cleanConfig({ selectors: { flightCard: ".vuelo-card", nope: ".x", hotelCard: 5, loader: "a".repeat(201), dialogClose: "i.close <script>", fareNav: ".nav-new, .nav-old" }, actions: ["Comprar"], labels: { next: "Pagar" } });
  assert.deepStrictEqual(cleaned, { selectors: { flightCard: ".vuelo-card", fareNav: ".nav-new, .nav-old" } });   // unknown names, wrong types, too long, and odd characters are dropped; actions and labels do not exist
  assert.deepStrictEqual(L.cleanConfig(null), { selectors: {} });
  L.applyConfig({ selectors: { flightCard: ".vuelo-card" } });
  assert.strictEqual(L.sel("flightCard"), ".vuelo-card");
  assert.strictEqual(L.sel("hotelCard"), L.SELECTOR_DEFAULTS.hotelCard);
  L.applyConfig({});   // an empty config (the server's kill switch) goes back to the built-in ones
  assert.strictEqual(L.sel("flightCard"), ".cluster-container");
});

test("the link just tapped keeps the walk active before its job exists", () => {
  const now = 10_000_000_000;
  assert.strictEqual(L.walkActive({ pendingLink: { token: "x", at: now - 5_000 } }, now), true);
  assert.strictEqual(L.walkActive({ pendingLink: { token: "x", at: now - 31 * 60_000 } }, now), false);
});

test("a portal tab that failed to load or made no progress for two minutes is the one to reload, a few times at most", () => {
  const now = 10_000_000_000, portal = "https://ag1-hoteldo.e-agencias.com/accommodations/results/x";
  const walk = { job: { at: now - 10_000, stageAt: now - 10_000 } };
  const tab = (title, url) => ({ id: 1, title, url: url || portal });
  assert.strictEqual(L.stalledTab(walk, [tab("La conexión ha expirado")], now, { at: 0, reloads: 0 }).id, 1);          // the error page of Edgar's phone
  assert.strictEqual(L.stalledTab(walk, [tab("Resultados")], now, { at: 0, reloads: 0 }), null);                          // progressing: left alone
  const stuck = { job: { at: now - 200_000, stageAt: now - 200_000 } };
  assert.strictEqual(L.stalledTab(stuck, [tab("Resultados")], now, { at: 0, reloads: 0 }).id, 1);                         // no progress for two minutes
  assert.strictEqual(L.stalledTab(stuck, [tab("Resultados")], now, { at: now - 5_000, reloads: 1 }), null);               // not twice in 30 s
  assert.strictEqual(L.stalledTab(stuck, [tab("Resultados")], now, { at: 0, reloads: 4 }), null);                         // never more than four per walk
  assert.strictEqual(L.stalledTab(stuck, [tab("Iniciar sesión", "https://ag1-hoteldo.e-agencias.com/login/signin")], now, { at: 0, reloads: 0 }), null);   // a login waits for the person
  assert.strictEqual(L.stalledTab({}, [tab("La conexión ha expirado")], now, { at: 0, reloads: 0 }), null);              // no walk: nothing to rescue
  assert.strictEqual(L.stalledTab(walk, [tab("La conexión ha expirado", "https://example.com/")], now, { at: 0, reloads: 0 }), null);   // only the portal's tabs
});


test("a session link is recognised by its mode, its job, its own callback and its expiry", () => {
  const enc = (o) => Buffer.from(JSON.stringify(o)).toString("base64url");
  const good = { mode: "session", job: 7, token: "t".repeat(30), exp: Math.floor(Date.now() / 1000) + 600, callback: "https://staff-bot-web-production.up.railway.app/api/portal-quotes/7/results" };
  assert.deepStrictEqual(L.parseSessionFragment(enc(good)), { job: 7, token: "t".repeat(30), callback: good.callback, searching: false });
  assert.strictEqual(L.parseSessionFragment(enc({ ...good, search: true })).searching, true);                                                    // a search is waiting for this session: the page says it is searching
  assert.strictEqual(L.parseSessionFragment(enc({ ...good, callback: "https://evil.example/api/portal-quotes/7/results" })), null);   // another server
  assert.strictEqual(L.parseSessionFragment(enc({ ...good, callback: good.callback.replace("/7/", "/8/") })), null);                   // another job
  assert.strictEqual(L.parseSessionFragment(enc({ ...good, exp: 1 })), null);                                                          // expired
  assert.strictEqual(L.parseSessionFragment(enc({ ...good, mode: "hotels" })), null);                                                  // a search is not a hand-over
});

