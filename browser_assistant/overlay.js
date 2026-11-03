// The in-page panel for the one-tap link: progress while the search runs, then the results with the client message.
// It lives in a shadow root so the portal's styles do not touch it and it does not touch the portal's. Nothing leaves the device.
(function (root) {
  const L = root.VoyageLib;
  const DEFAULT_SELECTED = 5;
  let host = null;
  let shadow = null;

  const CSS = `
    :host { all: initial; }
    .box { position: fixed; left: 0; right: 0; bottom: 0; z-index: 2147483647; max-height: 78vh; overflow: auto; box-sizing: border-box;
      padding: 12px 14px 16px; background: #fff; color: #1f2330; font: 14px/1.4 system-ui, sans-serif;
      border-top: 3px solid #e11d48; box-shadow: 0 -6px 24px rgba(0,0,0,.25); }
    @media (prefers-color-scheme: dark) { .box { background: #14161d; color: #eceef5; } }
    .bar { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
    .x { border: 0; background: transparent; color: inherit; font-size: 22px; line-height: 1; padding: 4px 8px; cursor: pointer; }
    .status { margin: 6px 0; }
    .status.error { color: #e11d48; }
    /* The hand-over of the session (Edgar, 2026-11-03): a banner at the TOP, big, so it is seen at once: at the bottom it sat under the browser's toolbar until the person scrolled. */
    .box.top { top: 0; bottom: auto; border-top: 0; border-bottom: 4px solid #e11d48; box-shadow: 0 6px 24px rgba(0,0,0,.25); padding-top: calc(12px + env(safe-area-inset-top, 0px)); }
    .box.top .status { font-size: 18px; font-weight: 600; line-height: 1.35; }
    .box.top.done { border-bottom-color: #0b6b57; }
    label { display: flex; flex-direction: column; gap: 2px; font-size: 12px; opacity: .85; margin: 6px 0; }
    select, input[type=number] { font: inherit; padding: 8px; border: 1px solid #c9ccd6; border-radius: 6px; background: transparent; color: inherit; }
    .opts { display: flex; flex-direction: column; gap: 4px; margin: 8px 0; }
    .opt { display: grid; grid-template-columns: auto 1fr auto; gap: 8px; align-items: start; padding: 6px 0; border-bottom: 1px solid rgba(128,128,128,.25); }
    .opt small { display: block; opacity: .7; }
    .price { white-space: nowrap; font-weight: 600; }
    .row { display: flex; gap: 8px; flex-wrap: wrap; margin: 8px 0; }
    button.act { font: inherit; padding: 12px 14px; border: 0; border-radius: 8px; background: #e11d48; color: #fff; cursor: pointer; }
    button.act.secondary { background: transparent; color: inherit; border: 1px solid #c9ccd6; }
    .update { margin: 8px 0 0; padding: 8px 10px; border-radius: 6px; background: #fde68a; color: #1c1917; }
    .update a { color: inherit; font-weight: 600; }
    pre { white-space: pre-wrap; margin: 8px 0 0; padding: 8px; border-radius: 6px; background: rgba(128,128,128,.12); max-height: 200px; overflow: auto; font: 13px/1.4 system-ui, sans-serif; }
  `;

  function ensure() {
    if (host && host.isConnected) return;
    host = document.createElement("div");
    host.id = "voyage-overlay";
    shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `<style>${CSS}</style><div class="box"><div class="bar"><strong>Voyage</strong><button class="x" type="button" aria-label="Cerrar">×</button></div><p class="status" role="status"></p><div class="body"></div></div>`;
    shadow.querySelector(".x").addEventListener("click", () => host.remove());
    document.documentElement.appendChild(host);
  }

  function status(text, isError, top) {
    ensure();
    shadow.querySelector(".box").classList.toggle("top", !!top);
    shadow.querySelector(".box").classList.toggle("done", top === "done");
    const el = shadow.querySelector(".status");
    el.textContent = text;
    el.className = "status" + (isError ? " error" : "");
    shadow.querySelector(".body").textContent = "";
  }

  function el(tag, props, children) {
    const node = Object.assign(document.createElement(tag), props || {});
    (children || []).forEach((c) => node.append(c));
    return node;
  }

  function results(run, note) {
    ensure();
    const body = shadow.querySelector(".body");
    body.textContent = "";
    const selected = new Set(run.hotels.slice(0, DEFAULT_SELECTED).map((h) => h.hotel_name));
    const state = { includeFlight: true };
    const say = (text, isError) => { const s = shadow.querySelector(".status"); s.textContent = text; s.className = "status" + (isError ? " error" : ""); };
    const unit = (h) => (h.price_basis === "per_person" ? " p/p" : "");
    const chosen = () => run.hotels.filter((h) => selected.has(h.hotel_name));
    const message = () => L.quoteMessage({
      destination: run.request.destinationShown, checkIn: run.request.checkIn, checkOut: run.request.checkOut, adults: run.request.adults,
      children: run.request.childAges.length, options: chosen(), mode: run.request.mode,
      flight: state.includeFlight ? run.flight : [],
    });

    say(`${run.hotels.length} opciones leídas.` + (run.request.mode === "packages" ? " En paquetes el precio es por persona." : "") + (run.flight_debug ? " No pude leer el vuelo: no lo incluyas en el mensaje." : "") + (note ? " " + note : ""));

    const list = el("div", { className: "opts" });
    const flightBox = el("input", { type: "checkbox", checked: true });
    const flightRow = el("label", { hidden: run.flight.length === 0 }, [el("span", {}, [flightBox, " Incluir el vuelo en el mensaje (referencia del portal: confirma que aplica al hotel elegido)"])]);
    const preview = el("pre");

    const refresh = () => {
      list.textContent = "";
      run.hotels.forEach((h) => {
        const box = el("input", { type: "checkbox", checked: selected.has(h.hotel_name) });
        box.addEventListener("change", () => { box.checked ? selected.add(h.hotel_name) : selected.delete(h.hotel_name); refresh(); });
        list.append(el("div", { className: "opt" }, [
          box,
          el("div", {}, [h.hotel_name + (h.stars ? " " + "★".repeat(h.stars) : ""), el("small", { textContent: h.board || "" })]),
          el("span", { className: "price", textContent: L.formatMoney(Math.round(h.price_client), h.price_currency) + unit(h) }),
        ]));
      });
      preview.textContent = chosen().length ? message() : "Marca al menos una opción.";
    };

    flightBox.addEventListener("change", () => { state.includeFlight = flightBox.checked; refresh(); });

    const copy = async (text, done) => {
      try { await navigator.clipboard.writeText(text); say(done); } catch (e) { say("No pude copiar; selecciona el texto de abajo y cópialo a mano.", true); }
    };
    const copyMessage = el("button", { className: "act", type: "button", textContent: "Copiar mensaje para el cliente" });
    copyMessage.addEventListener("click", () => chosen().length && copy(message(), "Mensaje copiado. Pégalo en WhatsApp."));
    const copyDiagnostic = el("button", { className: "act secondary", type: "button", textContent: "Copiar diagnóstico" });
    copyDiagnostic.addEventListener("click", () => copy(JSON.stringify({ request: run.request, url: run.url, count: run.hotels.length, hotels: run.hotels, flight: run.flight, flight_debug: run.flight_debug }, null, 2), "Diagnóstico copiado."));

    body.append(list, flightRow, el("div", { className: "row" }, [copyMessage, copyDiagnostic]), preview);
    refresh();
  }

  // A flight-only search: the options went to Voyage; here the agent only sees what was read (nothing to pick, the message is Voyage's).
  function flights(run, note) {
    ensure();
    const body = shadow.querySelector(".body");
    body.textContent = "";
    const s = shadow.querySelector(".status");
    s.textContent = `${run.flights.length} vuelos leídos.` + (note ? " " + note : "");
    s.className = "status";
    const list = el("div", { className: "opts" });
    run.flights.forEach((f) => list.append(el("div", { className: "opt" }, [
      el("div", {}, [f.legs.map((l) => `${l.airline} ${l.from} ${l.depart} → ${l.to} ${l.arrive}`).join(" · "), el("small", { textContent: f.legs[0].stops })]),
      el("span", { className: "price", textContent: L.formatMoney(Math.round(f.price_total), f.currency) }),
    ])));
    body.append(list);
  }

  // The fares of one flight: nothing to pick here, the message is Voyage's.
  function fares(run, note) {
    ensure();
    const body = shadow.querySelector(".body");
    body.textContent = "";
    const s = shadow.querySelector(".status");
    s.textContent = `${run.fares.items.length} tarifas leídas.` + (note ? " " + note : "");
    s.className = "status";
    const list = el("div", { className: "opts" });
    run.fares.items.forEach((f) => list.append(el("div", { className: "opt" }, [
      el("div", {}, [f.name, el("small", { textContent: [f.cabin, f.baggage.join(", ")].filter(Boolean).join(" · ") })]),
      el("span", { className: "price", textContent: f.extra ? "+" + L.formatMoney(Math.round(f.extra), run.fares.currency) : "incluida" }),
    ])));
    body.append(list);
  }

  // The quotation HotelDO made: its public address (no commission in it), and the total the portal showed against the one Voyage had said.
  function quote(run, note) {
    ensure();
    const body = shadow.querySelector(".body");
    body.textContent = "";
    const money = (n) => (typeof n === "number" ? L.formatMoney(Math.round(n), run.currency || "MXN") : "");
    const differs = typeof run.total === "number" && typeof run.expected === "number" && !L.totalsAgree(run.total, run.expected);
    const s = shadow.querySelector(".status");
    s.textContent = "Cotización de HotelDO lista." + (run.total ? ` Total del portal: ${money(run.total)}.` : "") + (differs ? ` Ojo: Voyage había dicho ${money(run.expected)}.` : "") + (note ? " " + note : "");
    s.className = "status" + (differs ? " error" : "");
    const link = el("a", { href: run.url, target: "_blank", rel: "noopener", textContent: run.url });
    const copy = el("button", { className: "act", type: "button", textContent: "Copiar enlace" });
    copy.addEventListener("click", async () => { try { await navigator.clipboard.writeText(run.url); s.textContent = "Enlace copiado."; } catch (e) { s.textContent = "No pude copiar; selecciona el enlace y cópialo a mano."; } });
    body.append(el("p", {}, [link]), el("div", { className: "row" }, [copy]));
  }

  // A newer signed version exists: a banner of its own (it survives the panel being redrawn) with the address that installs it; a tap on it is all Firefox needs.
  function updateBanner(info) {
    ensure();
    let banner = shadow.querySelector(".update");
    if (!banner) {
      banner = document.createElement("p");
      banner.className = "update";
      shadow.querySelector(".box").append(banner);
    }
    banner.textContent = "";
    banner.append(el("a", { href: info.url, textContent: `Actualizar la extensión a la versión ${info.version}` }));
  }

  // A small line under everything: the version of the extension and what its background is doing (the tone that keeps the browser awake), so a phone that does not do what the latest version does says why (2026-10-31).
  function footer(text) {
    ensure();
    let line = shadow.querySelector(".foot");
    if (!text) {   // nothing to say: the line goes away
      if (line) line.remove();
      return;
    }
    if (!line) {
      line = document.createElement("p");
      line.className = "foot";
      line.style.cssText = "margin:8px 0 0;font-size:13px;font-weight:600;color:#0b6b57";
      shadow.querySelector(".box").append(line);
    }
    line.textContent = text;
  }

  root.VoyageOverlay = { status, results, flights, fares, quote, updateBanner, footer };
})(typeof globalThis !== "undefined" ? globalThis : this);
