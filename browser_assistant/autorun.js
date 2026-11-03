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
    stored = await ext.storage.local.get(["pendingLink", "job", "queue"]);
  } catch (e) {
    return;
  }

  // A queue of quotations that was left waiting (the browser was in the background and Android froze or killed the page, or the tab was reloaded): any portal page that loads continues with its head. Only a
  // queue touched in the last half hour, only with no link being followed and no walk in progress, and never on the login page.
  if (!stored.pendingLink && !stored.job && stored.queue && Array.isArray(stored.queue.items) && stored.queue.items.length && Date.now() - (stored.queue.at || 0) < JOB_TTL_MS && !location.pathname.startsWith("/login")) {
    const head = stored.queue.items[0];
    const asRequest = L.parseJobFragment(head);
    if (asRequest && asRequest.mode === "quote" && asRequest.post && !(asRequest.exp && Date.now() / 1000 > asRequest.exp)) {
      O.status("Retomando las cotizaciones que quedaron pendientes…");
      await ext.storage.local.set({ pendingLink: { token: head, at: Date.now() } });   // as `job.js` would store a followed link; a reload (not a navigation to an address that differs only by its fragment) makes this script pick it up
      location.reload();
      return;
    }
    await ext.storage.local.remove("queue");   // its head is no longer usable: the rest would wait for nothing
  }

  await L.loadConfig(ext, Date.now());   // the server's selectors for the portal's structure, if it published any (otherwise the built-in ones)

  // A link that hands the signed-in session over: not a search. The background reads the cookies of this very tab and posts them to Voyage (it needs the person already signed in).
  if (stored.pendingLink) {
    const handOver = L.parseSessionFragment(stored.pendingLink.token);
    if (handOver) {
      await ext.storage.local.remove("pendingLink");
      if (location.pathname.startsWith("/login")) {
        await ext.storage.local.set({ pendingLink: stored.pendingLink });   // continues after the person signs in
        O.status("Inicia sesión en HotelDO. En cuanto entres, mando tu sesión a Voyage.", false, true);
        return;
      }
      O.status("Mandando tu sesión de HotelDO a Voyage…", false, true);
      let answer = null;
      try {
        answer = await ext.runtime.sendMessage({ type: "export-session", url: handOver.callback, token: handOver.token, job: handOver.job, page: document.cookie.split(";").map((c) => c.split("=")[0].trim()).filter(Boolean).slice(0, 80) });   // `page`: the names the page itself can read, for the probe
      } catch (e) { /* said below */ }
      // Said plainly and at the top (Edgar, 2026-11-03): the person has to know they can close the page, and see it without scrolling.
      O.status(answer && answer.ok ? (handOver.searching ? "✅ Listo. Ya puedes cerrar esta pantalla. Estoy buscando las mejores opciones y te las mando por WhatsApp." : "✅ Listo. Ya puedes cerrar esta pantalla.") : "No pude mandar tu sesión a Voyage" + (answer && answer.status ? ` (${answer.status})` : "") + ". Vuelve a tocar el enlace.", !(answer && answer.ok), answer && answer.ok ? "done" : true);
      return;
    }
  }

  let job = stored.job;
  if (stored.pendingLink) {
    await ext.storage.local.remove("pendingLink");
    const request = L.parseJobFragment(stored.pendingLink.token);
    if (!request) {
      O.status("El enlace de búsqueda no es válido. Pide uno nuevo a Voyage.", true);
      return;
    }
    if (request.exp && Date.now() / 1000 > request.exp) {   // Voyage would refuse the answer: nothing is searched in the portal for it
      O.status("Este enlace venció. Pídele uno nuevo a Voyage.", true);
      return;
    }
    // The quotations Voyage asked for after a search run one after the other: a link that is the head of that queue is one of them; any other link (the person tapped something else) drops the rest.
    const fromQueue = !!(stored.queue && Array.isArray(stored.queue.items) && stored.queue.items[0] === stored.pendingLink.token && Date.now() - (stored.queue.at || 0) < JOB_TTL_MS);
    if (stored.queue && !fromQueue) await ext.storage.local.remove("queue");
    job = { request, at: Date.now(), stage: "new", attempts: 0, fromQueue, resultsUrl: fromQueue ? stored.queue.resultsUrl : undefined };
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
  let followups = [];   // the quotations Voyage asked to make after this search (see `startQueue`)
  async function report(payload) {
    if (!request.post) return null;
    try {
      // What the background tone is doing on this phone, sent with every result so the server can say, per person, whether it works in their browser (Edgar, 2026-10-31: Gisela never saw «Ya puedes salir»).
      let awake = "none";
      try {
        const got = (await ext.storage.local.get("awake")).awake;
        awake = got ? (got.worked ? "on" : got.error ? "error: " + String(got.error).slice(0, 30) : "off") : "none";
      } catch (e) { /* the report goes without it */ }
      const reply = await ext.runtime.sendMessage({ type: "post-result", url: request.post.url, token: request.post.token, payload: { ...payload, awake } });
      followups = reply && reply.ok && Array.isArray(reply.followups) ? reply.followups : [];
      if (reply && reply.update) O.updateBanner(reply.update);   // a newer version exists: a button on the panel, which stays
      return reply && reply.ok ? "sent" : reply && reply.status === 410 ? "expired" : "refused";
    } catch (e) {
      return "failed";
    }
  }
  const EXPIRED = "El enlace venció mientras buscaba y Voyage no recibió el resultado: pídele uno nuevo.";
  const notSent = (sent, text) => (sent === "expired" ? EXPIRED : text);
  // After a search was posted, Voyage may answer with the quotations of its three options to make now (kept there for a while; nothing is sent to the person). They run in this tab one after the other, each as if its
  // link had been tapped: the head of the queue is the link being followed, and a failure or a challenge does not stop the rest, except a verification that needs the person.
  const asQuote = (token) => { const r = L.parseJobFragment(token); return r && r.mode === "quote" && r.post && !(r.exp && Date.now() / 1000 > r.exp) ? r : null; };
  async function startQueue() {
    const items = followups.filter((t) => asQuote(t)).slice(0, 3);
    if (!items.length) return;
    // The quotations start from the page of the FIRST search (its own address, with its search id), not from a new search: the options were read there (Edgar, 2026-10-31). Only for the kinds of search whose results
    // address is the page itself (hotels, flights); a package is read on its flight picker, so its quotations search again.
    const resultsUrl = (request.mode === "hotels" || request.mode === "flights") && onResults() ? location.href : undefined;
    await ext.storage.local.set({ queue: { items, at: Date.now(), resultsUrl } });
    O.status("Preparando las cotizaciones de las 3 opciones…");
    location.assign(`${location.origin}/#v=${items[0]}`);
  }
  async function nextInQueue(stopAll, extra) {   // `extra`: a try again that Voyage asked for after a failure (the answer to the failure carries it)
    const got = await ext.storage.local.get("queue");
    const more = (extra || []).filter((t) => asQuote(t));
    const rest = got.queue && Array.isArray(got.queue.items) && !stopAll ? got.queue.items.slice(1).concat(more) : [];
    if (!rest.length) {
      await ext.storage.local.remove("queue");
      if (!stopAll) O.status("Listo: las cotizaciones de las 3 opciones quedaron guardadas en Voyage." + await backNote());
      return;
    }
    await ext.storage.local.set({ queue: { items: rest, at: Date.now(), resultsUrl: got.queue && got.queue.resultsUrl } });
    O.status("Preparando las cotizaciones…");
    location.assign(`${location.origin}/#v=${rest[0]}`);
  }
  // The background keeps the browser awake while a walk runs (see `Awake` in background.js); only when it did can the person be told they may leave. Otherwise they are asked to keep this screen open.
  const backNote = async () => {
    try {
      const got = await ext.storage.local.get("awake");
      return got.awake && got.awake.worked ? " Ya puedes salir de esta pantalla." : "";
    } catch (e) {
      return "";
    }
  };
  // What the panel shows when Voyage has the result (Edgar, 2026-10-31: everything happens on WhatsApp, so the lists of options and the quotation's text are gone from the screen): one line. The full panel
  // (options, message to copy) is only the fallback for a result that could NOT be sent.
  const done = async (text) => O.status(text + await backNote());
  // As soon as the background tone is running (see `Awake` in background.js) the person is told they can leave: not at the end of the walk (Edgar, 2026-10-31). Nothing is written while it is not (the version and the
  // state of the tone stay in storage and in the team page of the panel, not on this one).
  const showAwake = async () => {
    try {
      const got = await ext.storage.local.get("awake");
      O.footer(got.awake && got.awake.worked ? "Ya puedes salir de esta pantalla: sigo trabajando en segundo plano." : "");
    } catch (e) { /* the line is a help, never a stop */ }
  };
  ext.storage.onChanged.addListener((changes, area) => { if (area === "local" && changes.awake) showAwake(); });
  showAwake();
  const fail = async (text, reason, detail) => {
    await ext.storage.local.remove("job");
    const sent = await report({ ok: false, reason: reason || "error", ...(detail ? { detail: String(detail).slice(0, 700) } : {}) });
    O.status(text + (sent === "sent" ? " Se lo avisé a Voyage." : sent === "expired" ? " " + EXPIRED : ""), true);
    if (job.fromQueue) await nextInQueue(reason === "challenge", followups);
  };
  const flightOnlyQuote = request.mode === "quote" && !!(request.quote && request.quote.flightOnly);
  const expect = L.resultsPathPattern(request.mode, !!(request.quote && request.quote.hotelOnly), flightOnlyQuote);
  const onResults = () => new RegExp(expect).test(location.pathname);

  // A quotation (document 55): after the search, the walk to HotelDO's own «Generar cotización». `quoteStep` presses ONE button per page (a closed list, `VoyageLib.CLICKS`); the portal then loads the next page,
  // where this script runs again and continues from the job in storage. If the portal changes page without reloading, the loop below simply goes on in the same page.
  const QUOTE_MAX_STEPS = 12;
  const QUOTE_FAILS = {
    quote_hotel_not_found: "No encontré ese hotel en la lista del portal (cambió el orden o ya no está).",
    quote_room_not_found: "No encontré la tarifa de ese hotel para elegirla.",
    quote_flight_not_found: "No encontré ese vuelo entre las opciones del portal.",
    quote_fare_not_found: "No encontré en el portal la tarifa de ese vuelo que lleva el equipaje que pediste, así que no armé la cotización (saldría sin ese equipaje).",
    quote_fare_mismatch: "La tarifa que el portal tiene seleccionada para ese vuelo no es la del precio que te di, así que no armé la cotización.",
    quote_form_empty: "El formulario de cotización no trae tus datos de agente: llénalo tú y toca Generar.",
    quote_not_created: "Toqué Generar pero el portal no mostró la cotización. Revísala en «Mis cotizaciones» de HotelDO.",
    quote_stuck: "El portal no avanzó como esperaba.",
    no_results: "HotelDO no mostró lo que esperaba (sesión vencida o sin disponibilidad).",
  };
  const QUOTE_WORDS = { hotel: "Eligiendo el hotel…", rate: "Eligiendo la tarifa…", flight: "Eligiendo el vuelo…", fare: "Abriendo el formulario…", summary: "Abriendo el formulario…", quote: "Listo." };

  async function walkQuote() {
    for (;;) {
      const steps = (job.steps || 0) + 1;
      if (steps > QUOTE_MAX_STEPS) return fail("El recorrido de HotelDO dio demasiadas vueltas y lo detuve. Vuelve a tocar el enlace.", "quote_stuck");
      await save({ stage: "quote", stageAt: Date.now(), steps });
      const before = location.pathname;
      O.status("Armando la cotización en HotelDO…");
      let out;
      try {
        out = await P.quoteStep(request.quote, RESULTS_TIMEOUT_MS);
      } catch (e) {
        out = { ok: false, reason: "quote_stuck", hint: String(e).slice(0, 160) };
      }
      if (!out.ok) {
        if (out.reason === "challenge") {
          await report({ ok: false, reason: "challenge" });
          O.status("HotelDO pidió una verificación. Resuélvela aquí; el asistente no la toca. Después vuelve a tocar el enlace.", true);
          if (job.fromQueue) await nextInQueue(true);
          return;
        }
        return fail((QUOTE_FAILS[out.reason] || "No pude armar la cotización.") + (out.hint ? ` (${out.hint})` : ""), out.reason === "wrong_page" ? "wrong_page" : out.reason, out.hint);
      }
      if (out.step === "summary" || out.step === "fare") await save({ portalTotal: out.total });
      if (out.done) {
        const total = job.portalTotal;
        await ext.storage.local.remove("job");
        const sent = await report({ ok: true, quote_url: out.quote_url, total });
        if (job.fromQueue) { await nextInQueue(sent !== "sent"); return; }   // one of the three made ahead: nothing to show, the next one starts
        if (sent === "sent") await done("Listo: la cotización te llega por WhatsApp.");
        else O.quote({ url: out.quote_url, total, expected: request.quote.total, currency: request.quote.currency }, notSent(sent, "No pude mandarla a Voyage; copia el enlace de aquí."));
        return;
      }
      O.status(QUOTE_WORDS[out.step] || "Siguiendo…");
      const moved = await new Promise((resolve) => { const end = Date.now() + STAGE_LIMIT_MS; const tick = () => (location.pathname !== before ? resolve(true) : Date.now() > end ? resolve(false) : setTimeout(tick, 400)); tick(); });
      if (!moved) return fail("El portal no cambió de página después de elegir. Vuelve a tocar el enlace.", "quote_stuck");
    }
  }

  async function readResults() {
    if (flightOnlyQuote) {
      // The flight list is filtered the way the search that found the flight was (the same `query`), so the option is on the page; nothing of what is read is sent anywhere.
      O.status("Buscando ese vuelo en HotelDO…");
      const listed = await P.waitAndExtractFlights(RESULTS_TIMEOUT_MS, { expect, filters: request.query });
      if (!listed.ok) return fail("HotelDO no mostró los vuelos (sesión vencida, verificación o sin disponibilidad).", listed.reason === "challenge" ? "challenge" : listed.reason === "wrong_page" ? "wrong_page" : "no_results");
    }
    if (request.mode === "quote") return walkQuote();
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
    // The all-inclusive filter travels in the search's address and HotelDO applies it (checked live on 2026-10-31, phone layout, same address: 21 priced hotels, every one «All inclusive»). Gisela's phone read 21 hotels of
    // 2 and 3 stars, none with a plan: the unfiltered list. When the filter was asked for and fewer than half of the cards say «Todo Incluido», the search is made again once before the list is trusted.
    const wantsAllInclusive = (((request.query || {}).meal_plans) || []).includes("A");
    if ((request.mode === "hotels" || request.mode === "packages") && wantsAllInclusive && !job.filterRetried && out.hotels.length && out.hotels.filter((h) => /^Todo Incluido/.test(h.board || "")).length < out.hotels.length / 2) {
      await save({ filterRetried: true, stage: "new" });
      O.status("Reaplicando el filtro de todo incluido…");
      return startSearch();
    }
    if (request.mode === "packages" && !job.pickerTried) {
      const sortedHotels = out.hotels.slice().sort((a, b) => a.price_client - b.price_client);
      const pickerUrl = L.flightPickerUrl(location.href, uuid());
      if (pickerUrl && out.hotels.length) {
        await save({ stage: "picker", stageAt: Date.now(), pickerTried: true, partial: { hotels: sortedHotels, flight: out.flight || [], flight_debug: out.flight_debug, baseHotel: out.hotels[0].hotel_name } });   // the first card is the one the portal has selected
        O.status("Leyendo las opciones de vuelo del paquete…");
        location.assign(pickerUrl);
        return;
      }
    }
    await ext.storage.local.remove("job");
    if (request.mode === "flights" && request.faresFor) {
      const fares = await P.readFares(request.faresFor, RESULTS_TIMEOUT_MS);
      if (!fares.ok) {
        await fail("No pude leer las tarifas de ese vuelo en el portal: la lista cambió o ese vuelo no ofrece otras tarifas.", fares.reason);
        return;
      }
      const sentFares = await report({ ok: true, hotels: [], flight: [], fares: fares.fares });
      if (sentFares === "sent") await done("Listo: las tarifas te llegan por WhatsApp.");
      else O.fares({ request, fares: fares.fares }, notSent(sentFares, "No pude mandarlas a Voyage."));
      return;
    }
    if (request.mode === "flights") {
      await attachFares(out.flights, request.query);
      const sentFlights = await report({ ok: true, hotels: [], flight: [], flights: out.flights });
      if (sentFlights === "sent") { await done("Listo: los vuelos te llegan por WhatsApp."); await startQueue(); }
      else O.flights({ request, flights: out.flights }, notSent(sentFlights, "No pude mandarlos a Voyage."));
      return;
    }
    const hotels = out.hotels.slice().sort((a, b) => a.price_client - b.price_client);
    const sent = await report({ ok: true, hotels, flight: out.flight || [] });
    if (sent === "sent") {
      await done("Listo: las opciones te llegan por WhatsApp.");
      await startQueue();
    } else {
      O.results({
        request: { ...request, destinationShown: job.destinationShown || request.destination },
        url: location.pathname,
        hotels,
        flight: out.flight || [],
        flight_debug: out.flight_debug,
      }, notSent(sent, "No pude mandarlos a Voyage; puedes copiar el mensaje de aquí."));
    }
  }

  async function startSearch() {
    await save({ attempts: (job.attempts || 0) + 1 });
    if (job.resultsUrl) {   // a quotation made ahead: back to the list of the first search, as it was (same address and search id), no new search
      try {
        const target = new URL(job.resultsUrl);
        if (target.origin === location.origin && new RegExp(expect).test(target.pathname)) {
          await save({ stage: "searching", stageAt: Date.now(), destinationShown: request.destination });
          O.status("Abriendo la lista de la búsqueda…");
          location.assign(target.toString());
          return;
        }
      } catch (e) { /* not a usable address: the search is made the usual way */ }
    }
    O.status("Buscando el destino…");
    const destination = await P.resolveCity(request.destination, request.mode === "flights" || flightOnlyQuote ? "sbox-flights" : "sbox-hotels-facet");
    if (!destination.code) return fail(`El portal no reconoció el destino «${request.destination}». Detalle: ${destination.debug || ""}`, "error");
    let origin = null;
    if (request.mode === "packages" || request.mode === "flights" || (request.mode === "quote" && !request.quote.hotelOnly)) {
      origin = await P.resolveCity(request.origin, "sbox-flights");
      if (!origin.code) return fail(`El portal no reconoció la ciudad de salida «${request.origin}».`, "error");
      if (request.mode !== "flights" && !flightOnlyQuote && String(origin.code).startsWith("AIR_")) return fail("La ciudad de salida del enlace es un aeropuerto; pide uno nuevo con la ciudad.", "error");
    }
    const searchUrl = L.searchUrl(location.origin, request, destination, origin);
    if (!searchUrl) return fail("El portal no dio el código de aeropuerto de la salida o del destino. Pide el enlace con otra ciudad.", "error");
    await save({ stage: "searching", stageAt: Date.now(), destinationShown: destination.display || request.destination });
    O.status("Abriendo los resultados…");
    location.assign(searchUrl);
  }

  // A package: after the hotels, the flight picker (opened from the package's own address, nothing chosen there) is read for the alternative flights, with the package's TOTAL price
  // each. The hotels wait in storage meanwhile; if the picker cannot be read the hotels go alone, and the person is told.
  const onPicker = () => /^\/trip\/flight\//.test(location.pathname);
  const uuid = () => (globalThis.crypto && crypto.randomUUID ? crypto.randomUUID() : "xxxxxxxx-xxxx-4xxx-8xxx-xxxxxxxxxxxx".replace(/x/g, () => Math.floor(Math.random() * 16).toString(16)));

  async function finishPackage(flights, note) {
    const partial = job.partial;
    await ext.storage.local.remove("job");
    const payload = { ok: true, hotels: partial.hotels, flight: partial.flight };
    if (flights && flights.length) { payload.flight_options = flights; payload.base_hotel = partial.baseHotel; }
    const sent = await report(payload);
    if (sent === "sent") {
      await done("Listo: las opciones te llegan por WhatsApp." + (note ? " " + note : ""));
      await startQueue();
    } else {
      O.results({
        request: { ...request, destinationShown: job.destinationShown || request.destination },
        url: location.pathname, hotels: partial.hotels, flight: partial.flight, flight_debug: partial.flight_debug,
      }, [notSent(sent, "No pude mandarlos a Voyage; puedes copiar el mensaje de aquí."), note || ""].filter(Boolean).join(" "));
    }
  }

  // «Con equipaje de mano» (or documentado) always exists, at a price: the flights as the portal lists them have the luggage on the outbound only or not at all, and the way to have it on the whole trip is the
  // fare dialog of each flight (document 55, Edgar 2026-10-31). When the luggage was asked for, the cheapest FARE_CANDIDATES flights that do not already have it on every leg have their fares read there (the dialog is
  // opened and closed, nothing is selected or continued) and the server prices the cheapest fare that has it. HEURISTIC, not measured: six candidates (about 4 s each); what would replace it: how many flights the
  // three options of a search actually come from.
  const FARE_CANDIDATES = 8;   // read live on the phone: about 4 s each (the dialog opens in under 2 s and takes up to 2.5 s to close); the first ones are often flights from Toluca, which the airports rule then leaves out
  const LUGGAGE_NAME = { carry_on: "Equipaje de mano", checked: "Equipaje documentado" };
  async function attachFares(flights, query) {
    const kind = query && Array.isArray(query.baggage) ? query.baggage[0] : null;
    const name = LUGGAGE_NAME[kind];
    if (!name || !flights || !flights.length) return;
    const party = request.adults + (request.childAges || []).filter((age) => age >= 2).length;   // who pays a «per traveller» extra: the adults and the children (an infant under two does not have a seat)
    const wanting = flights.filter((o) => !o.legs.every((l) => (l.baggage || []).includes(name))).sort((a, b) => a.price_total - b.price_total).slice(0, FARE_CANDIDATES);
    for (let i = 0; i < wanting.length; i++) {
      const o = wanting[i];
      O.status(`Leyendo las tarifas con equipaje (${i + 1} de ${wanting.length})…`);
      let read = { ok: false };
      // One retry per flight after a pause: on Edgar's phone (2026-10-31, answer of 18:55) only the FIRST of ten flights got its fares, so the carry-on fares of the others were never seen. The page needs a moment to redraw the
      // list after the previous dialog is closed.
      for (let attempt = 0; attempt < 2 && !read.ok; attempt++) {
        if (attempt) await new Promise((r) => setTimeout(r, 1500));
        try {
          read = await P.readFares({ price_total: o.price_total, currency: o.currency, legs: o.legs.map((l) => ({ from: l.from, to: l.to, depart: l.depart, arrive: l.arrive })) }, 8000, true);
        } catch (e) {
          read = { ok: false };
        }
      }
      if (read.ok) o.fares = read.fares.items.map((f) => ({ extra: f.perPerson ? f.extra * party : f.extra, baggage: f.baggage }));
    }
  }

  async function readPicker() {
    O.status("Leyendo las opciones de vuelo…");
    let out;
    try {
      out = await P.waitAndExtractFlights(RESULTS_TIMEOUT_MS, { expect: "^/trip/flight/", filters: request.flightQuery });
    } catch (e) {
      out = { ok: false, reason: "exception", hint: String(e).slice(0, 160) };
    }
    if (!out.ok && out.reason === "no_results" && !job.pickerReloaded) {   // the picker showed no flights (Edgar's package of 20:35 and of 17:08, while the 18:55 one did read them): the portal loads it slowly or not at all, so once more
      await save({ pickerReloaded: true, stage: "picker", stageAt: Date.now() });
      O.status("Reintentando las opciones de vuelo…");
      location.reload();
      return;
    }
    if (!out.ok) {
      // Say what the picker looked like, in the diagnostic the person can copy (nothing of it travels to Voyage).
      const picker = { reason: out.reason, hint: out.hint || "", ...P.probeFlights() };
      job = { ...job, partial: { ...job.partial, flight_debug: { ...(job.partial.flight_debug || {}), picker } } };
      return finishPackage(null, `No pude leer las opciones de vuelo del paquete (${out.reason}): los hoteles van sin ellas.`);
    }
    const missing = out.filtering && out.filtering.missing.length ? ` El portal no ofrece: ${out.filtering.missing.join(", ")}.` : "";
    if (!job.partial.flight.length && out.selected) {   // the results page had no flight header to read: the picker's selected combination is the flight the hotels were priced with
      job = { ...job, partial: { ...job.partial, flight: out.selected.legs } };
    }
    await attachFares(out.flights, request.flightQuery);
    return finishPackage(out.flights, missing.trim());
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
  if (job.stage === "picker" && job.partial) {
    if (onPicker()) return readPicker();
    if (Date.now() - (job.stageAt || 0) < STAGE_LIMIT_MS) {
      O.status("Esperando las opciones de vuelo…");
      const end = Date.now() + STAGE_LIMIT_MS - (Date.now() - job.stageAt);
      const arrived = await new Promise((resolve) => { const tick = () => (onPicker() ? resolve(true) : Date.now() > end ? resolve(false) : setTimeout(tick, 400)); tick(); });
      if (arrived) return readPicker();
    }
    return finishPackage(null, "No pude abrir las opciones de vuelo del paquete: los hoteles van sin ellas.");
  }
  if (job.stage === "quote" && job.steps) return walkQuote();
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
