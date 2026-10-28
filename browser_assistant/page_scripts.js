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
    const SELECTOR = ".accommodation-cluster, .results-cluster-container";
    const cards = () => document.querySelectorAll(SELECTOR);
    const challenged = () => /captcha-delivery\.com/.test(location.href) || !!document.querySelector('iframe[src*="captcha-delivery.com"]');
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

      hotels.push({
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
        free_cancellation: /cancelaci[oó]n gratis|reserva flexible/i.test(Array.from(card.querySelectorAll(".list-item-text")).map(text).join(" ")),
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
    const redrawn = () => new Promise((resolve) => {
      const done = () => { observer.disconnect(); clearTimeout(cap); resolve(); };
      const observer = new MutationObserver(done);
      const cap = setTimeout(done, 6000);
      observer.observe(document.body, { childList: true, subtree: true, characterData: true });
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
    const CLUSTER = ".cluster-container.COMMON";
    const challenged = () => /captcha-delivery\.com/.test(location.href) || !!document.querySelector('iframe[src*="captcha-delivery.com"]');
    const priced = () => Array.from(document.querySelectorAll(CLUSTER)).some((c) => /(MXN|USD)\$?\s*\d/.test(((c.querySelector('[data-sfa-id="total-desglose-desktop"]') || {}).textContent || "")));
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
    const text = (el) => (el ? (el.textContent || "").trim() : "");
    const flights = [];
    document.querySelectorAll(CLUSTER).forEach((cluster) => {
      const price = /(MXN|USD)\$?\s*([\d,.]+)/.exec(text(cluster.querySelector('[data-sfa-id="total-desglose-desktop"]')));
      if (!price) return;
      const legs = [];
      cluster.querySelectorAll(".sub-cluster").forEach((sub) => {
        const body = (sub.innerText || "").replace(/\s+/g, " ").trim().replace(/^(IDA|REGRESO)\b/i, " ").trim(); // the page upper-cases the label: «IDA» would pass for an airport code
        const airports = (body.match(/\b[A-Z]{3}\b/g) || []).slice(0, 2);
        const row = /(\d{2}:\d{2})\s+(Directo|\d+\s+Escalas?)\s+(\d{2}:\d{2})(?:\s*\+\s*(\d))?/i.exec(body);   // the first row: the selected alternative
        if (airports.length < 2 || !row) return;
        const icons = Array.from(sub.querySelectorAll(".baggage-icon")).slice(0, 3).map((i) => i.className || "");
        const has = (kind) => icons.some((c) => c.split(/\s+/).includes(kind + "-image") && c.includes("INCLUDED") && !c.includes("NOT"));   // by class token: "handbag-image" also contains "bag-image"
        const baggage = [has("backpack") && "Mochila", has("handbag") && "Equipaje de mano", has("bag") && "Equipaje documentado"].filter(Boolean);
        legs.push({
          airline: text(sub.querySelector('[data-sfa-id="airline-container"]')), from: airports[0], to: airports[1], depart: row[1], arrive: row[3],
          stops: row[2], days_later: row[4] ? parseInt(row[4], 10) : 0, baggage: baggage.length ? baggage : ["Solo mochila"],
        });
      });
      if (legs.length) flights.push({ price_total: parseFloat(price[2].replace(/,/g, "")), currency: price[1], legs });
    });
    stage("done");
    if (!flights.length) return { ok: false, reason: "no_results", hint: "hay tarjetas de vuelo pero no pude leerlas", url: location.href };
    return { ok: true, hotels: [], flight: [], flights: flights.slice(0, 10), filtering };
  }

  // What the page looks like right now: used to explain a read that did not finish.
  function probe() {
    return {
      path: location.pathname.slice(0, 80),
      stage: root.__voyageStage ? `${root.__voyageStage.name} hace ${Math.round((Date.now() - root.__voyageStage.at) / 1000)} s` : "sin empezar",
      readyState: document.readyState,
      cards: document.querySelectorAll(".accommodation-cluster, .results-cluster-container").length,
      width: window.innerWidth,
      mobileUA: /Mobi|Android/i.test(navigator.userAgent),
      text: (document.body ? document.body.innerText || "" : "").replace(/\s+/g, " ").slice(0, 140),
    };
  }

  root.VoyagePage = { resolveCity, waitAndExtract, waitAndExtractFlights, applyFlightFilters, probe };
})(typeof globalThis !== "undefined" ? globalThis : this);
