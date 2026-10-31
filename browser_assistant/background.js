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
