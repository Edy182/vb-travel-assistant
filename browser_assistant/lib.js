// Pure helpers for the Voyage browser assistant: no DOM and no chrome.* in here, so node can test them.
(function (root) {
  const DEFAULT_CHILD_AGE = 8; // the same default the server-side HotelDO scraper used
  const MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];

  function isIsoDate(text) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(text || "")) return false;
    const d = new Date(text + "T00:00:00Z");
    return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === text;
  }

  // HotelDO's occupancy segment: adults, then one age per child ("2" or "2-5-8").
  function occupancy(adults, childAges) {
    const parts = [String(adults)];
    (childAges || []).forEach((age) => parts.push(String(Number.isInteger(age) ? age : DEFAULT_CHILD_AGE)));
    return parts.join("-");
  }

  function hotelResultsUrl(origin, cityCode, checkIn, checkOut, occ) {
    return `${origin}/accommodations/results/${cityCode}/${checkIn}/${checkOut}/${occ}?from=SB2&facet=city&reSearch=true`;
  }

  function packageResultsUrl(origin, fromCode, toCode, checkIn, checkOut, occ) {
    return `${origin}/trip/start/FH/${fromCode}/${toCode}/${checkIn}/${checkOut}/${toCode}/${checkIn}/${checkOut}/${occ}?from=PSB&nw=true&reSearch=true`;
  }

  // A flight-only round trip: IATA codes, dates, and the travellers as adults / children / infants (under 2).
  function flightResultsUrl(origin, fromIata, toIata, checkIn, checkOut, adults, childAges) {
    const ages = childAges || [];
    const infants = ages.filter((a) => a < 2).length;
    return `${origin}/shop/flights/results/roundtrip/${fromIata}/${toIata}/${checkIn}/${checkOut}/${adults}/${ages.length - infants}/${infants}?from=SB&di=1&reSearch=true`;
  }

  // The flight picker of a package (read from the live portal on 2026-10-28): the page «Cambiar vuelo» opens is the package's own results address with the path swapped to
  // /trip/flight/ (same PR token), tripItem=F0, stepNum=1, real_traffic_4 / real_traffic and a fresh pageviewId; every other parameter is the same. Built from the address the portal itself
  // gave, so no click is needed (a click made by a script does not open it: the portal wants a real one). null for any address that is not a package's results page.
  function flightPickerUrl(href, id) {
    let u;
    try { u = new URL(href); } catch (e) { return null; }
    const FROM = "/trip/accommodations/results/";
    if (!/\.e-agencias\.com$/.test(u.hostname) || !u.pathname.startsWith(FROM) || !/^[A-Za-z0-9-]{8,60}$/.test(id || "")) return null;
    u.pathname = "/trip/flight/" + u.pathname.slice(FROM.length);
    u.searchParams.set("tripItem", "F0");
    u.searchParams.set("stepNum", "1");
    u.searchParams.set("real_traffic_4", "true");
    u.searchParams.set("real_traffic", "true");
    u.searchParams.set("pageviewId", "shopping-accommodations-it-" + id);
    u.hash = "";
    return u.toString();
  }

  // "MXN$ 29,945" -> { currency: "MXN", amount: 29945 }
  function parseMoney(text) {
    const m = /(MXN|USD)[\s$]*(\d[\d,.]*)/.exec(text || "");
    if (!m) return null;
    const amount = parseFloat(m[2].replace(/,/g, ""));
    return Number.isFinite(amount) ? { currency: m[1], amount } : null;
  }

  function formatMoney(amount, currency) {
    return "$" + amount.toLocaleString("en-US") + " " + currency;
  }

  function longDate(iso) {
    const [y, m, d] = iso.split("-").map(Number);
    return `${d} de ${MONTHS[m - 1]} de ${y}`;
  }

  function nightsBetween(checkIn, checkOut) {
    return Math.round((new Date(checkOut + "T00:00:00Z") - new Date(checkIn + "T00:00:00Z")) / 86400000);
  }

  // The flight block of a package, as the portal shows it for the selected combination (Spanish: the client reads it).
  function flightLines(legs) {
    if (!legs || !legs.length) return [];
    const label = (i) => (legs.length === 1 ? "Vuelo" : i === 0 ? "Ida" : i === 1 ? "Regreso" : `Tramo ${i + 1}`);
    const lines = ["Vuelo (referencia del portal):"];
    legs.forEach((leg, i) => {
      const next = leg.days_later ? ` (+${leg.days_later} día${leg.days_later === 1 ? "" : "s"})` : "";
      const airline = leg.airline ? leg.airline + " " : "";
      lines.push(`${label(i)}: ${airline}${leg.from} ${leg.depart} → ${leg.to} ${leg.arrive}${next}${leg.stops ? ", " + leg.stops.toLowerCase() : ""}`);
    });
    const sets = legs.map((l) => (l.baggage || []).join("; "));
    if (sets.every((s) => s) && sets.every((s) => s === sets[0])) lines.push(`Equipaje: ${sets[0].replace(/^./, (c) => c.toLowerCase())}`);
    else legs.forEach((leg, i) => leg.baggage && leg.baggage.length && lines.push(`Equipaje ${label(i).toLowerCase()}: ${leg.baggage.join("; ").replace(/^./, (c) => c.toLowerCase())}`));
    return lines;
  }

  // The WhatsApp text the agent can send to the client (Spanish: it is what the client reads).
  function quoteMessage({ destination, checkIn, checkOut, adults, children, options, mode, flight }) {
    const who = `${adults} adulto${adults === 1 ? "" : "s"}` + (children ? ` y ${children} menor${children === 1 ? "" : "es"}` : "");
    const nights = nightsBetween(checkIn, checkOut);
    const what = mode === "packages" ? "paquete de vuelo y hotel" : "hotel";
    const lines = [`Hola, estas son las opciones de ${what} para ${destination}, del ${longDate(checkIn)} al ${longDate(checkOut)} (${nights} noches, ${who}):`, ""];
    options.forEach((o, i) => {
      const stars = o.stars ? " " + "★".repeat(o.stars) : "";
      const board = o.board ? ` · ${o.board}` : "";
      lines.push(`${i + 1}) ${o.hotel_name}${stars}${board}`);
      const taxes = o.taxes_included ? " (impuestos incluidos)" : "";
      const price = Math.round(o.price_client); // the portal's own "Final cliente": base + the agency's commission
      const money = (n) => formatMoney(n, o.price_currency || "MXN");
      if (o.price_basis === "per_person") {
        // Package cards quote one traveller; children are priced differently, so only an adults-only party gets a total.
        lines.push(`   Desde ${money(price)} por persona${taxes}`);
        if (!children && adults > 1) lines.push(`   (${adults} personas: ${money(price * adults)})`);
        if (children) lines.push("   (el precio con menores se confirma al reservar)");
      } else {
        lines.push(`   Total desde ${money(price)}${taxes}`);
      }
    });
    const flightBlock = flightLines(flight);
    if (flightBlock.length) lines.push("", ...flightBlock);
    lines.push("", "Precios sujetos a disponibilidad al momento de reservar.");
    return lines.join("\n");
  }

  // The portal filters and sorts on its side and its address carries the choice (`&stars=5&stars=4&meal_plans=A&rate_score=9&sorting=total_price_ascending`: several values repeat the parameter).
  // Only these seven parameters and only these values are ever put in the address: a link is untrusted input, and the portal's own filters are all it may ask for.
  // `total_price_range` is «<min>-<max>» in pesos (`0-40000`, one value); `roompack_tags=free_cancellation` is free cancellation (both read from the address bar on 2026-10-28); `payment_type=prepaid_installments` is «pagar a meses» (changes the prices).
  const QUERY_VALUES = { stars: ["2", "3", "4", "5"], meal_plans: ["A", "B", "H", "M"], rate_score: ["6", "7", "8", "9"], sorting: ["total_price_ascending"], roompack_tags: ["free_cancellation"], payment_type: ["prepaid_installments"] };

  function validRange(value) {
    const m = /^(\d{1,8})-(\d{1,8})$/.exec(value);
    return !!m && Number(m[1]) <= Number(m[2]);
  }

  // `{}` for none; `null` for anything that is not exactly that shape.
  function cleanQuery(raw) {
    if (raw === undefined) return {};
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
    const out = {};
    for (const key of Object.keys(raw)) {
      const values = raw[key];
      if (key === "total_price_range") {
        if (!Array.isArray(values) || values.length !== 1 || typeof values[0] !== "string" || !validRange(values[0])) return null;
        out[key] = values.slice();
        continue;
      }
      const allowed = QUERY_VALUES[key];
      if (!allowed || !Array.isArray(values) || !values.length || values.length > allowed.length || !values.every((v) => allowed.includes(v)) || new Set(values).size !== values.length) return null;
      out[key] = values.slice();
    }
    return out;
  }

  // The flight page's sidebar is ticked, not addressed (its filters travel in the page's own signed requests). A flight link carries what to tick, by the checkboxes' own values:
  // `stops` NONE (direct) / ONE, `baggage` carry_on / checked, `outboundAirports` IATA codes, `airlines` names (matched against the sidebar's labels). Anything else refuses the link.
  const FLIGHT_QUERY_VALUES = { stops: ["NONE", "ONE"], baggage: ["carry_on", "checked"] };
  const AIRLINE_NAME = /^[\p{L}\p{N} .&'-]{2,30}$/u;

  function cleanFlightQuery(raw) {
    if (raw === undefined) return {};
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
    const out = {};
    for (const key of Object.keys(raw)) {
      const values = raw[key];
      if (!Array.isArray(values) || !values.length || values.length > 4 || new Set(values).size !== values.length) return null;
      if (FLIGHT_QUERY_VALUES[key]) {
        if (!values.every((v) => FLIGHT_QUERY_VALUES[key].includes(v))) return null;
      } else if (key === "airlines") {
        if (!values.every((v) => typeof v === "string" && AIRLINE_NAME.test(v))) return null;
      } else if (key === "outboundAirports") {
        if (!values.every((v) => typeof v === "string" && /^[A-Z]{3}$/.test(v))) return null;
      } else {
        return null;
      }
      out[key] = values.slice();
    }
    return out;
  }

  // The flight whose fares to read: the price and the legs as the server remembers the option (how the page's option is told apart). Rebuilt field by field.
  function cleanFaresFor(raw) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
    if (typeof raw.price_total !== "number" || !(raw.price_total > 0) || raw.price_total > 10000000 || (raw.currency !== "MXN" && raw.currency !== "USD")) return null;
    if (!Array.isArray(raw.legs) || raw.legs.length < 1 || raw.legs.length > 2) return null;
    const legs = [];
    for (const l of raw.legs) {
      if (!l || typeof l !== "object" || !/^[A-Z]{3}$/.test(l.from) || !/^[A-Z]{3}$/.test(l.to) || !/^\d{2}:\d{2}$/.test(l.depart) || !/^\d{2}:\d{2}$/.test(l.arrive)) return null;
      legs.push({ from: l.from, to: l.to, depart: l.depart, arrive: l.arrive });
    }
    return { price_total: raw.price_total, currency: raw.currency, legs };
  }

  function queryString(query) {
    const parts = [];
    Object.keys(query || {}).forEach((key) => (query[key] || []).forEach((value) => parts.push(`${key}=${encodeURIComponent(value)}`)));
    return parts.length ? "&" + parts.join("&") : "";
  }

  // The search URL for either mode, from what the portal resolved (destination and, for packages, origin), already filtered and sorted when the link said so.
  function searchUrl(portal, request, destination, origin) {
    if (request.mode === "flights" || (request.mode === "quote" && request.quote && request.quote.flightOnly)) {
      if (!/^[A-Z]{3}$/.test((origin && origin.iata) || "") || !/^[A-Z]{3}$/.test((destination && destination.iata) || "")) return null;   // the portal gave no airport code for one of the cities
      return flightResultsUrl(portal, origin.iata, destination.iata, request.checkIn, request.checkOut, request.adults, request.childAges);
    }
    const occ = occupancy(request.adults, request.childAges);
    const hotelOnlyQuote = request.mode === "quote" && !!(request.quote && request.quote.hotelOnly);
    const base = (request.mode === "packages" || request.mode === "quote") && !hotelOnlyQuote
      ? packageResultsUrl(portal, origin.code, destination.code, request.checkIn, request.checkOut, occ)
      : hotelResultsUrl(portal, destination.code, request.checkIn, request.checkOut, occ);
    return base + queryString(request.query);
  }

  // The path the portal ends up on for each mode: a tab can still show the previous search for a moment after a navigation.
  function resultsPathPattern(mode, hotelOnly, flightOnly) {
    // A package's quotation waits for the hotel list itself: «/trip/start/…» is the loading page the portal shows for 10 s or more before it moves to the list, and it also starts with «/trip/» (seen on 2026-10-31: six quotations
    // failed «wrong_page» within two seconds each because the walk began on the loading page). The search itself may stay on «^/trip/»: it waits for the cards.
    return flightOnly && mode === "quote" ? "^/shop/flights/results/" : hotelOnly && mode === "quote" ? "^/accommodations/results/" : mode === "quote" ? "^/trip/accommodations/results/" : mode === "packages" ? "^/trip/" : mode === "flights" ? "^/shop/flights/results/" : "^/accommodations/results/";
  }

  // ---- HotelDO's own quotation (document 55, «Generar cotización»): the clicks that take ONE package to the button that makes it, and nothing else.
  // The extension walks the portal like a person: results -> «Ver detalle» of the hotel -> «Seleccionar» of its rate -> the flight picker -> «Siguiente» of the flight -> the trip summary -> «Comprar»
  // (it only OPENS the checkout form: the purchase is the «Comprar» of that form) -> «Generar cotización» -> «Generar». The list below is closed: a label is pressed only on the page it belongs to, and
  // nothing is ever pressed inside the checkout but the two that make a quotation (the form's own «Comprar» is the purchase and is on no list).
  const CLICKS = [
    { label: "Ver detalle", path: /^\/(trip\/)?accommodations\/results\// },   // a package's results live under /trip/, a hotel-only search's do not
    { label: "Seleccionar", path: /^\/(trip\/)?accommodations\/detail\// },
    { label: "Siguiente", path: /^\/(trip\/)?accommodations\/detail\// },   // a PACKAGE's rate on the phone is chosen with «Siguiente» (read with Chrome's device mode, 2026-10-31); only a button beside a «Final cliente» price is ever pressed: the code checks it
    { label: "Siguiente", path: /^\/trip\/flight\// },
    { label: "Ver opciones", path: /^\/trip\/flight\// },   // a package's flight with a better fare (to have the luggage): its fares dialog (2026-10-31)
    { label: "Seleccionar", path: /^\/trip\/flight\// },   // the card of THAT fare, told by its extra (the code checks it), and
    { label: "Continuar", path: /^\/trip\/flight\// },   // the dialog's button, which goes on to the next step; it does not pay
    { label: "Comprar", path: /^\/trips\/xs\// },   // a package's summary
    { label: "Siguiente", path: /^\/trips\/xs\// },   // a hotel-only summary, and its insurance step (where «Seleccionar» is only ever pressed on «Sin asistencia»: the code checks it)
    { label: "Seleccionar", path: /^\/trips\/xs\/insurances\// },
    { label: "Ver opciones", path: /^\/shop\/flights\/results\// },   // a flight-only option: its fares dialog (the selected fare is the one the price was said for)
    { label: "Continuar", path: /^\/shop\/flights\/results\// },   // that dialog's button: it opens the checkout form, it does not pay
    { label: "Generar cotización", path: /^\/checkout\/[A-Za-z0-9]+\/(form|step\/pivot)$/ },   // «/form» on the desktop, «/step/pivot» on the phone (the form's own «Comprar» is on both and on no list)
    { label: "Generar", path: /^\/checkout\/[A-Za-z0-9]+\/(form|step\/pivot)$/ },
  ];

  // The selectors the page scripts use to find the portal's own structure (its cards, its fare dialog, its loader, its verification frame). They are DATA, not code: when HotelDO renames a class the server can
  // publish the new selector (`/extension/config.json`, document 55) and every installed copy follows without a new version of the extension (the browsers' stores allow remote configuration, never remote code).
  // The remote data can ONLY replace a selector named here with another selector: it can add no action, no button label and no path, so it can never widen what the extension presses (`CLICKS` below stays in code).
  const SELECTOR_DEFAULTS = {
    hotelCard: ".accommodation-cluster, .results-cluster-container",
    flightCard: ".cluster-container",
    flightBuy: "buy-button a",
    flightTotal: '[data-sfa-id^="total-desglose"]',
    fareCard: ".cards-wrapper upselling-card",
    fareSelected: ".upselling-card.-selected",
    fareNav: ".eva-3-nav-slider",
    dialogClose: "i.modal-close",
    loader: ".loader-modal-content, .eva-3-loader, .spinner-circle",
    captcha: 'iframe[src*="captcha-delivery.com"]',
  };
  let selectorOverrides = {};
  function sel(name) {
    return selectorOverrides[name] || SELECTOR_DEFAULTS[name];
  }
  // What a remote config may say: `{ selectors: { <known name>: "<css selector>" } }`. Anything else is dropped; a selector must be short, made of selector characters only and accepted by the browser.
  function cleanConfig(raw, doc) {
    const out = { selectors: {} };
    const given = raw && typeof raw === "object" && raw.selectors && typeof raw.selectors === "object" ? raw.selectors : {};
    for (const name of Object.keys(SELECTOR_DEFAULTS)) {
      const value = given[name];
      if (typeof value !== "string" || value.length < 1 || value.length > 200 || !/^[A-Za-z0-9_\-\s.,#:^$*=\[\]()"'>+~|\\]+$/.test(value)) continue;
      try { if (doc) doc.createDocumentFragment().querySelector(value); } catch (e) { continue; }
      out.selectors[name] = value;
    }
    return out;
  }
  function applyConfig(raw, doc) {
    selectorOverrides = cleanConfig(raw, doc || (typeof document !== "undefined" ? document : null)).selectors;
    return selectorOverrides;
  }
  // Asks the background for the config (at most once an hour, kept in storage) and applies it. Never a reason to stop: without an answer the built-in selectors are used.
  async function loadConfig(ext, now) {
    try {
      const stored = await ext.storage.local.get("config");
      let config = stored.config;
      if (!config || !(now - (config.at || 0) < 60 * 60 * 1000)) {
        await Promise.race([ext.runtime.sendMessage({ type: "refresh-config" }), new Promise((resolve) => setTimeout(resolve, 4000))]);
        config = (await ext.storage.local.get("config")).config || config;
      }
      return applyConfig(config && config.raw);
    } catch (e) {
      return applyConfig(null);
    }
  }

  function clickAllowed(label, pathname) {
    return CLICKS.some((c) => c.label === label && c.path.test(pathname || ""));
  }

  // The public page HotelDO makes for a quotation has the id of the checkout it came from (seen on 2026-10-29: /checkout/<id>/form -> /quotations/<id>).
  function quotationUrl(origin, pathname) {
    const m = /^\/checkout\/([A-Za-z0-9]+)\/(?:form|step\/pivot)$/.exec(pathname || "");
    return m && /^https:\/\/[a-z0-9-]+\.e-agencias\.com$/.test(origin || "") ? `${origin}/quotations/${m[1]}` : null;
  }

  const norm = (text) => (text || "").normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  const sameHotel = (a, b) => !!norm(a) && norm(a) === norm(b);

  // The flight the person picked, told apart by airports and times (the airline's spelling varies between pages). Several matches: the one of the same airline first.
  function legsMatch(optionLegs, wanted) {
    return Array.isArray(optionLegs) && optionLegs.length === wanted.length && wanted.every((w, i) => optionLegs[i].from === w.from && optionLegs[i].to === w.to && optionLegs[i].depart === w.depart && optionLegs[i].arrive === w.arrive);
  }

  function pickFlight(options, wanted) {
    const hits = options.filter((o) => legsMatch(o.legs, wanted));
    return hits.find((o) => o.legs.every((l, i) => !wanted[i].airline || norm(l.airline).includes(norm(wanted[i].airline)) || norm(wanted[i].airline).includes(norm(l.airline)))) || hits[0] || null;
  }

  // The rates of a hotel's page, each with its «Final cliente» and whether it cancels free. The card of the results shows the CHEAPEST rate («Desde»): the same kind of rate is the one to select
  // (free cancellation when the package says so; the cheapest of all when no rate of that kind exists).
  function chooseRate(rates, wantFreeCancellation) {
    const priced = rates.filter((r) => r.final > 0);
    const kind = priced.filter((r) => r.cancel === !!wantFreeCancellation);
    const pool = kind.length ? kind : priced;
    return pool.reduce((best, r) => (!best || r.final < best.final ? r : best), null);
  }

  // What the portal's summary says the trip costs for the whole party against what Voyage said: close enough to call the same (a few pesos of rounding), or not.
  function totalsAgree(portal, expected) {
    return typeof portal === "number" && typeof expected === "number" && expected > 0 && Math.abs(portal - expected) <= Math.max(50, expected * 0.01);
  }

  function cleanQuote(raw) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
    const hotel = clean(raw.hotel, 120);
    const hotelOnly = raw.hotelOnly === true;   // a hotel without a flight: no legs
    const flightOnly = raw.flightOnly === true;   // a flight without a hotel: its legs, and the name is only the title of the message
    if (hotelOnly && flightOnly) return null;
    if (hotel.length < 2 || !Array.isArray(raw.legs) || raw.legs.length > 2 || (hotelOnly ? raw.legs.length !== 0 : raw.legs.length < 1)) return null;
    if (typeof raw.total !== "number" || !(raw.total > 0) || raw.total > 10000000 || (raw.currency !== "MXN" && raw.currency !== "USD")) return null;
    const legs = [];
    for (const l of raw.legs) {
      if (!l || typeof l !== "object" || !/^[A-Z]{3}$/.test(l.from) || !/^[A-Z]{3}$/.test(l.to) || !/^\d{2}:\d{2}$/.test(l.depart) || !/^\d{2}:\d{2}$/.test(l.arrive)) return null;
      legs.push({ from: l.from, to: l.to, depart: l.depart, arrive: l.arrive, airline: clean(l.airline, 40) });
    }
    // The agent's OWN data for HotelDO's quotation form, typed by the extension in the agent's own browser (Edgar, 2026-10-30); only what is well formed, the rest is left out.
    const agent = {};
    if (raw.agent && typeof raw.agent === "object" && !Array.isArray(raw.agent)) {
      const name = clean(raw.agent.name, 80);
      if (name.length >= 2) agent.name = name;
      if (typeof raw.agent.phone === "string" && /^\d{10}$/.test(raw.agent.phone)) agent.phone = raw.agent.phone;
      const email = clean(raw.agent.email, 120);
      if (/^[^\s@<>]{1,60}@[^\s@<>]{1,60}\.[^\s@<>]{2,20}$/.test(email)) agent.email = email;
    }
    const fareExtra = typeof raw.fareExtra === "number" && raw.fareExtra > 0 && raw.fareExtra < 1000000 ? raw.fareExtra : 0;   // the extra of the fare with the luggage, over the one the flight was listed with
    return { hotel, legs, hotelOnly, flightOnly, agent, freeCancellation: raw.freeCancellation === true, total: raw.total, currency: raw.currency, ...(fareExtra ? { fareExtra } : {}) };
  }

  // A search can travel in a link's fragment ("#v=<base64url JSON>"): the fragment is never sent to the portal.
  // It is untrusted input (anyone can send a link), so it is rebuilt field by field and anything unexpected is refused.
  function b64urlEncode(text) {
    let bin = "";
    new TextEncoder().encode(text).forEach((b) => { bin += String.fromCharCode(b); });
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function b64urlDecode(token) {
    const bin = atob(token.replace(/-/g, "+").replace(/_/g, "/"));
    return new TextDecoder().decode(Uint8Array.from(bin, (c) => c.charCodeAt(0)));
  }

  function encodeJobFragment(request) {
    return "#v=" + b64urlEncode(JSON.stringify(request));
  }

  // Where a result may be posted: only Voyage's own server (the manifest's host permission says the same), only the results route of the job the link names.
  const CALLBACK_ORIGINS = ["https://staff-bot-web-production.up.railway.app"];

  function allowedCallback(url, job) {
    if (typeof url !== "string" || url.length > 200) return false;
    try {
      const u = new URL(url);
      return u.protocol === "https:" && CALLBACK_ORIGINS.includes(u.origin) && !u.search && !u.hash && u.pathname === `/api/portal-quotes/${job}/results`;
    } catch (e) {
      return false;
    }
  }

  const clean = (v, max) => (typeof v === "string" ? v.replace(/[\u0000-\u001f<>]/g, "").trim().slice(0, max) : "");

  // The link that hands the signed-in session over (document 55, portal_session.py): `{mode: "session", job, token, exp, callback}`. Nothing else travels in it; it is recognised by the mode.
  function parseSessionFragment(token) {
    try {
      if (typeof token !== "string" || !/^[A-Za-z0-9_-]{8,4000}$/.test(token)) return null;
      const raw = JSON.parse(b64urlDecode(token));
      if (!raw || raw.mode !== "session" || !Number.isInteger(raw.job) || typeof raw.token !== "string" || raw.token.length < 20 || raw.token.length > 100) return null;
      if (!allowedCallback(raw.callback, raw.job) || (raw.exp && Date.now() / 1000 > raw.exp)) return null;
      return { job: raw.job, token: raw.token, callback: raw.callback, searching: raw.search === true };
    } catch (e) {
      return null;
    }
  }

  function parseJobFragment(token) {
    let raw;
    try {
      if (typeof token !== "string" || !/^[A-Za-z0-9_-]{8,4000}$/.test(token)) return null;
      raw = JSON.parse(b64urlDecode(token));
    } catch (e) {
      return null;
    }
    if (!raw || typeof raw !== "object") return null;
    const mode = raw.mode === "packages" ? "packages" : raw.mode === "flights" ? "flights" : raw.mode === "hotels" ? "hotels" : raw.mode === "quote" ? "quote" : null;
    const destination = clean(raw.destination, 60);
    const origin = clean(raw.origin, 60);
    const adults = raw.adults;
    const childAges = Array.isArray(raw.childAges) ? raw.childAges : [];
    const hotelOnlyQuote = mode === "quote" && !!raw.quote && raw.quote.hotelOnly === true;
    if (!mode || destination.length < 2 || (mode !== "hotels" && !hotelOnlyQuote && origin.length < 2)) return null;
    if (!isIsoDate(raw.checkIn) || !isIsoDate(raw.checkOut) || raw.checkOut <= raw.checkIn || nightsBetween(raw.checkIn, raw.checkOut) > 60) return null;
    if (!Number.isInteger(adults) || adults < 1 || adults > 8) return null;
    if (childAges.length > 6 || !childAges.every((a) => Number.isInteger(a) && a >= 0 && a <= 17)) return null;
    const request = { mode, destination, origin, checkIn: raw.checkIn, checkOut: raw.checkOut, adults, childAges };
    const query = mode === "flights" ? cleanFlightQuery(raw.query) : cleanQuery(raw.query);
    if (query === null) return null;
    if (Object.keys(query).length) request.query = query;
    if (raw.faresFor !== undefined) {   // only a flight-only link asks for the fares of one flight
      const faresFor = mode === "flights" ? cleanFaresFor(raw.faresFor) : null;
      if (faresFor === null) return null;
      request.faresFor = faresFor;
    }
    if (mode === "quote") {   // a quotation link carries the package to quote; no other kind carries it
      const quote = cleanQuote(raw.quote);
      if (quote === null) return null;
      request.quote = quote;
    } else if (raw.quote !== undefined) {
      return null;
    }
    if (raw.flightQuery !== undefined) {   // what to tick in the flight picker of a package; no other kind of search carries it
      const flightQuery = mode === "packages" ? cleanFlightQuery(raw.flightQuery) : null;
      if (flightQuery === null) return null;
      if (Object.keys(flightQuery).length) request.flightQuery = flightQuery;
    }
    if (raw.exp !== undefined) {   // the moment the link stops working (seconds since 1970); a malformed one refuses the link
      if (!Number.isInteger(raw.exp) || raw.exp < 1000000000 || raw.exp > 4000000000) return null;
      request.exp = raw.exp;
    }
    if (raw.job !== undefined || raw.token !== undefined || raw.callback !== undefined) {
      // A link from Voyage: where to post the result and the single-use secret that allows it. All three or the link is refused.
      if (!Number.isInteger(raw.job) || raw.job < 1 || typeof raw.token !== "string" || !/^[A-Za-z0-9_-]{20,100}$/.test(raw.token) || !allowedCallback(raw.callback, raw.job)) return null;
      request.post = { job: raw.job, token: raw.token, url: raw.callback };
    }
    return request;
  }

  // Whether a walk is in progress, as the storage says it (a job or a queue touched in the last half hour): while it is, the background keeps the browser awake with a soft sound (document 55, 2026-10-31).
  const WALK_TTL_MS = 30 * 60 * 1000;
  // A portal tab that stopped half way (Edgar, 2026-10-31, 20:42): he left Firefox while HotelDO was loading and found «La conexión ha expirado»: the page's request timed out in the background, and a content script
  // does not run on an error page, so nothing ever retried and the search waited for him. The background looks for such a tab while a walk is active: one whose title says the load failed, or one that has made no
  // progress in two minutes (no stage saved, no link or queue touched), and reloads it (the job in storage makes the page continue). At most four times per walk and never more than once every 30 s.
  const ERROR_TITLE = /problema al cargar|problem loading|conexi[oó]n ha expirado|connection (?:has )?timed out|no se puede conectar|unable to connect|server not found|no se encuentra el servidor|offline/i;
  function stalledTab(stored, tabs, now, state) {
    if (!walkActive(stored, now) || (state && (state.reloads >= 4 || now - (state.at || 0) < 30000))) return null;
    const portal = (tabs || []).filter((t) => /^https:\/\/[a-z0-9-]+\.e-agencias\.com\//.test(t.url || "") && !/^\/login/.test((t.url || "").replace(/^https:\/\/[^/]+/, "")));
    if (!portal.length) return null;
    const broken = portal.find((t) => ERROR_TITLE.test(t.title || ""));
    if (broken) return broken;
    const last = Math.max((stored.job && (stored.job.stageAt || stored.job.at)) || 0, (stored.pendingLink && stored.pendingLink.at) || 0, (stored.queue && stored.queue.at) || 0);
    return now - last > 120000 ? portal[0] : null;
  }

  function walkActive(stored, now) {
    const job = stored && stored.job, queue = stored && stored.queue, link = stored && stored.pendingLink;
    // The link that hands the session over is NOT a walk (Edgar, 2026-11-03: «se supone que el tono ya no estaba»): the search runs on the server and the person stays on the page, signing in, until it says they can leave.
    const handOver = !!(link && parseSessionFragment(link.token));
    return !!(job && now - (job.at || 0) < WALK_TTL_MS) || (!handOver && !!(link && now - (link.at || 0) < WALK_TTL_MS)) || !!(queue && Array.isArray(queue.items) && queue.items.length && now - (queue.at || 0) < WALK_TTL_MS);
  }

  const api = { parseSessionFragment, stalledTab, sel, cleanConfig, applyConfig, loadConfig, SELECTOR_DEFAULTS, walkActive, CLICKS, clickAllowed, quotationUrl, sameHotel, legsMatch, pickFlight, chooseRate, totalsAgree, cleanQuote, CALLBACK_ORIGINS, allowedCallback, searchUrl, cleanFlightQuery, flightPickerUrl, resultsPathPattern, encodeJobFragment, parseJobFragment, DEFAULT_CHILD_AGE, isIsoDate, occupancy, hotelResultsUrl, packageResultsUrl, flightResultsUrl, parseMoney, flightLines, formatMoney, longDate, nightsBetween, quoteMessage };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.VoyageLib = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
