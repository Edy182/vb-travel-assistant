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
