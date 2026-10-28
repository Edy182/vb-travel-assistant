// Runs at document_start on the portal. A search link looks like https://<agency>.e-agencias.com/#v=<token>.
// The fragment is kept in storage right away and removed from the address bar, because the portal's own scripts may rewrite
// the URL (or send the person to the login page) before the rest of the extension has loaded. The token is validated later.
(function () {
  const ext = typeof browser !== "undefined" ? browser : chrome;
  const match = /^#v=([A-Za-z0-9_-]{8,4000})$/.exec(location.hash);
  if (!match) return;
  try {
    ext.storage.local.set({ pendingLink: { token: match[1], at: Date.now() } });
    history.replaceState(null, "", location.pathname + location.search);
  } catch (e) {
    /* without storage the link cannot be followed; autorun.js finds nothing and stays quiet */
  }
})();
