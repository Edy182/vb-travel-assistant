// The view: asks for the search, shows the results and builds the client message.
// Chrome (side panel) runs the search itself; Firefox (popup) asks the background page and follows its state in storage.
// Nothing here talks to any server: the only network traffic is the portal's own.
(function () {
  const ext = typeof browser !== "undefined" ? browser : chrome;
  const L = window.VoyageLib;
  const $ = (id) => document.getElementById(id);
  const DEFAULT_SELECTED = 5;
  const direct = !!ext.sidePanel; // Chrome side panel: stays open while the portal tab loads

  let run = null; // { request, url, hotels, flight, selected:Set }

  function status(text, isError) {
    const el = $("status");
    el.textContent = text;
    el.className = isError ? "error" : "";
  }

  function readRequest() {
    const checkIn = $("checkIn").value;
    const checkOut = $("checkOut").value;
    const adults = parseInt($("adults").value, 10) || 0;
    const childAges = $("children").value.split(",").map((s) => parseInt(s.trim(), 10)).filter(Number.isInteger);
    if (!L.isIsoDate(checkIn) || !L.isIsoDate(checkOut) || checkOut <= checkIn) throw new Error("Revisa las fechas: la salida debe ser después de la entrada.");
    if (adults < 1) throw new Error("Pon al menos un adulto.");
    return { mode: $("mode").value, destination: $("destination").value.trim(), origin: $("origin").value.trim(), checkIn, checkOut, adults, childAges };
  }

  async function search(event) {
    event.preventDefault();
    $("results").hidden = true;
    $("go").disabled = true;
    try {
      const request = readRequest();
      if (direct) {
        show(await window.Runner.search(request, status));
      } else {
        // Firefox: the background page runs it; its progress and result arrive through storage.onChanged.
        status("Empezando…");
        await ext.storage.local.remove("lastRun");
        const reply = await ext.runtime.sendMessage({ type: "search", request });
        if (reply && reply.started === false) throw new Error("Ya hay una búsqueda en curso. Espera a que termine.");
        return; // the button is re-enabled when the status says it finished
      }
    } catch (err) {
      status(err.message || String(err), true);
    }
    $("go").disabled = false;
  }

  function show(data) {
    run = { ...data, selected: new Set(data.hotels.slice(0, DEFAULT_SELECTED).map((h) => h.hotel_name)) };
    render();
    status(window.Runner.doneText(run));
  }

  function chosen() {
    return run.hotels.filter((h) => run.selected.has(h.hotel_name));
  }

  function money(amount, h) {
    return amount ? L.formatMoney(amount, h.price_currency) + (h.price_basis === "per_person" ? " p/p" : "") : "—";
  }

  function message() {
    const r = run.request;
    return L.quoteMessage({
      destination: r.destinationShown,
      checkIn: r.checkIn,
      checkOut: r.checkOut,
      adults: r.adults,
      children: r.childAges.length,
      options: chosen(),
      mode: r.mode,
      flight: $("includeFlight").checked ? run.flight : [],
    });
  }

  function render() {
    const rows = $("rows");
    rows.textContent = "";
    run.hotels.forEach((h) => {
      const tr = document.createElement("tr");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = run.selected.has(h.hotel_name);
      box.addEventListener("change", () => {
        box.checked ? run.selected.add(h.hotel_name) : run.selected.delete(h.hotel_name);
        preview();
      });
      const cells = [
        box,
        `${h.hotel_name}${h.stars ? " " + "★".repeat(h.stars) : ""}`,
        h.board || "—",
        money(h.price_base, h),
        money(h.commission_amount, h),
        money(h.price_client, h),
      ];
      cells.forEach((c, i) => {
        const td = document.createElement("td");
        if (i >= 3) td.className = "num" + (i < 5 ? " wide" : "");
        typeof c === "string" ? (td.textContent = c) : td.appendChild(c);
        tr.appendChild(td);
      });
      rows.appendChild(tr);
    });
    const hasFlight = run.flight.length > 0;
    $("flightRow").hidden = !hasFlight;
    $("flightNote").textContent = hasFlight ? "El portal lo muestra para la combinación seleccionada; confirma que aplica al hotel que escoja el cliente." : "";
    $("results").hidden = false;
    preview();
  }

  function preview() {
    $("preview").textContent = chosen().length ? message() : "Marca al menos una opción.";
  }

  async function copy(text, done) {
    try {
      await navigator.clipboard.writeText(text);
      status(done);
    } catch (e) {
      status("No pude copiar al portapapeles; selecciona el texto de abajo y cópialo a mano.", true);
    }
  }

  // Firefox: if the background page stops reporting mid-search, say so instead of leaving the last step on screen.
  let lastStatusAt = 0;
  setInterval(() => {
    if (direct || $("go").disabled === false || !lastStatusAt) return;
    if (Date.now() - lastStatusAt > 75000) {
      status("El segundo plano dejó de responder (Android pudo haberlo detenido). Cierra y vuelve a abrir la extensión y repite la búsqueda.", true);
      $("go").disabled = false;
    }
  }, 5000);

  // Firefox: follow the background page through storage (also when the popup is reopened mid-search).
  function follow(state) {
    if (state.status) {
      lastStatusAt = state.status.at || Date.now();
      status(state.status.text, state.status.isError);
      const finished = state.status.isError || /opciones leídas/.test(state.status.text);
      if (finished) $("go").disabled = false;
    }
    if (state.lastRun && (!run || run.url !== state.lastRun.url)) show(state.lastRun);
  }

  $("mode").addEventListener("change", () => { $("originRow").hidden = $("mode").value !== "packages"; });
  $("form").addEventListener("submit", search);
  $("includeFlight").addEventListener("change", () => { if (run) preview(); });
  $("copyMessage").addEventListener("click", () => run && chosen().length && copy(message(), "Mensaje copiado. Pégalo en WhatsApp."));
  $("copyDiagnostic").addEventListener("click", () => run && copy(JSON.stringify({ request: run.request, url: run.url, count: run.hotels.length, hotels: run.hotels, flight: run.flight }, null, 2), "Diagnóstico copiado."));

  try {
    ext.storage.local.get(["status", "lastRun"]).then((v) => {
      if (!direct && v) follow({ status: v.status && Date.now() - v.status.at < 10 * 60 * 1000 ? v.status : null, lastRun: v.lastRun });
    });
    if (!direct) {
      ext.storage.onChanged.addListener((changes) => {
        follow({ status: changes.status && changes.status.newValue, lastRun: changes.lastRun && changes.lastRun.newValue });
      });
    }
  } catch (e) { /* without storage a popup cannot follow the background page */ }
})();
