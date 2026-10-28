// Follows a search link (see job.js) inside the agent's own, already logged-in portal tab:
//   new job -> resolve the destination -> go to the results URL -> (next page load) read the cards -> show them in the overlay.
// The job lives in storage, so it survives the page changes and a login in the middle: on the login page it just waits, and the
// first portal page after the person signs in picks it up again. A person taps a link for every search; nothing is clicked for them.
(async function () {
  const ext = typeof browser !== "undefined" ? browser : chrome;
  const L = globalThis.VoyageLib;
  const P = globalThis.VoyagePage;
  const O = globalThis.VoyageOverlay;
  const JOB_TTL_MS = 30 * 60 * 1000;
  const STAGE_LIMIT_MS = 25000;
  const MAX_ATTEMPTS = 2;
  const RESULTS_TIMEOUT_MS = 30000;

  let stored;
  try {
    stored = await ext.storage.local.get(["pendingLink", "job"]);
  } catch (e) {
    return;
  }

  let job = stored.job;
  if (stored.pendingLink) {
    await ext.storage.local.remove("pendingLink");
    const request = L.parseJobFragment(stored.pendingLink.token);
    if (!request) {
      O.status("El enlace de búsqueda no es válido. Pide uno nuevo a Voyage.", true);
      return;
    }
    job = { request, at: Date.now(), stage: "new", attempts: 0 };
    await ext.storage.local.set({ job });
  }
  if (!job) return;
  if (Date.now() - job.at > JOB_TTL_MS) {
    await ext.storage.local.remove("job");
    return;
  }

  const save = async (patch) => { job = { ...job, ...patch }; await ext.storage.local.set({ job }); };
  const request = job.request;

  // A link from Voyage carries where to post what was read; the background does the posting (a content script's own request would carry the portal's origin).
  async function report(payload) {
    if (!request.post) return null;
    try {
      const reply = await ext.runtime.sendMessage({ type: "post-result", url: request.post.url, token: request.post.token, payload });
      return reply && reply.ok ? "sent" : "refused";
    } catch (e) {
      return "failed";
    }
  }
  const fail = async (text, reason) => {
    await ext.storage.local.remove("job");
    const sent = await report({ ok: false, reason: reason || "error" });
    O.status(text + (sent === "sent" ? " Se lo avisé a Voyage." : ""), true);
  };
  const expect = L.resultsPathPattern(request.mode);
  const onResults = () => new RegExp(expect).test(location.pathname);

  async function readResults() {
    O.status("Leyendo los resultados…");
    const out = request.mode === "flights" ? await P.waitAndExtractFlights(RESULTS_TIMEOUT_MS, { expect, filters: request.query }) : await P.waitAndExtract(RESULTS_TIMEOUT_MS, { expect, wantFlight: request.mode === "packages" });
    if (!out.ok) {
      if (out.reason === "challenge") {
        await report({ ok: false, reason: "challenge" });
        O.status("HotelDO pidió una verificación. Resuélvela aquí; el asistente no la toca. Después vuelve a tocar el enlace.", true);
        return;
      }
      await fail("HotelDO no mostró resultados (sesión vencida, verificación o sin disponibilidad)." + (out.hint ? ` Esto decía la página: «${out.hint}»` : ""), out.reason === "wrong_page" ? "wrong_page" : "no_results");
      return;
    }
    await ext.storage.local.remove("job");
    if (request.mode === "flights") {
      const sentFlights = await report({ ok: true, hotels: [], flight: [], flights: out.flights });
      O.flights({ request, flights: out.flights }, sentFlights === "sent" ? "Los mandé a Voyage: te llegan por WhatsApp." : sentFlights ? "No pude mandarlos a Voyage." : "");
      return;
    }
    const hotels = out.hotels.slice().sort((a, b) => a.price_client - b.price_client);
    const sent = await report({ ok: true, hotels, flight: out.flight || [] });
    O.results({
      request: { ...request, destinationShown: job.destinationShown || request.destination },
      url: location.pathname,
      hotels,
      flight: out.flight || [],
      flight_debug: out.flight_debug,
    }, sent === "sent" ? "Los mandé a Voyage: te llegan por WhatsApp." : sent ? "No pude mandarlos a Voyage; puedes copiar el mensaje de aquí." : "");
  }

  async function startSearch() {
    await save({ attempts: (job.attempts || 0) + 1 });
    O.status("Buscando el destino…");
    const destination = await P.resolveCity(request.destination, request.mode === "flights" ? "sbox-flights" : "sbox-hotels-facet");
    if (!destination.code) return fail(`El portal no reconoció el destino «${request.destination}». Detalle: ${destination.debug || ""}`, "error");
    let origin = null;
    if (request.mode === "packages" || request.mode === "flights") {
      origin = await P.resolveCity(request.origin, "sbox-flights");
      if (!origin.code) return fail(`El portal no reconoció la ciudad de salida «${request.origin}».`, "error");
      if (request.mode === "packages" && String(origin.code).startsWith("AIR_")) return fail("La ciudad de salida del enlace es un aeropuerto; pide uno nuevo con la ciudad.", "error");
    }
    const searchUrl = L.searchUrl(location.origin, request, destination, origin);
    if (!searchUrl) return fail("El portal no dio el código de aeropuerto de la salida o del destino. Pide el enlace con otra ciudad.", "error");
    await save({ stage: "searching", stageAt: Date.now(), destinationShown: destination.display || request.destination });
    O.status("Abriendo los resultados…");
    location.assign(searchUrl);
  }

  const waitForResultsPath = (ms) => new Promise((resolve) => {
    const end = Date.now() + ms;
    const tick = () => (onResults() ? resolve(true) : Date.now() > end ? resolve(false) : setTimeout(tick, 400));
    tick();
  });

  if (location.pathname.startsWith("/login")) {
    O.status("Inicia sesión en HotelDO. Voyage sigue con tu búsqueda en cuanto entres.");
    return;
  }
  if (job.stage === "searching" && onResults()) return readResults();
  if (job.stage === "searching" && Date.now() - (job.stageAt || 0) < STAGE_LIMIT_MS) {
    O.status("Esperando los resultados…");
    if (await waitForResultsPath(STAGE_LIMIT_MS - (Date.now() - job.stageAt))) return readResults();
  }
  if ((job.attempts || 0) >= MAX_ATTEMPTS) {
    return fail(`No pude llegar a los resultados (la página quedó en ${location.pathname.slice(0, 60)}). Vuelve a tocar el enlace.`, "wrong_page");
  }
  return startSearch();
})();
