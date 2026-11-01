// Chrome: the toolbar icon opens the side panel, which runs the search itself while it stays open.
// Firefox (Android has no side panel): the popup only asks; the search runs here and its state goes to storage, so the
// popup can be closed and reopened while the page loads.
// Both: the one-tap link posts what it read to Voyage from here (the page script asks; see `post-result`).
if (typeof importScripts === "function" && typeof VoyageLib === "undefined") importScripts("lib.js"); // the Chrome service worker has no manifest list of scripts

const ext = typeof browser !== "undefined" ? browser : chrome;

if (ext.sidePanel) {
  ext.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
} else if (typeof Runner !== "undefined") {
  let busy = false;
  const report = (text, isError) => ext.storage.local.set({ status: { text, isError: !!isError, at: Date.now() } });
  ext.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (!message || message.type !== "search") return false;
    if (busy) {
      sendResponse({ started: false });
      return false;
    }
    busy = true;
    report("Empezando…");
    // Android may stop an idle event page; an extension API call every few seconds counts as activity.
    const keepAlive = setInterval(() => { ext.runtime.getPlatformInfo().catch(() => {}); }, 10000);
    Runner.search(message.request, report)
      .then((run) => ext.storage.local.set({ lastRun: run, status: { text: Runner.doneText(run), isError: false, at: Date.now() } }))
      .catch((err) => report(err.message || String(err), true))
      .finally(() => { busy = false; clearInterval(keepAlive); });
    sendResponse({ started: true });
    return false;
  });
}

// Keeps the browser awake while a walk is in progress (document 55, 2026-10-31). Measured on Edgar's phone, Firefox for Android freezes a tab (its timers and workers too) a few seconds after the person leaves it, for
// 3+ minutes, with the screen on or off; a page that plays a soft, audible sound (a silent one did NOT help) kept running with the screen off. The sound is played HERE, not in the portal page: the walk changes page
// many times and a new page cannot start sound without a tap. It plays only while a job or a queue is in storage (`VoyageLib.walkActive`), at most MAX_MS after the last change, and never on Chrome (its worker has no audio).
const Awake = (() => {
  // Firefox: the event page plays it itself. A Chrome-style build without a side panel (Orion on an iPhone; Chrome desktop has the panel and does not need it): its service worker has no audio, so an offscreen page
  // (`offscreen.js`) plays it. NOT verified in Orion: it is the same tone that worked in Firefox for Android, asked of a browser that may not support the offscreen API (then nothing is promised to the person).
  const offscreenMode = typeof AudioContext === "undefined" && !ext.sidePanel && !!(ext.offscreen && ext.offscreen.createDocument);
  if (!offscreenMode && (ext.sidePanel || typeof AudioContext === "undefined" || typeof Audio === "undefined")) return null;
  const MAX_MS = 15 * 60 * 1000;
  let ctx = null, osc = null, element = null, timer = null, stopTimer = null, playing = false;
  let watch = { at: 0, reloads: 0 };   // the reloads this walk has made of a stalled portal tab (`VoyageLib.stalledTab`)
  async function startOffscreen() {
    const has = ext.runtime.getContexts ? (await ext.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] })).length > 0 : false;
    if (!has) await ext.offscreen.createDocument({ url: "offscreen.html", reasons: ["AUDIO_PLAYBACK"], justification: "A soft tone keeps the browser awake while Voyage makes a quotation in the portal." });
    const answer = await ext.runtime.sendMessage({ type: "voyage-tone", on: true });
    if (!answer || !answer.ok) throw new Error((answer && answer.error) || "the offscreen page did not answer");
  }
  function stopOffscreen() {
    try { ext.runtime.sendMessage({ type: "voyage-tone", on: false }).catch(() => {}); } catch (e) { /* ignore */ }
    try { ext.offscreen.closeDocument().catch(() => {}); } catch (e) { /* ignore */ }
  }
  async function watchdog() {
    try {
      const stored = await ext.storage.local.get(["job", "queue", "pendingLink"]);
      if (!VoyageLib.walkActive(stored, Date.now())) { watch = { at: 0, reloads: 0 }; return; }
      const tab = VoyageLib.stalledTab(stored, await ext.tabs.query({}), Date.now(), watch);
      if (tab) { watch = { at: Date.now(), reloads: watch.reloads + 1 }; await ext.tabs.reload(tab.id); }
    } catch (e) { /* the watch is a help, never a stop */ }
  }
  const note = (patch) => ext.storage.local.get("awake").then((got) => ext.storage.local.set({ awake: { ...(got.awake || {}), ...patch, at: Date.now() } })).catch(() => {});
  async function on() {
    if (!stopTimer) await note({ worked: false, error: null });
    clearTimeout(stopTimer);
    stopTimer = setTimeout(off, MAX_MS);
    if (osc || playing) return;
    if (offscreenMode) {
      try {
        await startOffscreen();
        playing = true;
        timer = setInterval(() => { ext.runtime.getPlatformInfo().catch(() => {}); watchdog(); }, 10000);
        await note({ on: true, worked: true });
      } catch (e) {
        await note({ on: false, worked: false, error: String((e && e.message) || e).slice(0, 120) });
        off(true);
      }
      return;
    }
    try {
      ctx = new AudioContext();
      osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = 220;
      gain.gain.value = 0.04;   // the level that was measured
      osc.connect(gain).connect(ctx.destination);
      osc.start();
      const dest = ctx.createMediaStreamDestination();
      gain.connect(dest);
      element = new Audio();
      element.srcObject = dest.stream;
      await element.play();
      try { navigator.mediaSession.metadata = new MediaMetadata({ title: "Voyage está cotizando", artist: "Puedes salir de esta pantalla" }); } catch (e) { /* optional */ }
      timer = setInterval(() => { ext.runtime.getPlatformInfo().catch(() => {}); watchdog(); }, 10000);   // the event page is kept from being stopped while it plays
      await note({ on: true, worked: true });
    } catch (e) {
      await note({ on: false, worked: false, error: String(e && e.message || e).slice(0, 120) });   // «the screen must stay open» is then the truth, and the page says so
      off(true);
    }
  }
  function off(keepNote) {
    clearTimeout(stopTimer); stopTimer = null; clearInterval(timer); timer = null;
    try { if (osc) osc.stop(); } catch (e) { /* already stopped */ }
    try { if (element) { element.pause(); element.srcObject = null; } } catch (e) { /* ignore */ }
    try { if (ctx) ctx.close(); } catch (e) { /* ignore */ }
    ctx = osc = element = null;
    watch = { at: 0, reloads: 0 };
    if (playing) { playing = false; stopOffscreen(); }
    if (!keepNote) note({ on: false });
  }
  // The tone starts the moment the link is tapped (`pendingLink`, written by job.js before the portal page even loads: a person who leaves right away used to leave before any job existed, and the page froze half
  // way: Edgar's search of 2026-10-31 18:19 was answered 36 minutes later) and it is NOT stopped between one step and the next: job, pending link and queue are replaced one by one, and a stop-start in those
  // milliseconds cannot restart sound from the background, so it stops only after GRACE_MS without any of them.
  const GRACE_MS = 90 * 1000;
  let graceTimer = null;
  async function sync() {
    const stored = await ext.storage.local.get(["job", "queue", "pendingLink"]);
    if (VoyageLib.walkActive(stored, Date.now())) {
      clearTimeout(graceTimer);
      graceTimer = null;
      await on();
    } else if ((osc || playing || stopTimer) && !graceTimer) {
      graceTimer = setTimeout(() => { graceTimer = null; sync().then(() => { if (!graceTimer && (osc || playing || stopTimer)) off(); }).catch(() => {}); }, GRACE_MS);
    }
  }
  ext.storage.onChanged.addListener((changes, area) => { if (area === "local" && (changes.job || changes.queue || changes.pendingLink)) sync().catch(() => {}); });
  return { sync };
})();

// The config of selectors (document 55): fetched from Voyage's own server only, from a portal tab's request, kept in storage with its time; the page scripts clean it again before using it.
ext.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || message.type !== "refresh-config") return false;
  const fromPortal = !!(sender && sender.tab && /^https:\/\/[a-z0-9-]+\.e-agencias\.com\//.test(sender.tab.url || ""));
  if (!fromPortal) { sendResponse({ ok: false }); return false; }
  fetch(VoyageLib.CALLBACK_ORIGINS[0] + "/extension/config.json", { cache: "no-store" })
    .then((r) => (r.ok ? r.text() : Promise.reject(new Error("status " + r.status))))
    .then((text) => {
      if (text.length > 20000) throw new Error("too big");
      return ext.storage.local.set({ config: { at: Date.now(), raw: JSON.parse(text) } });
    })
    .then(() => sendResponse({ ok: true }), () => sendResponse({ ok: false }));
  return true;
});

// The signed-in session of the portal tab that asks, to Voyage (document 55, portal_session.py): the cookies the browser would send to that tab's address, to the job's own callback only (the same allow-list as a result),
// with the job's own token. Only a portal tab may ask; the cookies are never kept here.
ext.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || message.type !== "export-session") return false;
  const tabUrl = (sender && sender.tab && sender.tab.url) || "";
  if (!/^https:\/\/[a-z0-9-]+\.e-agencias\.com\//.test(tabUrl) || !ext.cookies || typeof message.token !== "string" || !VoyageLib.allowedCallback(message.url, Number(message.job))) {
    sendResponse({ ok: false, status: 0 });
    return false;
  }
  const host = new URL(tabUrl).hostname;
  // Every cookie the portal's own tab would send (its host's and the ones of its parent domain), and no other subdomain's: the domain's cookies are listed, then the ones that do not apply to this host are dropped.
  // The probe (0.9.36): Orion on an iPhone handed over 3 cookies and none of the sign-in, so the same question is asked three ways and only the NAMES and flags are reported with the session, never a value.
  const meta = (list, how) => list.map((c) => ({ how, n: String(c.name || "").slice(0, 64), d: String(c.domain || "").slice(0, 80), h: !!c.httpOnly, s: !!c.secure }));
  const attempt = (query) => Promise.resolve().then(() => ext.cookies.getAll(query)).catch(() => []);
  const stores = Promise.resolve().then(() => (ext.cookies.getAllCookieStores ? ext.cookies.getAllCookieStores() : [])).then((s) => s.length).catch(() => null);
  Promise.all([attempt({ domain: "e-agencias.com" }), attempt({ url: tabUrl }), attempt({}), stores])
    .then(([byDomain, byUrl, every, storeCount]) => {
      const probe = { ua: String((typeof navigator !== "undefined" && navigator.userAgent) || ""), stores: storeCount,
        cookies: meta(byDomain, "domain").concat(meta(byUrl, "url"), meta(every.filter((c) => /e-agencias\.com$/.test(String(c.domain || ""))), "all"),
                                                  (Array.isArray(message.page) ? message.page : []).map((n) => ({ how: "page", n: String(n).slice(0, 64) }))) };
      // The cookies of the domain AND the ones the browser would send to the tab's own address, without repeats: Orion on an iPhone answers the domain question with 3 cookies (2026-11-01, Gisela's hand-over) and the
      // address question with 18, the sign-in ones among them (dss, loggedLevel1, wl_session); Firefox answers both alike, so the union is the same there.
      const seen = new Set();
      const all = byDomain.concat(byUrl).filter((c) => { const key = [c.name, c.domain, c.path].join("|"); if (seen.has(key)) return false; seen.add(key); return true; });
      return { all, probe };
    })
    .then(({ all, probe }) => ({ cookies: all.filter((c) => { const d = String(c.domain || "").replace(/^\./, ""); return host === d || host.endsWith("." + d); }), probe }))
    .then(({ cookies, probe }) => fetch(message.url, { method: "POST", headers: { Authorization: "Bearer " + message.token, "Content-Type": "application/json", "X-Voyage-Extension": String((ext.runtime.getManifest() || {}).version || "") },
      body: JSON.stringify({ ok: true, probe, cookies: cookies.map((c) => ({ name: c.name, value: c.value, domain: c.domain, path: c.path, secure: c.secure, httpOnly: c.httpOnly, sameSite: c.sameSite, expirationDate: c.expirationDate })) }) }))
    .then((r) => sendResponse({ ok: r.ok, status: r.status }))
    .catch(() => sendResponse({ ok: false, status: 0 }));
  return true;
});

// Posts a result to Voyage. Only a portal tab may ask, and only for the results route of a job on Voyage's own server
// (the allowlist is `VoyageLib.allowedCallback`; the manifest's host permission is the second lock).
ext.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || message.type !== "post-result") return false;
  const fromPortal = !!(sender && sender.tab && /^https:\/\/[a-z0-9-]+\.e-agencias\.com\//.test(sender.tab.url || ""));
  const job = /\/api\/portal-quotes\/(\d+)\/results$/.exec(String(message.url || ""));
  if (!fromPortal || !job || typeof message.token !== "string" || !VoyageLib.allowedCallback(message.url, Number(job[1]))) {
    sendResponse({ ok: false, status: 0 });
    return false;
  }
  fetch(message.url, { method: "POST", headers: { Authorization: "Bearer " + message.token, "Content-Type": "application/json", "X-Voyage-Extension": String((ext.runtime.getManifest() || {}).version || "") }, body: JSON.stringify(message.payload) })
    .then((r) => (r.ok ? r.json().catch(() => null) : Promise.resolve(null)).then((body) => {
      // A search's answer may carry the one-tap payloads of the quotations to make next (document 55): only strings of the link alphabet, at most three.
      const followups = body && Array.isArray(body.followups) ? body.followups.filter((t) => typeof t === "string" && /^[A-Za-z0-9_-]{8,4000}$/.test(t)).slice(0, 3) : [];
      // The server may say a newer signed version exists (document 55): only a plain version and an address on Voyage's own server under /extension/ are passed on to the page.
      const update = body && body.update && typeof body.update === "object" && /^\d+\.\d+\.\d+$/.test(String(body.update.version))
        && typeof body.update.url === "string" && body.update.url.startsWith(VoyageLib.CALLBACK_ORIGINS[0] + "/extension/voyage-assistant-") && /\.xpi$/.test(body.update.url) && body.update.url.length < 160
        ? { version: String(body.update.version), url: body.update.url } : null;
      sendResponse({ ok: r.ok, status: r.status, followups, update });
    }))
    .catch(() => sendResponse({ ok: false, status: 0 }));
  return true; // the answer is asynchronous
});
