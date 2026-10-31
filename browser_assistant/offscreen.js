// The page that plays the soft tone for a browser whose background has no audio (the Chrome build's service worker): it is opened by `Awake` in background.js with the reason AUDIO_PLAYBACK and plays the same tone
// that was measured on a phone (220 Hz, gain 0.04, an <audio> fed by a MediaStream) while a quotation walk runs (document 55, 2026-10-31). It does nothing else.
const ext = typeof browser !== "undefined" ? browser : chrome;
let ctx = null, osc = null, element = null;

function stop() {
  try { if (osc) osc.stop(); } catch (e) { /* already stopped */ }
  try { if (element) { element.pause(); element.srcObject = null; } } catch (e) { /* ignore */ }
  try { if (ctx) ctx.close(); } catch (e) { /* ignore */ }
  ctx = osc = element = null;
}

async function start() {
  if (osc) return;
  ctx = new AudioContext();
  osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.frequency.value = 220;
  gain.gain.value = 0.04;
  osc.connect(gain).connect(ctx.destination);
  osc.start();
  const dest = ctx.createMediaStreamDestination();
  gain.connect(dest);
  element = new Audio();
  element.srcObject = dest.stream;
  await element.play();
  try { navigator.mediaSession.metadata = new MediaMetadata({ title: "Voyage está cotizando", artist: "Puedes salir de esta pantalla" }); } catch (e) { /* optional */ }
}

ext.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || message.type !== "voyage-tone") return false;
  if (sender && sender.id && sender.id !== ext.runtime.id) return false;
  if (message.on) start().then(() => sendResponse({ ok: true }), (e) => { stop(); sendResponse({ ok: false, error: String((e && e.message) || e).slice(0, 120) }); });
  else { stop(); sendResponse({ ok: true }); }
  return true;
});
