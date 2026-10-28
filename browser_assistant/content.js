// Runs inside the agent's own HotelDO tab (declared in the manifest, so no scripting API is needed: Firefox for Android
// does not document it). It answers the two requests the runner sends, using the functions of page_scripts.js.
(function () {
  const ext = typeof browser !== "undefined" ? browser : chrome;
  ext.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (!message || !message.cmd || !globalThis.VoyagePage) return false;
    if (message.cmd === "resolveCity") {
      globalThis.VoyagePage.resolveCity(message.hint, message.profile).then(sendResponse, (e) => sendResponse({ code: null, debug: String(e).slice(0, 160) }));
      return true; // the answer is asynchronous
    }
    if (message.cmd === "probe") {
      sendResponse(globalThis.VoyagePage.probe());
      return false;
    }
    if (message.cmd === "extract") {
      globalThis.VoyagePage.waitAndExtract(message.timeoutMs, { expect: message.expect, wantFlight: message.wantFlight }).then(sendResponse, (e) => sendResponse({ ok: false, reason: "error", hint: String(e), url: location.href }));
      return true;
    }
    return false;
  });
})();
