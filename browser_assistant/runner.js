// Runs one search against the agent's own HotelDO tab: resolve the destination, open the results in that tab, read them.
// Shared by the Chrome side panel (which calls it directly) and the Firefox background page (the popup asks it to: an
// Android popup can be dismissed while the page loads, a background page cannot).
(function (root) {
  const ext = typeof browser !== "undefined" ? browser : chrome;
  const PORTAL_HOST = /\.e-agencias\.com$/;
  const RESULTS_TIMEOUT_MS = 30000;
  const NAVIGATION_TIMEOUT_MS = 60000;
  const CONTENT_RETRIES = 12;
  const EXTRACT_DEADLINE_MS = RESULTS_TIMEOUT_MS + 25000; // the page waits up to RESULTS_TIMEOUT_MS and scrolls for about 10 s more
  const PROBE_DEADLINE_MS = 8000;
  const WRONG_PAGE_LIMIT_MS = 20000;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // The content script is injected when the page finishes loading, so the first messages after a navigation may find nobody yet.
  // `null` is a real answer (the portal did not recognise the destination); only silence or an error means "not there yet".
  async function ask(tabId, message) {
    for (let i = 0; i < CONTENT_RETRIES; i++) {
      try {
        const answer = await ext.tabs.sendMessage(tabId, message);
        if (answer !== undefined) return answer;
      } catch (e) {
        /* the content script is not there yet */
      }
      await sleep(500);
    }
    throw new Error("No pude hablar con la página de HotelDO. Recarga esa pestaña e inténtalo otra vez.");
  }

  function within(promise, ms) {
    let timer;
    const late = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error("timeout")), ms); });
    return Promise.race([promise, late]).finally(() => clearTimeout(timer));
  }

  function navigate(tabId, url) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        ext.tabs.onUpdated.removeListener(onUpdated);
        reject(new Error("La página tardó demasiado en cargar."));
      }, NAVIGATION_TIMEOUT_MS);
      function onUpdated(id, info) {
        if (id === tabId && info.status === "complete") {
          clearTimeout(timer);
          ext.tabs.onUpdated.removeListener(onUpdated);
          resolve();
        }
      }
      ext.tabs.onUpdated.addListener(onUpdated);
      ext.tabs.update(tabId, { url });
    });
  }

  function doneText(run) {
    return `${run.hotels.length} opciones leídas.` + (run.request.mode === "packages" ? " Ojo: en paquetes el precio es por persona." : "");
  }

  // request: { mode, destination, origin, checkIn, checkOut, adults, childAges }. Resolves with the run; rejects with a message for the agent.
  async function search(request, onStatus, options) {
    const extractDeadline = (options && options.extractDeadlineMs) || EXTRACT_DEADLINE_MS;
    const L = root.VoyageLib;
    const say = onStatus || (() => {});
    const [tab] = await ext.tabs.query({ active: true, currentWindow: true });
    const host = tab && tab.url ? new URL(tab.url).hostname : "";
    if (!PORTAL_HOST.test(host)) throw new Error("La pestaña activa no es tu portal de HotelDO (…e-agencias.com). Ábrelo e inicia sesión.");
    const portal = new URL(tab.url).origin;

    say("Buscando el destino…");
    const destination = await ask(tab.id, { cmd: "resolveCity", hint: request.destination, profile: "sbox-hotels-facet" });
    if (!destination || !destination.code) throw new Error(`El portal no reconoció el destino «${request.destination}».` + (destination && destination.debug ? ` Detalle: ${destination.debug}` : ""));

    let origin = null;
    if (request.mode === "packages") {
      origin = await ask(tab.id, { cmd: "resolveCity", hint: request.origin, profile: "sbox-flights" });
      if (!origin || !origin.code) throw new Error(`El portal no reconoció la ciudad de salida «${request.origin}».` + (origin && origin.debug ? ` Detalle: ${origin.debug}` : ""));
      if (String(origin.code).startsWith("AIR_")) throw new Error("Escribe la ciudad de salida, no el aeropuerto.");
    }
    const url = L.searchUrl(portal, request, destination, origin);

    say("Abriendo los resultados en tu pestaña…");
    await navigate(tab.id, url);
    say("Leyendo los resultados…");
    // The tab can still show the previous search for a moment after the load event, so the page must be the one asked for.
    const expect = L.resultsPathPattern(request.mode);
    async function readWhenItIsThePage() {
      for (;;) {
        const answer = await ask(tab.id, { cmd: "extract", timeoutMs: RESULTS_TIMEOUT_MS, expect, wantFlight: request.mode === "packages" });
        if (!answer || answer.reason !== "wrong_page") return answer;
        await sleep(500);
        if (Date.now() - startedAt > WRONG_PAGE_LIMIT_MS) return { ok: false, reason: "wrong_page", hint: `la pestaña sigue en ${answer.url}`, url: answer.url };
      }
    }
    const startedAt = Date.now();
    let out;
    try {
      out = await within(readWhenItIsThePage(), extractDeadline);
    } catch (e) {
      let seen = " La página no respondió.";
      try {
        const p = await within(ask(tab.id, { cmd: "probe" }), PROBE_DEADLINE_MS);
        seen = ` Estado de la página: ${p.path}, etapa «${p.stage}», ${p.cards} tarjetas, ancho ${p.width}px, ${p.mobileUA ? "versión de celular" : "versión de escritorio"}, «${p.text}».`;
      } catch (e2) { /* keep the generic note */ }
      throw new Error("La lectura de resultados tardó demasiado." + seen);
    }

    if (!out || !out.ok) {
      if (out && out.reason === "challenge") {
        throw new Error("HotelDO pidió una verificación en la pestaña. Resuélvela tú ahí y vuelve a buscar; el asistente no la toca.");
      }
      if (out && out.reason === "wrong_page") throw new Error(`La pestaña no llegó a la página de resultados (${out.hint}). Vuelve a intentarlo.`);
      const seen = out && out.hint ? ` Esto decía la página: «${out.hint}»` : "";
      throw new Error("HotelDO no mostró resultados (sesión vencida, verificación o sin disponibilidad)." + seen);
    }

    const hotels = out.hotels.slice().sort((a, b) => a.price_client - b.price_client);
    return { request: { ...request, destinationShown: destination.display || request.destination }, url, hotels, flight: out.flight || [] };
  }

  const api = { search, doneText, ask, navigate };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Runner = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
