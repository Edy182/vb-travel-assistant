const test = require("node:test");
const assert = require("node:assert");

// A stand-in for the WebExtension API: one tab, a content script that answers from `script`.
const state = { tab: null, script: null, updated: [], listeners: [], failFirst: 0 };
globalThis.browser = {
  tabs: {
    query: async () => [state.tab],
    sendMessage: async (id, message) => {
      if (state.failFirst > 0) {
        state.failFirst -= 1;
        throw new Error("Receiving end does not exist");
      }
      return state.script(message);
    },
    update: (id, { url }) => {
      state.updated.push(url);
      setTimeout(() => state.listeners.forEach((l) => l(id, { status: "complete" })), 0);
    },
    onUpdated: {
      addListener: (l) => state.listeners.push(l),
      removeListener: (l) => { state.listeners = state.listeners.filter((x) => x !== l); },
    },
  },
};
globalThis.VoyageLib = require("../lib.js");
const Runner = require("../runner.js");

const PORTAL = "https://ag1-hoteldo.e-agencias.com";
const request = { mode: "hotels", destination: "Cancun", origin: "Ciudad de Mexico", checkIn: "2026-11-05", checkOut: "2026-11-10", adults: 2, childAges: [] };

function setup(script, tabUrl) {
  Object.assign(state, { tab: { id: 7, url: tabUrl || PORTAL + "/accommodations" }, script, updated: [], listeners: [], failFirst: 0 });
}

const hotels = [
  { hotel_name: "Caro", price_client: 30000 },
  { hotel_name: "Barato", price_client: 5000 },
];

test("a hotel search resolves the city, opens the results in the tab and returns the hotels cheapest first", async () => {
  setup((m) => (m.cmd === "resolveCity" ? { code: "CIT_1569", display: "Cancún, Quintana Roo, México" } : { ok: true, hotels, flight: [] }));
  const seen = [];
  const run = await Runner.search(request, (t) => seen.push(t));
  assert.deepStrictEqual(state.updated, [`${PORTAL}/accommodations/results/CIT_1569/2026-11-05/2026-11-10/2?from=SB2&facet=city&reSearch=true`]);
  assert.deepStrictEqual(run.hotels.map((h) => h.hotel_name), ["Barato", "Caro"]);
  assert.strictEqual(run.request.destinationShown, "Cancún, Quintana Roo, México");
  assert.deepStrictEqual(seen, ["Buscando el destino…", "Abriendo los resultados en tu pestaña…", "Leyendo los resultados…"]);
});

test("a package search resolves the origin as a city and builds the package URL", async () => {
  setup((m) => (m.cmd === "resolveCity" ? { code: m.profile === "sbox-flights" ? "CIT_4474" : "CIT_1569", display: "x" } : { ok: true, hotels, flight: [{ airline: "Aeroméxico" }] }));
  const run = await Runner.search({ ...request, mode: "packages" }, null);
  assert.match(state.updated[0], /\/trip\/start\/FH\/CIT_4474\/CIT_1569\/2026-11-05\/2026-11-10\/CIT_1569\/2026-11-05\/2026-11-10\/2\?from=PSB/);
  assert.strictEqual(run.flight.length, 1);
});

test("an airport as the origin of a package is refused", async () => {
  setup((m) => ({ code: m.profile === "sbox-flights" ? "AIR_55" : "CIT_1569", display: "x" }));
  await assert.rejects(Runner.search({ ...request, mode: "packages" }, null), /ciudad de salida, no el aeropuerto/);
  assert.deepStrictEqual(state.updated, []);
});

test("a tab that is not the agent's portal is refused before anything is touched", async () => {
  setup(() => assert.fail("must not ask the page"), "https://example.com/");
  await assert.rejects(Runner.search(request, null), /no es tu portal de HotelDO/);
});

test("an unknown destination stops the search", async () => {
  setup((m) => (m.cmd === "resolveCity" ? { code: null, debug: "página de celular, x.e-agencias.com; respuesta HTTP 404" } : assert.fail("must not read")));
  await assert.rejects(Runner.search(request, null), /no reconoció el destino.*Detalle: página de celular.*HTTP 404/);
});

test("a verification asked by the portal is reported and left to the person", async () => {
  setup((m) => (m.cmd === "resolveCity" ? { code: "CIT_1", display: "x" } : { ok: false, reason: "challenge", hint: "", url: PORTAL }));
  await assert.rejects(Runner.search(request, null), /pidió una verificación.*no la toca/);
});

test("no results reports what the page said", async () => {
  setup((m) => (m.cmd === "resolveCity" ? { code: "CIT_1", display: "x" } : { ok: false, reason: "no_results", hint: "Tu sesión ha expirado", url: PORTAL }));
  await assert.rejects(Runner.search(request, null), /no mostró resultados.*Tu sesión ha expirado/);
});

test("the first messages after a navigation may find no content script yet: it retries", async () => {
  setup((m) => (m.cmd === "resolveCity" ? { code: "CIT_1", display: "x" } : { ok: true, hotels, flight: [] }));
  state.failFirst = 2;
  const run = await Runner.search(request, null);
  assert.strictEqual(run.hotels.length, 2);
});

test("a read that never answers ends with an explanation of what the page looked like", async () => {
  setup((m) => {
    if (m.cmd === "resolveCity") return { code: "CIT_1", display: "x" };
    if (m.cmd === "probe") return { path: "/accommodations/results/CIT_1", readyState: "complete", stage: "settling hace 50 s", cards: 0, width: 412, mobileUA: true, text: "Ver en la app" };
    return new Promise(() => {}); // extract: never answers
  });
  await assert.rejects(Runner.search(request, null, { extractDeadlineMs: 50 }), /tardó demasiado.*etapa «settling hace 50 s».*0 tarjetas.*ancho 412px.*versión de celular.*Ver en la app/);
});

test("the previous page's cards are not read: it waits until the tab is on the page it asked for", async () => {
  let asked = 0;
  setup((m) => {
    if (m.cmd === "resolveCity") return { code: "CIT_1", display: "x" };
    asked += 1;
    return asked < 3 ? { ok: false, reason: "wrong_page", hint: "", url: "/trip/accommodations/results/PRold" } : { ok: true, hotels, flight: [] };
  });
  const run = await Runner.search(request, null);
  assert.strictEqual(asked, 3);
  assert.strictEqual(run.hotels.length, 2);
});

test("the page expected depends on the mode, and the flight header is awaited only for packages", async () => {
  const seen = [];
  setup((m) => {
    if (m.cmd === "resolveCity") return { code: "CIT_1", display: "x" };
    seen.push([m.expect, m.wantFlight]);
    return { ok: true, hotels, flight: [] };
  });
  await Runner.search(request, null);
  await Runner.search({ ...request, mode: "packages" }, null);
  assert.deepStrictEqual(seen, [["^/accommodations/results/", false], ["^/trip/", true]]);
});
