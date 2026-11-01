// Functions the side panel injects into the franchise's own HotelDO tab (chrome.scripting.executeScript).
// Each one is serialised and run in the page, so it must not reference anything outside itself.
//
// What this file does NOT do, on purpose: no mouse-move simulation, no randomised delays, no captcha handling.
// It reads what the portal serves to the agent's own logged-in browser; when the portal asks for a check, it stops and says so.
//
// Card layout (read from the live portal on 2026-10-28, agency mode on): "Desde" = base price, "Tu Comisión" = the agency's
// commission, "Final cliente" = base + commission, all for the whole stay and every traveller, taxes included.
(function (root) {
  // The same suggestions call the portal's own search box makes while someone types a destination.
  // Found: { code, iata, display }. Not found: { code: null, debug } with what the portal answered, so the agent can report it.
  async function resolveCity(hint, profile) {
    const device = /Mobi|Android/i.test(navigator.userAgent) ? "página de celular" : "página de escritorio";
    let debug = `${device}, ${location.hostname}`;
    try {
      const resp = await fetch(location.origin + "/suggestions?locale=es_MX&profile=" + profile + "&hint=" + encodeURIComponent(hint), { credentials: "include" });
      const body = await resp.text();
      debug += `; respuesta HTTP ${resp.status}, ${body.length} caracteres: ${body.replace(/\s+/g, " ").slice(0, 140)}`;
      const data = JSON.parse(body);
      const groups = data.items || data.groups || [];
      for (const g of groups) {
        for (const item of g.items || []) {
          const t = item.target || {};
          if (t.type === "CITY" || t.type === "DESTINATION" || t.type === "AIRPORT") {
            return { code: t.gid || t.id, iata: t.code || "", display: item.display };
          }
        }
      }
      for (const g of groups) {
        for (const item of g.items || []) {
          const t = item.target || {};
          const parents = t.parents || {};
          if (parents.city) return { code: parents.city, iata: t.code || "", display: item.display };
        }
      }
    } catch (e) {
      debug += `; error: ${String(e).slice(0, 120)}`;
    }
    return { code: null, debug };
  }

  // Waits for the result cards and reads them. Returns { ok, hotels, flight } or { ok: false, reason, hint, url } when the portal
  // showed no results (verification, expired session, no stock).
  //
  // Nothing here depends on timers firing on time: on a phone the extension's popup covers the page, and a page that is not on screen
  // can have its timers slowed or paused. The wait is a MutationObserver (the page's own DOM changes wake it), the settling pause is a
  // timer raced against a count of message-channel turns, and the list is not scrolled (the cards the portal renders on load are read).
  // options.expect: regex source the page's path must match (the tab may still show the previous search while the new page loads).
  // options.wantFlight: a package page, so also wait (briefly) for the flight header.
  async function waitAndExtract(timeoutMs, options) {
    const opts = options || {};
    const FLIGHT_WAIT_MS = opts.flightWaitMs || 15000; // the flight header can load well after the hotel cards
    const SELECTOR = root.VoyageLib.sel("hotelCard");
    const cards = () => document.querySelectorAll(SELECTOR);
    const challenged = () => /captcha-delivery\.com/.test(location.href) || !!document.querySelector(root.VoyageLib.sel("captcha"));
    const priced = () => Array.from(cards()).some((c) => ((c.querySelector(".main-value, .tertiary-price") || {}).textContent || "").trim());
    const stage = (name) => { root.__voyageStage = { name, at: Date.now() }; };
    const turn = () => new Promise((resolve) => { const ch = new MessageChannel(); ch.port1.onmessage = () => { ch.port1.close(); resolve(); }; ch.port2.postMessage(0); });
    const turns = async (n) => { for (let i = 0; i < n; i++) await turn(); };

    if (opts.expect && !new RegExp(opts.expect).test(location.pathname)) {
      return { ok: false, reason: "wrong_page", hint: "", url: location.pathname.slice(0, 80) };
    }
    stage("waiting-for-cards");
    await new Promise((resolve) => {
      if ((priced() && cards().length) || challenged()) return resolve();
      const done = () => { observer.disconnect(); clearTimeout(timer); resolve(); };
      const observer = new MutationObserver(() => { if ((priced() && cards().length) || challenged()) done(); });
      observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true });
      const timer = setTimeout(done, timeoutMs);
    });
    if (challenged()) return { ok: false, reason: "challenge", hint: "", url: location.href };
    if (cards().length === 0) {
      return { ok: false, reason: "no_results", hint: (document.body.innerText || "").replace(/\s+/g, " ").slice(0, 160), url: location.href };
    }

    // Let the portal finish painting the rest of the first batch: a short timer, or a bounded number of turns if timers are held back.
    stage("settling");
    await Promise.race([new Promise((r) => setTimeout(r, 700)), turns(4000)]);
    if (opts.wantFlight && !document.querySelector(".route img.airline-icon")) {
      stage("waiting-for-flight");
      await new Promise((resolve) => {
        const done = () => { observer.disconnect(); clearTimeout(timer); resolve(); };
        const observer = new MutationObserver(() => { if (document.querySelector(".route img.airline-icon")) done(); });
        observer.observe(document.documentElement, { childList: true, subtree: true });
        const timer = setTimeout(done, FLIGHT_WAIT_MS);
      });
    }
    stage("reading-cards");

    const num = (el) => {
      const v = el ? parseFloat((el.textContent || "").replace(/[^\d.]/g, "")) : NaN;
      return Number.isFinite(v) ? v : 0;
    };
    const text = (el) => (el ? (el.textContent || "").trim() : "");
    const hotels = [];
    const seen = new Set();
    cards().forEach((card) => {
      const name = text(card.querySelector("h2.accommodation-name, [class*=accommodation-name]"));
      if (!name || seen.has(name)) return;
      seen.add(name);

      let clientPrice = num(card.querySelector(".main-value"));
      if (!clientPrice) {
        // Older layout, kept as a fallback: one "Final … MXN$ n" line.
        const legacy = /(?:MXN|USD)[\s$]*(\d[\d,.]*)/.exec(text(card.querySelector(".tertiary-price, [class*=tertiary-price]")));
        clientPrice = legacy ? parseFloat(legacy[1].replace(/,/g, "")) || 0 : 0;
      }
      if (!clientPrice) return;
      const currency = (/(MXN|USD)/.exec(card.innerText || "") || [, "MXN"])[1];

      const firstMessage = text(card.querySelector(".first-message"));
      const nights = /(\d+)\s*noche/.exec(firstMessage);
      const people = /(\d+)\s*persona/.exec(firstMessage);

      const tag = text(card.querySelector(".primary-tag-text"));
      const mealEl = card.querySelector("[class*=mealplan], [class*=meal]");
      const meal = (text(mealEl) + " " + tag).toLowerCase();
      let board = "";
      if (/optional all inclusive|all inclusive opcional/i.test(name)) board = "Todo Incluido (opcional)";
      else if (meal.includes("all inclusive") || meal.includes("todo incluido")) board = "Todo Incluido";
      else if (meal.includes("desayuno") || meal.includes("breakfast")) board = "Desayuno";
      else if (meal.includes("media pension") || meal.includes("half board")) board = "Media Pension";
      else if (meal.includes("pension completa") || meal.includes("full board")) board = "Pension Completa";
      else board = text(mealEl);

      // The card's carousel already carries the hotel's pictures (read on the live portal, 2026-10-31: about 14 per card, as `media.staticontent.com/media/pictures/<id>/<w>x<h>`): only their ids are kept, the
      // first five in the carousel's order (the main one first); the server builds the address of the size it sends.
      const photos = [];
      for (const m of (card.outerHTML || "").matchAll(/media\.staticontent\.com\/media\/pictures\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\//g)) {
        if (!photos.includes(m[1])) photos.push(m[1]);
        if (photos.length === 5) break;
      }

      hotels.push({
        photos,
        hotel_name: name,
        stars: card.querySelectorAll("i.eva-3-icon-star-filled, [class*=icon-star-filled]").length,
        rating: text(card.querySelector(".rating-text, [class*=rating-text]")),
        board,
        price_client: clientPrice,
        price_base: num(card.querySelector(".base-price-value")),
        commission_amount: num(card.querySelector(".revenue-value")),
        price_currency: currency,
        nights: nights ? parseInt(nights[1], 10) : 0,
        people: people ? parseInt(people[1], 10) : 0,
        // Hotel-only cards quote the whole stay ("5 noches, 2 personas"); package cards quote "Precio final por persona".
        price_basis: /por persona/i.test(firstMessage) ? "per_person" : "stay_total",
        product: text(card.querySelector(".product-message")),
        taxes_included: /impuestos/i.test(text(card.querySelector(".tax-message"))) && /incluy|incluid/i.test(text(card.querySelector(".tax-message"))),
        // «Reserva flexible» (what the card says once the portal's free-cancellation filter is on) and «Cancelación gratis» are about the price on the card. «Opciones con cancelación gratis» (a search without the filter)
        // only says the hotel HAS such rates: the price on the card is its cheapest rate, which may not allow cancelling (Hotel Club del Sol Acapulco, 2026-11-01: card 9,671 «Opciones con cancelación gratis»,
        // that rate «No puedes cancelar», the free-cancellation rate 10,388).
        free_cancellation: Array.from(card.querySelectorAll(".list-item-text")).map(text).some((t) => /cancelaci[oó]n gratis|reserva flexible/i.test(t) && !/^opciones con/i.test(t)),
        discount: text(card.querySelector(".label-text")),
        sponsored: !!card.querySelector(".sponsored-label"),
        zone: text(card.querySelector("[class*=location], [class*=address]")),
      });
    });
    // Package pages show the flight of the selected combination in a header block: one ".route" row per leg
    // ("MEX 21:00 Directo CUN 00:32 +1", airline name in the logo's alt text) and three luggage lines per leg.
    stage("reading-flight");
    const legs = [];
    document.querySelectorAll(".route").forEach((row) => {
      const icon = row.querySelector("img.airline-icon");
      // The rendered text first ("MEX 21:00 Directo CUN 00:32 +1"); if the layout runs the pieces together, the leaves joined by spaces.
      const pattern = /([A-Z]{3})\s+(\d{2}:\d{2})\s+(.*?)\s*([A-Z]{3})\s+(\d{2}:\d{2})(?:\s*\+\s*(\d))?/;
      const m = pattern.exec((row.innerText || "").replace(/\s+/g, " ").trim())
        || pattern.exec(Array.from(row.querySelectorAll("*")).filter((e) => !e.children.length).map(text).filter(Boolean).join(" "));
      if (!icon || !m) return;
      const key = m.slice(1, 7).join("|") + icon.alt;
      if (legs.some((l) => l.key === key)) return;
      legs.push({ key, airline: icon.alt || "", from: m[1], depart: m[2], stops: m[3], to: m[4], arrive: m[5], days_later: m[6] ? parseInt(m[6], 10) : 0 });
    });
    const luggage = Array.from(document.querySelectorAll(".luggage-item-title")).map(text).filter(Boolean);
    const perLeg = legs.length && luggage.length % legs.length === 0 ? luggage.length / legs.length : 0;
    legs.forEach((leg, i) => {
      delete leg.key;
      leg.baggage = perLeg ? luggage.slice(i * perLeg, (i + 1) * perLeg) : [];
    });
    stage("done");
    const result = { ok: true, hotels, flight: legs };
    if (opts.wantFlight && !legs.length) {
      // A package page without a readable flight: say what is there, so the layout can be learned from the diagnostic.
      result.flight_debug = {
        routes: document.querySelectorAll(".route").length,
        airline_icons: document.querySelectorAll("img.airline-icon").length,
        luggage: document.querySelectorAll(".luggage-item-title").length,
        direct_labels: Array.from(document.querySelectorAll("*")).filter((e) => !e.children.length && /^Directo$/i.test(text(e))).length,
        path: location.pathname.slice(0, 60),
      };
    }
    return result;
  }

  // One flight option of the flight page (also the package picker): its price and legs, from the selected row of each direction.
  function readFlightCluster(cluster) {
    const text = (el) => (el ? (el.textContent || "").trim() : "");
    const price = /(MXN|USD)\$?\s*([\d,.]+)/.exec(text(cluster.querySelector('[data-sfa-id="total-desglose-desktop"]') || cluster.querySelector(root.VoyageLib.sel("flightTotal"))));
    if (!price) return null;
    const legs = [];
    const ROW = /(\d{2}:\d{2})\s+(Directo|\d+\s+Escalas?)\s+(\d{2}:\d{2})(?:\s*\+\s*(\d))?/i;
    cluster.querySelectorAll(".sub-cluster").forEach((sub) => {
      // The rendered text first (the page upper-cases the label «IDA», which would pass for an airport code, so it is dropped); if the layout hides part of it (a narrow window), the text content.
      const clean = (t) => (t || "").replace(/\s+/g, " ").trim().replace(/^(IDA|REGRESO)\b/i, " ").trim();
      let body = clean(sub.innerText);
      let row = ROW.exec(body);   // the first row: the selected alternative
      if (!row) {   // the text nodes joined by spaces (the text content alone glues neighbouring elements together: «CUNAeroméxico»)
        const parts = [];
        for (const walker = document.createTreeWalker(sub, NodeFilter.SHOW_TEXT); walker.nextNode();) parts.push(walker.currentNode.nodeValue);
        body = clean(parts.join(" "));
        row = ROW.exec(body);
      }
      const airports = (body.match(/\b[A-Z]{3}\b/g) || []).slice(0, 2);
      if (!row) {
        // The narrow («phone») layout writes a row as «NLU 13:30 Directo CUN 16:56 Duración: 2 h 26 m»: the arrival airport sits between the stops and the arrival time (seen at 560 px on the real
        // portal). So: the first two times, the first stops label anywhere, and «+1» only when it follows the arrival time.
        const times = body.match(/\b\d{2}:\d{2}\b/g) || [];
        const stopsLabel = /\b(Directo|\d+\s+Escalas?)\b/i.exec(body);
        if (times.length >= 2 && stopsLabel) {
          const arrivalAt = body.indexOf(times[1], body.indexOf(times[0]) + 5);
          const plus = /^\s*\+\s*(\d)/.exec(body.slice(arrivalAt + 5));
          row = [null, times[0], stopsLabel[1], times[1], plus ? plus[1] : undefined];
        }
      }
      if (airports.length < 2 || !row) return;
      const icons = Array.from(sub.querySelectorAll(".baggage-icon")).slice(0, 3).map((i) => i.className || "");
      const has = (kind) => icons.some((c) => c.split(/\s+/).includes(kind + "-image") && c.includes("INCLUDED") && !c.includes("NOT"));   // by class token: "handbag-image" also contains "bag-image"
      // No icons in the narrow layout: the same facts as sentences («Incluye una mochila o bolsa», «No incluye equipaje de mano»…).
      const said = (re) => icons.length === 0 && re.test(body);
      const baggage = [has("backpack") || said(/(?<!No )incluye una mochila/i) ? "Mochila" : "", has("handbag") || said(/(?<!No )incluye equipaje de mano/i) ? "Equipaje de mano" : "", has("bag") || said(/(?<!No )incluye equipaje para documentar/i) ? "Equipaje documentado" : ""].filter(Boolean);
      legs.push({
        airline: text(sub.querySelector('[data-sfa-id="airline-container"]')), from: airports[0], to: airports[1], depart: row[1], arrive: row[3],
        stops: row[2], days_later: row[4] ? parseInt(row[4], 10) : 0, baggage: baggage.length ? baggage : ["Solo mochila"],
      });
    });
    return legs.length ? { price_total: parseFloat(price[2].replace(/,/g, "")), currency: price[1], legs } : null;
  }

  // The fares of ONE flight option (read from the live portal on 2026-10-28): the option's «Ver opciones» link opens the dialog «Selecciona tu tarifa», a carousel of
  // `.cards-wrapper upselling-card` that shows three cards at a time and moves one card per click on the last `.eva-3-nav-slider`. Each card: its name, «Cabina X», «+ MXN$ n»
  // per traveller over the fare the flight was listed with (0 for the selected one) and three luggage icons whose class says INCLUDED or NOT_INCLUDED.
  // `target` is the option as the server remembers it (price and legs): it is how the page's option is told apart. Nothing is selected or continued: the dialog is only read.
  // What opens a flight's fare dialog: «Ver opciones» (an <a>) on the desktop; on the phone (read with Chrome's device mode on 2026-10-31) the same row, «Agrega equipaje cambiando de categoría», has a
  // «Ver más» that is a span button (`.eva-3-btn -link`), and its dialog is the same «Selecciona tu tarifa». A «Ver más» outside that row is not it.
  function findFareOpener(cluster) {
    const t = (e) => (e.innerText || e.textContent || "").replace(/\s+/g, " ").trim();
    return Array.from(cluster.querySelectorAll("a, .eva-3-btn")).find((e) => !e.closest("buy-button") && (/^ver opciones$/i.test(t(e)) || (/^ver m[aá]s$/i.test(t(e)) && /equipaje/i.test(t(e.closest(".middle-text") || {}))))) || null;
  }

  async function readFares(target, timeoutMs, closeAfter) {
    const CLUSTER = root.VoyageLib.sel("flightCard");   // every kind: «COMMON», «SELECTED» and «VIRTUAL_INTERLINING_2OW» (two one-way flights of different airlines: the combinations that most often have to be priced with another fare)
    const stage = (name) => { root.__voyageStage = { name, at: Date.now() }; };
    const cardsOf = () => Array.from(document.querySelectorAll(root.VoyageLib.sel("fareCard")));
    const waitFor = (test) => new Promise((resolve) => {
      if (test()) return resolve(true);
      const done = (ok) => { observer.disconnect(); clearTimeout(timer); resolve(ok); };
      const observer = new MutationObserver(() => { if (test()) done(true); });
      const timer = setTimeout(() => done(test()), timeoutMs);
      observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true });
    });
    const same = (o) => Math.round(o.price_total) === Math.round(target.price_total) && o.legs.length === target.legs.length
      && o.legs.every((l, i) => l.from === target.legs[i].from && l.to === target.legs[i].to && l.depart === target.legs[i].depart && l.arrive === target.legs[i].arrive);
    // The dialog is a route of the page on the phone (its address gets «#upselling»): its cross does not close it for a script (the whole mouse sequence on it did nothing, 2026-10-31), going back in the history
    // does. A dialog left open made the next flight's read take the PREVIOUS flight's fares at once (the cards were still there), or find nothing: only the first flight of Edgar's search got fares.
    const dialogOpen = () => cardsOf().length > 0;
    const waitUntil = async (test, ms) => { const end = Date.now() + ms; while (Date.now() < end) { if (test()) return true; await new Promise((r) => setTimeout(r, 150)); } return test(); };
    const closeDialog = async () => {
      if (!dialogOpen()) return true;
      const cross = document.querySelector(root.VoyageLib.sel("dialogClose"));
      if (cross) (cross.closest("label, button, a") || cross).click();   // the desktop's cross closes it
      if (await waitUntil(() => !dialogOpen(), 1200)) return true;
      for (let k = 0; k < 4 && dialogOpen() && /upselling/.test(location.hash); k++) {   // the phone's: one step back per dialog opened (only when the address says it is a route: going back from anywhere else would leave the page)
        history.back();
        await waitUntil(() => !dialogOpen(), 2500);
      }
      return !dialogOpen();
    };
    await closeDialog();
    stage("finding-the-flight");
    const cluster = Array.from(document.querySelectorAll(CLUSTER)).find((c) => { const o = readFlightCluster(c); return !!o && same(o); });
    const link = cluster && findFareOpener(cluster);
    if (!link) return { ok: false, reason: "fare_option_not_found" };
    stage("opening-the-fares");
    link.click();
    if (!(await waitFor(() => cardsOf().length > 0))) return { ok: false, reason: "fare_option_not_found" };
    const readCard = (card) => {
      const t = (card.innerText || "").replace(/\s+/g, " ").trim();
      const extra = /\+\s*(MXN|USD)\$?\s*([\d,.]+)/i.exec(t);
      const included = (kind) => Array.from(card.querySelectorAll(`[class*="icon-${kind}"]`)).some((i) => { const c = (i.getAttribute("class") || "").split(/\s+/); return c.includes("INCLUDED") && !c.includes("NOT_INCLUDED"); });
      return {
        name: t.split(/\s+Cabina\b/i)[0].trim().slice(0, 40), cabin: ((/Cabina\s+(.+?)\s+\+/i.exec(t) || [])[1] || "").trim().slice(0, 40),
        extra: extra ? parseFloat(extra[2].replace(/,/g, "")) : 0, currency: extra ? extra[1] : target.currency,
        baggage: [included("backpack") && "Mochila", included("handbag") && "Equipaje de mano", included("suitcase") && "Equipaje documentado"].filter(Boolean),
        selected: !!card.querySelector(root.VoyageLib.sel("fareSelected")),
        perPerson: /por persona/i.test(t),   // «Por persona» (a flight-only search) or «Adicional por 3 personas» (a package): the extra is for one traveller or for the whole party
      };
    };
    stage("reading-the-fares");
    const items = [];
    // A fare is told apart by its name, its extra and its luggage, not by its name alone: in a PACKAGE's dialog every fare card is called «Standard» (read on 2026-10-31: +0, +2,757 and +7,002), and deduplicating by
    // name kept only the first, so the fare with the carry-on was never seen and «con equipaje de mano» was answered «ningún vuelo cumple».
    const sameFare = (a, b) => a.name === b.name && a.extra === b.extra && a.baggage.join("+") === b.baggage.join("+");
    const take = () => cardsOf().forEach((c) => { const item = readCard(c); if (item.name && !items.some((x) => sameFare(x, item))) items.push(item); });
    take();
    const navs = document.querySelectorAll(root.VoyageLib.sel("fareNav"));
    const next = navs[navs.length - 1];
    for (let i = 0; next && i < 14; i++) {
      const before = items.length;
      const names = cardsOf().map((c) => c.innerText.slice(0, 30)).join("|");
      next.click();
      await waitFor(() => cardsOf().map((c) => c.innerText.slice(0, 30)).join("|") !== names);
      take();
      if (items.length === before) break;
    }
    if (closeAfter) await closeDialog();   // reading several flights one after another: each is closed before the next is opened
    stage("done");
    if (!items.length) return { ok: false, reason: "fare_option_not_found" };
    return { ok: true, fares: { base_total: target.price_total, currency: target.currency, items: items.map(({ currency, ...rest }) => rest) } };
  }

  // Ticks the flight page's sidebar the way a person would (click on the checkbox); the page then asks the portal again and re-draws the list. `query` is what a flight link carries
  // (see `cleanFlightQuery`). A box that is not there is reported, not guessed: the server checks the stops, the airline and the airport again on what arrives.
  // After each click it waits for the page's own re-draw (a DOM change; a timer only as a cap) and lets it settle.
  async function applyFlightFilters(query) {
    const norm = (s) => (s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
    const boxes = (name) => Array.from(document.querySelectorAll(`input[name="inline-filters-${name}"]`)).filter((i) => i.value !== "NA" && i.value !== "true");
    const labelOf = (i) => norm(((i.closest("label") || i.parentElement || {}).textContent) || "");
    const wants = [];
    (query.stops || []).forEach((v) => wants.push(["stops", (i) => i.value === v, v]));
    (query.baggage || []).forEach((v) => wants.push(["baggage", (i) => i.value === v, v]));
    (query.outboundAirports || []).forEach((v) => wants.push(["outboundAirports", (i) => i.value === v, v]));
    (query.airlines || []).forEach((v) => wants.push(["airlines", (i) => { const l = labelOf(i); const w = norm(v); return !!l && !!w && (l === w || l.includes(w) || w.includes(l)); }, v]));
    const turn = () => new Promise((resolve) => { const ch = new MessageChannel(); ch.port1.onmessage = () => { ch.port1.close(); resolve(); }; ch.port2.postMessage(0); });
    const turns = async (n) => { for (let i = 0; i < n; i++) await turn(); };
    // The portal answers a click with a loader that stays until the list is redrawn (measured on the live portal on 2026-10-29: the loader shows within 250 ms and the list is redrawn about 10 s later; the only DOM
    // changes in between are the box itself and the loader). Resuming at the FIRST change read the old, unfiltered list: «solo equipaje de mano» came back with backpack-only options. So: wait for the loader to
    // show and then to go; a click that makes no request shows none and the wait ends soon. The cap is only a safety.
    const loaderUp = () => !!document.querySelector(root.VoyageLib.sel("loader"));
    const redrawn = () => new Promise((resolve) => {
      let sawLoader = loaderUp();
      const finish = () => { observer.disconnect(); clearTimeout(cap); clearTimeout(noLoader); resolve(); };
      const check = () => { if (loaderUp()) { sawLoader = true; clearTimeout(noLoader); } else if (sawLoader) finish(); };
      const observer = new MutationObserver(check);
      const cap = setTimeout(finish, 40000);
      const noLoader = setTimeout(() => { if (!sawLoader) finish(); }, 1500);
      observer.observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true });
    });
    const applied = [];
    const missing = [];
    for (const [name, test, label] of wants) {
      const box = boxes(name).find(test);
      if (!box) { missing.push(label); continue; }
      if (!box.checked) {
        const changed = redrawn();
        box.click();
        await changed;
        await Promise.race([new Promise((r) => setTimeout(r, 700)), turns(4000)]);
      }
      applied.push(label);
    }
    return { applied, missing };
  }

  // The flight-only results page (read from the live portal on 2026-10-28): one ".cluster-container.COMMON" per option, one ".sub-cluster" per direction
  // ("IDA" / "REGRESO", the airports, then one row per alternative time of that airline: the first row is the one the portal has selected), the final price
  // for the whole party in [data-sfa-id="total-desglose-desktop"] ("Precio finalMXN$6,687") and three luggage icons per row.
  // Same rules as waitAndExtract: nothing depends on timers, the portal's own render wakes the observer.
  async function waitAndExtractFlights(timeoutMs, options) {
    const opts = options || {};
    const CLUSTER = root.VoyageLib.sel("flightCard");   // «COMMON» are most of them; the package picker also has «SELECTED» (the combination the portal chose) and «VIRTUAL_INTERLINING_2OW» (two one-way flights of different airlines)
    const challenged = () => /captcha-delivery\.com/.test(location.href) || !!document.querySelector(root.VoyageLib.sel("captcha"));
    const priced = () => Array.from(document.querySelectorAll(CLUSTER)).some((c) => /(MXN|USD)\$?\s*\d/.test(((c.querySelector(root.VoyageLib.sel("flightTotal")) || {}).textContent || "")));
    const stage = (name) => { root.__voyageStage = { name, at: Date.now() }; };
    const turn = () => new Promise((resolve) => { const ch = new MessageChannel(); ch.port1.onmessage = () => { ch.port1.close(); resolve(); }; ch.port2.postMessage(0); });
    const turns = async (n) => { for (let i = 0; i < n; i++) await turn(); };
    if (opts.expect && !new RegExp(opts.expect).test(location.pathname)) {
      return { ok: false, reason: "wrong_page", hint: "", url: location.pathname.slice(0, 80) };
    }
    stage("waiting-for-flights");
    await new Promise((resolve) => {
      if (priced() || challenged()) return resolve();
      const done = () => { observer.disconnect(); clearTimeout(timer); resolve(); };
      const observer = new MutationObserver(() => { if (priced() || challenged()) done(); });
      observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true });
      const timer = setTimeout(done, timeoutMs);
    });
    if (challenged()) return { ok: false, reason: "challenge", hint: "", url: location.href };
    if (!document.querySelectorAll(CLUSTER).length) {
      return { ok: false, reason: "no_results", hint: (document.body.innerText || "").replace(/\s+/g, " ").slice(0, 160), url: location.href };
    }
    stage("settling");
    await Promise.race([new Promise((r) => setTimeout(r, 700)), turns(4000)]);
    let filtering = { applied: [], missing: [] };
    if (opts.filters && Object.keys(opts.filters).length) {
      stage("filtering-flights");
      filtering = await applyFlightFilters(opts.filters);
      await Promise.race([new Promise((r) => setTimeout(r, 700)), turns(4000)]);
    }
    stage("reading-flights");
    const flights = [];
    const seen = new Set();
    let selected = null;
    document.querySelectorAll(CLUSTER).forEach((cluster) => {
      const option = readFlightCluster(cluster);
      if (!option) return;
      if (!selected && /\bSELECTED\b/.test(cluster.className || "")) selected = option;
      const key = option.price_total + "|" + option.legs.map((l) => [l.from, l.depart, l.to, l.arrive].join("")).join("/");   // the selected combination also appears as a «COMMON» one
      if (seen.has(key)) return;
      seen.add(key);
      flights.push(option);
    });
    stage("done");
    if (!flights.length) return { ok: false, reason: "no_results", hint: "hay tarjetas de vuelo pero no pude leerlas", url: location.href };
    return { ok: true, hotels: [], flight: [], flights: flights.slice(0, 10), selected, filtering };
  }

  // What a flight page (or the package's flight picker) looks like right now: counts and a few words, to explain a read that found no options. No cookies, no values of the address.
  function probeFlights() {
    const count = (selector) => document.querySelectorAll(selector).length;
    return {
      path: location.pathname.slice(0, 40),
      readyState: document.readyState,
      clusters: count(root.VoyageLib.sel("flightCard")),
      clustersCommon: count(".cluster-container.COMMON"),
      prices: count('[data-sfa-id="total-desglose-desktop"]'),
      subClusters: count(".sub-cluster"),
      filterBoxes: count('input[name^="inline-filters-"]'),
      stopsBoxChecked: Array.from(document.querySelectorAll('input[name="inline-filters-stops"]')).filter((i) => i.checked).map((i) => i.value),
      skeletons: count('[class*="skeleton"], [class*="loading"]'),
      text: (document.body ? document.body.innerText || "" : "").replace(/\s+/g, " ").slice(0, 160),
      sample: (() => {   // the first leg as this browser's layout renders it (why a read can fail at one width and not at another)
        const sub = document.querySelector(".cluster-container .sub-cluster");
        return sub ? { inner: (sub.innerText || "").replace(/\s+/g, " ").slice(0, 220), width: innerWidth } : { width: innerWidth };
      })(),
    };
  }

  // What the page looks like right now: used to explain a read that did not finish.
  function probe() {
    return {
      path: location.pathname.slice(0, 80),
      stage: root.__voyageStage ? `${root.__voyageStage.name} hace ${Math.round((Date.now() - root.__voyageStage.at) / 1000)} s` : "sin empezar",
      readyState: document.readyState,
      cards: document.querySelectorAll(root.VoyageLib.sel("hotelCard")).length,
      width: window.innerWidth,
      mobileUA: /Mobi|Android/i.test(navigator.userAgent),
      text: (document.body ? document.body.innerText || "" : "").replace(/\s+/g, " ").slice(0, 140),
    };
  }

  // ---- HotelDO's own quotation (document 55). ONE step per page: each page the walk reaches calls `quoteStep`, which presses the single button that moves it on (the allow-list is `VoyageLib.CLICKS`:
  // a label is pressed only on the page it belongs to) and says what it did; the portal loads the next page and the content script runs again there. Nothing is typed anywhere: the form's fields
  // come filled with the agent's own data, and when they do not, the walk stops and says so.
  // Read from the live portal on 2026-10-29 (the steps up to the trip summary; «Comprar», the form and «Generar» are from earlier readings of the agent's own checkout and are NOT yet run end to end).
  // What the page in front of the walk looks like, in one line: where it is, how wide, and the labels of the buttons and links a person can see. A failure carries it (Edgar, 2026-10-31: the walk was built on the
  // desktop layout, and the phone's pages were never seen), so every step that stops says what the phone showed there, and the labels it was waiting for can be compared with the ones that are.
  function pageSnapshot() {
    const visible = (e) => !!(e.offsetWidth || e.offsetHeight);
    const labels = [];
    document.querySelectorAll("button, a, [role=button]").forEach((e) => {
      const t = (e.innerText || e.textContent || "").replace(/\s+/g, " ").trim().slice(0, 26);
      if (t && visible(e) && !labels.includes(t)) labels.push(t);
    });
    return `${location.pathname.slice(0, 44)} · ancho ${window.innerWidth} · ${/Mobi|Android/i.test(navigator.userAgent) ? "móvil" : "escritorio"} · botones: ${labels.slice(0, 18).join(" | ")}`;
  }

  async function quoteStep(quote, timeoutMs) {
    const out = await quoteStepInner(quote, timeoutMs);
    if (out && out.ok === false) out.hint = [out.hint, pageSnapshot()].filter(Boolean).join(" ‖ ");   // every stop says what the page showed
    return out;
  }

  async function quoteStepInner(quote, timeoutMs) {
    const L = root.VoyageLib;
    const limit = timeoutMs || 30000;
    let path = location.pathname;
    const visible = (e) => !!(e.offsetWidth || e.offsetHeight);
    const text = (e) => (e.innerText || e.textContent || "").replace(/\s+/g, " ").trim();
    const until = async (test, ms) => {   // the first truthy answer of `test` (it may be async), or null when the time is up
      const end = Date.now() + (ms || limit);
      for (;;) {
        const v = await test();
        if (v) return v;
        if (Date.now() > end) return null;
        await new Promise((r) => setTimeout(r, 250));
      }
    };
    const challenged = () => /captcha-delivery\.com/.test(location.href) || !!document.querySelector(root.VoyageLib.sel("captcha"));
    const stage = (name) => { root.__voyageStage = { name, at: Date.now() }; };
    const press = (el, label) => {
      if (!L.clickAllowed(label, location.pathname)) throw new Error(`pressing «${label}» is not allowed on ${location.pathname.slice(0, 40)}`);
      el.click();
    };
    const buttonsLabeled = (label, scope) => Array.from((scope || document).querySelectorAll("button, a")).filter((e) => visible(e) && text(e) === label);
    if (challenged()) return { ok: false, reason: "challenge" };

    // «/checkout/<id>» alone is the page the portal passes through before it settles on the form («/form» on the desktop, «/step/pivot» on the phone): the walk reached it right after the insurance step and said
    // «wrong_page» (Edgar's job 46, 2026-10-31, while two other tries of the same search got through by luck of timing). It waits for the form's address, as it waits for the list after a search.
    if (/^\/checkout\/[A-Za-z0-9]+\/?$/.test(path)) {
      stage("quote-checkout-loading");
      if (!(await until(() => /^\/checkout\/[A-Za-z0-9]+\/(form|step\/pivot)$/.test(location.pathname), 25000))) return { ok: false, reason: "quote_stuck" };
      path = location.pathname;
    }

    if (/^\/shop\/flights\/results\//.test(path)) {
      // A flight-only quotation: the option is told apart by its airports, times and price; «Ver opciones» opens its fares dialog, where the fare that comes SELECTED is the one the listed price is for (the one Voyage
      // said), and «Continuar» opens the checkout form. Any other selected fare, or a total that is not the one said, stops the walk: nothing is guessed.
      stage("quote-flight");
      const clusters = () => Array.from(document.querySelectorAll(root.VoyageLib.sel("flightCard")));
      if (!(await until(() => clusters().some((c) => /(MXN|USD)\$?\s*\d/.test(text(c.querySelector(root.VoyageLib.sel("flightTotal")) || {})))))) return { ok: false, reason: "no_results" };
      await new Promise((r) => setTimeout(r, 700));
      const options = clusters().map((c) => ({ cluster: c, option: readFlightCluster(c) })).filter((x) => x.option && L.totalsAgree(x.option.price_total, quote.total));
      const wanted = L.pickFlight(options.map((x) => x.option), quote.legs);
      const found = wanted && options.find((x) => x.option === wanted);
      const open = found && findFareOpener(found.cluster);
      if (!open) return { ok: false, reason: "quote_flight_not_found" };
      press(open, "Ver opciones");
      stage("quote-fare");
      const cards = () => Array.from(document.querySelectorAll(root.VoyageLib.sel("fareCard")));
      if (!(await until(() => cards().length))) return { ok: false, reason: "quote_stuck" };
      const selected = cards().filter((c) => c.querySelector(root.VoyageLib.sel("fareSelected")));
      const extra = selected.length === 1 ? /\+\s*(?:MXN|USD)\$?\s*([\d,.]+)/i.exec(text(selected[0])) : null;
      const dialogTotal = (() => { const m = /Precio final del vuelo para \d+ personas?\s*(?:MXN|USD)\$?\s*([\d,]+)/i.exec(text(document.body)); return m ? parseInt(m[1].replace(/,/g, ""), 10) : 0; })();
      if (!extra || parseFloat(extra[1].replace(/,/g, "")) !== 0 || !L.totalsAgree(dialogTotal, quote.total)) return { ok: false, reason: "quote_fare_mismatch" };
      const next = buttonsLabeled("Continuar");
      if (next.length !== 1) return { ok: false, reason: "quote_stuck" };   // more than one: the page is not the one that was read
      press(next[0], "Continuar");
      return { ok: true, step: "fare", total: dialogTotal };
    }

    if (/^\/(trip\/)?accommodations\/results\//.test(path)) {
      stage("quote-hotel");
      const cards = () => Array.from(document.querySelectorAll(root.VoyageLib.sel("hotelCard")));
      if (!(await until(() => cards().some((c) => (c.querySelector(".main-value, .tertiary-price") || {}).textContent)))) return { ok: false, reason: "no_results" };
      await new Promise((r) => setTimeout(r, 700));
      // The list may load only some of its cards at first (on a phone, 2026-10-30: «No encontré ese hotel» for the 21st of a price-sorted list, which a desktop shows whole). Like a person, scroll down until the hotel
      // is there or the list stops growing (two rounds without a new card); what was seen goes in the failure, so the cause is read from it next time.
      const find = () => cards().find((c) => L.sameHotel(text(c.querySelector("[class*=accommodation-name]") || {}), quote.hotel));
      let card = find();
      let seen = cards().length;
      let still = 0;
      for (let round = 0; !card && round < 14 && still < 3; round++) {   // three quiet rounds (about three seconds): a list that is still being drawn is not a finished one (2026-10-31: «no encontré ese hotel» within 5 s of the walk starting)
        window.scrollTo(0, document.documentElement.scrollHeight);
        await new Promise((r) => setTimeout(r, 1000));
        card = find();
        still = cards().length === seen ? still + 1 : 0;
        seen = cards().length;
      }
      // The card is found by its name; what opens its page is, on the desktop layout, a button «Ver detalle». The phone layout may not have it (2026-10-31: the hotel WAS among the cards the extension listed and the walk still
      // said «no encontré ese hotel», on Edgar's and on Gisela's phone, never on a desktop): then, in this order, any visible control of the card that says detail / offer, and the card's own name, which is what a person
      // taps (a click on it reaches the card's handler). All of them only open that hotel's page; the purchase is on a page the walk never presses anything on but the two buttons that make a quotation.
      let button = card && buttonsLabeled("Ver detalle", card)[0];
      let how = "botón";
      if (card && !button) {
        button = Array.from(card.querySelectorAll("a, button, [role=button]")).find((e) => visible(e) && /^(ver\s+)?(detalle|oferta|hotel|habitaci)/i.test(text(e)));
        how = "otro control de la tarjeta";
      }
      if (card && !button) {
        button = card.querySelector(".accommodation-name-wrapper") || card.querySelector("h2.accommodation-name, h5.accommodation-name") || card.querySelector("[class*=accommodation-name]");   // the phone's card has no «Ver detalle» (its only button is the cart's, with an icon and no text); tapping the name wrapper opened the hotel's page live on 2026-10-31
        how = "el nombre";
      }
      if (!button) {
        const names = cards().map((c) => text(c.querySelector("[class*=accommodation-name]") || {})).filter(Boolean);
        return { ok: false, reason: "quote_hotel_not_found", hint: `vi ${cards().length} tarjetas, ${names.length} con nombre: ${names.slice(0, 3).join(" / ").slice(0, 120)}; ese hotel ${card ? "sí estaba" : "no estaba"}` };   // what the page showed, so the cause can be read from the failure message
      }
      press(button, "Ver detalle");
      return how === "botón" ? { ok: true, step: "hotel" } : { ok: true, step: "hotel", how };
    }

    if (/^\/(trip\/)?accommodations\/detail\//.test(path)) {
      stage("quote-rate");
      const rateButtons = (scope) => buttonsLabeled("Seleccionar", scope).concat(buttonsLabeled("Siguiente", scope));   // «Siguiente» is a package's rate button on the phone; only the ones beside a «Final cliente» price count (below)
      const rates = () => rateButtons().map((button) => {
        // The rate's own box: the largest ancestor that holds ONLY this rate's «Seleccionar» and its «Final cliente». On the desktop the price box already carried the cancellation text; on the phone it is
        // a sibling of the price box (read with Chrome's device mode on 2026-10-31: the price box had 123 characters and no «cancelar», its parent 231 and the text), so stopping at the first «Final cliente» lost it.
        let up = button;
        let box = null;
        for (let i = 0; i < 12 && up.parentElement; i++) {
          up = up.parentElement;
          const tx = text(up);
          if (tx.length > 900 || rateButtons(up).length > 1) break;
          if (/Final cliente/.test(tx)) box = up;
        }
        const t = box ? text(box) : "";   // a button with no «Final cliente» price of its own (a page-level «Siguiente») is not a rate: it reads no price and is never chosen
        const final = /Final cliente\s*(?:MXN|USD)\$?\s*([\d,]+)/.exec(t);
        return { button, label: text(button), final: final ? parseInt(final[1].replace(/,/g, ""), 10) : 0, cancel: /cancelar gratis/i.test(t) };
      });
      if (!(await until(() => rates().length))) return { ok: false, reason: "quote_room_not_found" };
      const rate = L.chooseRate(rates(), quote.freeCancellation);
      if (!rate) return { ok: false, reason: "quote_room_not_found" };
      press(rate.button, rate.label);
      return { ok: true, step: "rate", rate: rate.final };
    }

    if (/^\/trip\/flight\//.test(path)) {
      stage("quote-flight");
      const clusters = () => Array.from(document.querySelectorAll(root.VoyageLib.sel("flightCard")));
      if (!(await until(() => clusters().some((c) => /(MXN|USD)\$?\s*\d/.test(text(c.querySelector(root.VoyageLib.sel("flightTotal")) || {})))))) return { ok: false, reason: "no_results" };
      await new Promise((r) => setTimeout(r, 700));
      const locate = () => {
        const options = clusters().map((c) => ({ cluster: c, option: readFlightCluster(c) })).filter((x) => x.option);
        const pick = L.pickFlight(options.map((x) => x.option), quote.legs);
        return pick && options.find((x) => x.option === pick);
      };
      // The flight is chosen with the SAME boxes ticked as in the search (luggage, airports...): a hotel's own picker lists other flights and other fares until they are ticked. Measured on 2026-11-01: job 86's flight
      // (Viva MEX 06:05) was not among the 10 listed without the boxes; and job 85's flight was listed at 33,693 without them and at 34,839 (the total the message said) with «Equipaje de mano» ticked, so a walk that did
      // not tick them made a quotation WITHOUT the carry-on the agent had asked for.
      if (quote.flightQuery && Object.keys(quote.flightQuery).length) {
        stage("quote-flight-filters");
        await applyFlightFilters(quote.flightQuery);
        await new Promise((r) => setTimeout(r, 700));
      }
      const found = locate();
      const wanted = found && found.option;
      const next = found && found.cluster.querySelector(root.VoyageLib.sel("flightBuy"));
      if (!next || text(next) !== "Siguiente") return { ok: false, reason: "quote_flight_not_found" };
      if (quote.fareExtra > 0) {
        // The flight was priced with a better fare to have the luggage that was asked for (`fareExtra` over the fare it is listed with): that fare is chosen in the flight's dialog, «Mejora tu tarifa» (read on the live
        // portal on 2026-10-31: cards Zero +0 selected, Switch Documentado +1,077, Smart +2,725, each with «Seleccionar», and «Continuar» below). The card is told by its extra; none with that extra, or a card that does
        // not end up SELECTED, stops the walk: the quotation never goes out with another fare. «Continuar» replaces the flight's «Siguiente».
        const open = findFareOpener(found.cluster);
        if (!open) return { ok: false, reason: "quote_fare_not_found" };
        press(open, "Ver opciones");
        stage("quote-fare");
        const cards = () => Array.from(document.querySelectorAll(root.VoyageLib.sel("fareCard")));
        if (!(await until(() => cards().length))) return { ok: false, reason: "quote_fare_not_found" };
        const extraOf = (c) => { const m = /\+\s*(?:MXN|USD)\$?\s*([\d,.]+)/i.exec(text(c)); return m ? parseFloat(m[1].replace(/,/g, "")) : null; };
        const matching = () => cards().find((c) => { const e = extraOf(c); return e !== null && Math.abs(e - quote.fareExtra) < 1; });
        let card = matching();
        const navs = document.querySelectorAll(root.VoyageLib.sel("fareNav"));   // the carousel shows three cards at a time
        const more = navs[navs.length - 1];
        for (let i = 0; !card && more && i < 10; i++) { more.click(); await new Promise((r) => setTimeout(r, 400)); card = matching(); }
        const choose = card && Array.from(card.querySelectorAll("button, a, span, div")).filter((e) => text(e) === "Seleccionar" || text(e) === "Seleccionado").slice(-1)[0];
        if (!card || !choose) return { ok: false, reason: "quote_fare_not_found" };
        if (text(choose) === "Seleccionar") press(choose, "Seleccionar");
        if (!(await until(() => { const c = matching(); return c && c.querySelector(root.VoyageLib.sel("fareSelected")); }, 6000))) return { ok: false, reason: "quote_fare_not_found" };
        const dialogTotal = (() => { const m = /Precio final del (?:paquete|vuelo) para \d+ personas?\s*(?:MXN|USD)\$?\s*([\d,]+)/i.exec(text(document.body)); return m ? parseInt(m[1].replace(/,/g, ""), 10) : 0; })();
        const go = buttonsLabeled("Continuar");
        if (go.length !== 1) return { ok: false, reason: "quote_stuck" };
        press(go[0], "Continuar");
        return { ok: true, step: "flight", total: dialogTotal || wanted.price_total };
      }
      press(next, "Siguiente");
      return { ok: true, step: "flight", total: wanted.price_total };
    }

    if (/^\/trips\/xs\/insurances\//.test(path)) {
      // The step before the form of a hotel-only trip: it will not go on until one option is chosen, and the only one ever chosen is «Sin asistencia» (MXN$0). The card is told by its title, never by its position.
      stage("quote-insurance");
      const cards = () => buttonsLabeled("Seleccionar").map((button) => {
        let up = button;
        for (let i = 0; i < 4 && up.parentElement; i++) { up = up.parentElement; if (/Sin asistencia/.test(text(up)) && !/Por d[ií]a/i.test(text(up))) return { button, card: up }; }
        return null;
      }).filter(Boolean);
      if (!(await until(() => cards().length === 1))) return { ok: false, reason: "quote_stuck" };   // none, or more than one: the page is not the one that was read
      press(cards()[0].button, "Seleccionar");
      await new Promise((r) => setTimeout(r, 800));
      const next = await until(() => { const b = buttonsLabeled("Siguiente"); return b.length === 1 ? b[0] : null; }, 8000);
      if (!next) return { ok: false, reason: "quote_stuck" };
      press(next, "Siguiente");
      return { ok: true, step: "insurance" };
    }

    if (/^\/trips\/xs\//.test(path)) {
      stage("quote-summary");
      const total = () => {   // «Precio final para N personas» is the trip's; «Final N personas» is the package's header AND the price of an upsell card (an activity: 2,752 on the phone against the 1,755 of the hotel), so it is only the fallback
        const body = text(document.body);
        const m = /(?:Precio final|Paquete) para \d+ personas?\s*(?:MXN|USD)\$?\s*([\d,]+)/.exec(body) || /Final\s+\d+\s+personas?\s*(?:MXN|USD)\$?\s*([\d,]+)/.exec(body);
        return m ? parseInt(m[1].replace(/,/g, ""), 10) : 0;
      };
      // A package's summary has «Comprar» on the desktop (it only opens the form); a hotel-only one has «Siguiente», and so does a package on the phone (read with Chrome's device mode on 2026-10-31: «Siguiente», then
      // the insurance step, then the form). «Comprar» is pressed only when it is the one and only button that goes on and there is no «Siguiente».
      const goOn = () => (buttonsLabeled("Siguiente").length ? "Siguiente" : quote.hotelOnly ? "Siguiente" : "Comprar");
      if (!(await until(() => total() && buttonsLabeled(goOn()).length))) return { ok: false, reason: "quote_stuck" };
      const label = goOn();
      const next = buttonsLabeled(label);
      if (next.length !== 1) return { ok: false, reason: "quote_stuck" };   // more than one: the page is not the one that was read
      const portalTotal = total();
      press(next[0], label);
      return { ok: true, step: "summary", total: portalTotal };
    }

    if (/^\/checkout\/[A-Za-z0-9]+\/(form|step\/pivot)$/.test(path)) {
      stage("quote-form");
      const open = await until(() => buttonsLabeled("Generar cotización")[0]);
      if (!open) return { ok: false, reason: "quote_stuck" };
      press(open, "Generar cotización");
      const generate = await until(() => buttonsLabeled("Generar")[0], 8000);
      if (!generate) return { ok: false, reason: "quote_stuck" };
      let box = generate;
      for (let i = 0; i < 8 && box.parentElement && box.querySelectorAll("input").length < 2; i++) box = box.parentElement;
      const fields = Array.from(box.querySelectorAll("input")).filter((i) => visible(i) && !["checkbox", "radio", "hidden", "submit", "button"].includes(i.type));
      // The form comes EMPTY in a fresh checkout (seen on 2026-10-30). The agent's OWN data goes in (Edgar chose it): their name, phone and e-mail from the link, typed like a person would, only into a field that is
      // empty; a field the link has no data for stays empty and the walk stops there, as it does for any other field it cannot fill.
      const agent = (quote && quote.agent) || {};
      const kindOf = (i) => { const hint = `${i.placeholder || ""} ${i.name || ""} ${i.id || ""} ${i.type || ""}`; return /mail/i.test(hint) ? "email" : /tel|phone|cel/i.test(hint) ? "phone" : /nombre|name/i.test(hint) ? "name" : ""; };
      const setValue = (input, value) => {
        const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value").set;
        input.focus();
        setter.call(input, value);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
        input.dispatchEvent(new Event("blur", { bubbles: true }));
      };
      fields.forEach((i) => { const value = agent[kindOf(i)]; if (!i.value.trim() && value) setValue(i, value); });
      await new Promise((r) => setTimeout(r, 400));
      if (fields.some((i) => !i.value.trim())) return { ok: false, reason: "quote_form_empty" };
      // HotelDO's checkout opens the finished quotation in a NEW TAB: after the answer of its «redirectQuotation» call it runs `window.open(origin + "/quotations/<id>", "_blank")` (read in its checkout bundle, main-*.js,
      // 2026-10-31). That call is not made by a click of the person's but by the extension's press, so the browser's pop-up blocker asks «permitir abrir una pestaña nueva» (Edgar), and the walk needs a hand. The tab is not
      // needed (the quotation is found by its own address, below), so for the next 15 s the PAGE's own `window.open` does nothing and then comes back by itself. It is installed from an inline script in the page's world (the
      // portal's CSP allows `unsafe-inline`), the same in Firefox, Chrome and Orion, with no browser-specific API.
      try {
        const stub = document.createElement("script");
        stub.textContent = "(function(){var o=window.open;window.open=function(){return null};setTimeout(function(){window.open=o},15000)})()";
        (document.head || document.documentElement).appendChild(stub);
        stub.remove();
      } catch (e) { /* the page forbids it: the browser will ask, as before */ }
      press(generate, "Generar");
      stage("quote-created");
      const url = L.quotationUrl(location.origin, path);
      // Whether the quotation exists is told by its own address (read on 2026-10-31 with Chrome's device mode): HotelDO answers 404 «Pagina no encontrada» for a checkout where «Generar» was not pressed and for a
      // made-up id, and 200 with the page «Cotización para …» once it was made. The dialog is NOT the sign: on the desktop it goes away, on the phone it stays open and the address does not change either (and no new tab).
      const exists = async () => {
        try {
          const reply = await fetch(url, { credentials: "same-origin" });
          return reply.ok && /<title>[^<]*Cotizaci[oó]n/i.test(await reply.text());
        } catch (e) {
          return false;
        }
      };
      const end = Date.now() + 25000;
      for (;;) {
        await new Promise((r) => setTimeout(r, 1200));
        if (await exists()) return { ok: true, step: "quote", done: true, quote_url: url };
        if (Date.now() > end) return { ok: false, reason: "quote_not_created" };
      }
    }
    return { ok: false, reason: "wrong_page", url: path.slice(0, 60) };
  }

  root.VoyagePage = { resolveCity, waitAndExtract, waitAndExtractFlights, applyFlightFilters, readFares, probeFlights, probe, quoteStep };
})(typeof globalThis !== "undefined" ? globalThis : this);
