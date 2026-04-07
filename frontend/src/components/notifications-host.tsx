"use client";

import { useEffect, useRef } from "react";
import { toast } from "sonner";
import { getMonitor, getNeedsAttention } from "@/lib/api";

// ────────────────────────────────────────────────────────────────────────────
// Notification host
// ────────────────────────────────────────────────────────────────────────────
//
// Why this lives in dashboard/layout.tsx:
//   - The user can navigate between Monitor, Errors, Admin etc. while a new
//     event arrives. We want the ping/toast to fire regardless of which page
//     they're on, so the polling has to live above the routes.
//
// What counts as "important":
//   - A NEW conversation that needs human attention (needs_human flag from
//     /api/needs-attention).
//   - A NEW conversation that is ready to be quoted (stage = esperando_precios
//     from /api/monitor).
//   - A NEW conversation with an error flag (from /api/monitor).
//
// "New" = the session_id wasn't in our localStorage seen-set the previous
// poll. We seed the seen-set on the very first poll so we don't ping for
// the entire backlog the first time the dashboard opens.
//
// Mute toggle and last-seen sets are persisted in localStorage so they
// survive page reloads.

const POLL_MS = 12000;
const SEEN_KEYS = {
  needsHuman: "voyage:notif:seen:needs_human",
  quoteReady: "voyage:notif:seen:quote_ready",
  error: "voyage:notif:seen:error",
} as const;
const MUTED_KEY = "voyage:notif:muted";
const PERM_PROMPTED_KEY = "voyage:notif:browser_perm_prompted";

function loadSet(key: string): Set<string> {
  if (typeof window === "undefined") return new Set();
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return new Set();
    return new Set(JSON.parse(raw) as string[]);
  } catch {
    return new Set();
  }
}

function saveSet(key: string, set: Set<string>) {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(key, JSON.stringify(Array.from(set)));
  } catch {
    /* quota exceeded — ignore */
  }
}

function isMuted(): boolean {
  if (typeof window === "undefined") return false;
  return window.localStorage.getItem(MUTED_KEY) === "1";
}

// Web Audio ping — synthesized so we don't ship an audio file.
let audioCtx: AudioContext | null = null;
function playPing() {
  if (typeof window === "undefined") return;
  if (isMuted()) return;
  try {
    if (!audioCtx) {
      const Ctx: typeof AudioContext | undefined =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!Ctx) return;
      audioCtx = new Ctx();
    }
    if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
    const t = audioCtx.currentTime;
    // Two short tones — pleasant "bip-bip"
    [880, 1320].forEach((freq, i) => {
      const osc = audioCtx!.createOscillator();
      const gain = audioCtx!.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, t + i * 0.18);
      gain.gain.exponentialRampToValueAtTime(0.18, t + i * 0.18 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + i * 0.18 + 0.18);
      osc.connect(gain).connect(audioCtx!.destination);
      osc.start(t + i * 0.18);
      osc.stop(t + i * 0.18 + 0.2);
    });
  } catch {
    /* audio blocked — ignore */
  }
}

// Browser Notification (only if permission was granted).
function fireBrowserNotification(title: string, body: string) {
  if (typeof window === "undefined") return;
  if (!("Notification" in window)) return;
  if (Notification.permission !== "granted") return;
  try {
    const n = new Notification(title, {
      body,
      icon: "/favicon.ico",
      tag: "voyage-" + Date.now(), // unique so they stack
    });
    // Focus the tab when the user clicks the notification
    n.onclick = () => {
      window.focus();
      n.close();
    };
  } catch {
    /* ignore */
  }
}

// Tab title flash. We append a "(N)" prefix while the tab is hidden and
// restore the original title when the user comes back.
let originalTitle: string | null = null;
let unreadCount = 0;
function bumpTitle() {
  if (typeof document === "undefined") return;
  if (document.visibilityState === "visible") return;
  if (originalTitle == null) originalTitle = document.title;
  unreadCount += 1;
  document.title = `(${unreadCount}) ${originalTitle}`;
}

function resetTitle() {
  if (typeof document === "undefined") return;
  if (originalTitle == null) return;
  document.title = originalTitle;
  unreadCount = 0;
  originalTitle = null;
}

// ────────────────────────────────────────────────────────────────────────────

interface QuoteRequest {
  destino?: string;
  fecha_ida?: string;
  fecha_vuelta?: string;
  adultos?: number;
  ninos?: number;
  edades_ninos?: number[];
  categoria_hotel?: string;
  tipo?: string;
  ciudad_salida?: string;
  preferencias?: string;
  nombre_cliente?: string;
}

interface ConvoMonitor {
  session_id: string;
  client_name: string;
  destino: string;
  stage: string;
  flags: Array<{ type: string }>;
  quote_requested_at?: string;
  quote_request?: QuoteRequest;
}

// ── Human-readable formatters ──────────────────────────────────────────────
//
// Quote-request changes are diffed at a *logical* field level, not the raw
// database column level. So `adultos`, `ninos`, and `edades_ninos` are
// grouped into one "viajeros" line, and `fecha_ida`/`fecha_vuelta` into
// one "fechas" line. We only emit a diff entry for groups whose formatted
// representation actually changed.

const MONTHS_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

function fmtDate(iso?: string): string {
  if (!iso) return "?";
  // Accept "YYYY-MM-DD" or full ISO
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return iso;
  const day = parseInt(m[3], 10);
  const month = MONTHS_ES[parseInt(m[2], 10) - 1] || "?";
  return `${day} ${month}`;
}

function fmtViajeros(qr: QuoteRequest): string {
  const adultos = qr.adultos ?? 0;
  const ninos = qr.ninos ?? 0;
  const edades = qr.edades_ninos ?? [];
  const adultosStr = adultos === 1 ? "1 adulto" : `${adultos} adultos`;
  if (ninos === 0) return `${adultosStr} sin niños`;
  const ninosStr = ninos === 1 ? "1 niño" : `${ninos} niños`;
  if (edades.length > 0) {
    return `${adultosStr} + ${ninosStr} (${edades.join(", ")} años)`;
  }
  return `${adultosStr} + ${ninosStr}`;
}

function fmtFechas(qr: QuoteRequest): string {
  const ida = qr.fecha_ida || "";
  const vuelta = qr.fecha_vuelta || "";
  if (!ida && !vuelta) return "sin definir";
  if (ida && !vuelta) return `desde el ${fmtDate(ida)}`;
  if (!ida && vuelta) return `hasta el ${fmtDate(vuelta)}`;
  return `${fmtDate(ida)} al ${fmtDate(vuelta)}`;
}

function fmtSimple(v: unknown): string {
  if (v == null || v === "") return "sin definir";
  return String(v);
}

// Each entry is a logical field with:
//  - read(qr): human-readable rendering used to detect a change
//  - describe(name, prev, curr): natural-language sentence shown in the
//    notification when this field changed. The customer's name is the
//    subject of the sentence ("Julián ya no quiere... ahora quiere...").
//
// Templates handle three cases via the helper buildSentence():
//  - Both prev and curr defined → "{name} ya no {action(prev)}, ahora {action(curr)}"
//  - Only curr defined → "{name} ahora {action(curr)}"
//  - Only prev defined → "{name} ya no {action(prev)}"

const UNSET = "sin definir";
const isSet = (s: string) => s && s !== UNSET;

function buildSentence(
  name: string,
  prev: string,
  curr: string,
  action: (val: string) => string
): string {
  const havePrev = isSet(prev);
  const haveCurr = isSet(curr);
  if (havePrev && haveCurr) return `${name} ya no ${action(prev)}, ahora ${action(curr)}`;
  if (haveCurr) return `${name} ahora ${action(curr)}`;
  if (havePrev) return `${name} ya no ${action(prev)}`;
  return `${name} actualizó los datos`;
}

const LOGICAL_FIELDS: Array<{
  read: (qr: QuoteRequest) => string;
  describe: (name: string, prev: string, curr: string) => string;
}> = [
  {
    read: fmtViajeros,
    // Viajeros never goes to "sin definir" — there are always at least
    // some adults — so the both-defined branch is the common case.
    describe: (name, prev, curr) =>
      `${name} ya no viaja como ${prev}, ahora viaja como ${curr}`,
  },
  {
    read: fmtFechas,
    describe: (name, prev, curr) =>
      buildSentence(name, prev, curr, (v) => `viaja del ${v}`),
  },
  {
    read: (qr) => fmtSimple(qr.destino),
    describe: (name, prev, curr) =>
      buildSentence(name, prev, curr, (v) => `quiere ir a ${v}`),
  },
  {
    read: (qr) => fmtSimple(qr.ciudad_salida),
    describe: (name, prev, curr) =>
      buildSentence(name, prev, curr, (v) => `sale desde ${v}`),
  },
  {
    read: (qr) => fmtSimple(qr.categoria_hotel),
    describe: (name, prev, curr) =>
      buildSentence(name, prev, curr, (v) => `busca hotel ${v}`),
  },
  {
    read: (qr) => fmtSimple(qr.tipo),
    describe: (name, prev, curr) =>
      buildSentence(name, prev, curr, (v) => `quiere ${v}`),
  },
  {
    read: (qr) => fmtSimple(qr.nombre_cliente),
    describe: (_name, prev, curr) =>
      isSet(prev) && isSet(curr)
        ? `Ahora se llama ${curr} (antes ${prev})`
        : isSet(curr)
          ? `Ahora se identifica como ${curr}`
          : `Quitó su nombre`,
  },
  {
    read: (qr) => fmtSimple(qr.preferencias),
    describe: (name) => `${name} actualizó sus preferencias`,
  },
];

function diffQuoteRequests(name: string, prev: QuoteRequest, curr: QuoteRequest): string[] {
  const diffs: string[] = [];
  for (const f of LOGICAL_FIELDS) {
    const a = f.read(prev);
    const b = f.read(curr);
    if (a !== b) diffs.push(f.describe(name, a, b));
  }
  return diffs;
}

interface NeedsAttention {
  session_id: string;
  client_name: string;
  reason: string;
}

export function NotificationsHost() {
  // Track first-poll-seeding so we don't ping for the entire backlog
  // on initial load (only ping for events that arrive AFTER the dashboard
  // is open).
  const seededRef = useRef(false);
  // Map of session_id -> previous monitor entry, kept across polls so we
  // can compute a field-level diff when quote_requested_at changes.
  const prevSnapshotRef = useRef<Map<string, ConvoMonitor>>(new Map());

  useEffect(() => {
    // Reset the title when the user focuses the tab
    function onVisible() {
      if (document.visibilityState === "visible") resetTitle();
    }
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, []);

  useEffect(() => {
    // Ask for browser notification permission once per browser, lazily.
    // We only prompt the first time we ever load the dashboard so we
    // don't nag the user on every visit.
    if (typeof window === "undefined") return;
    if (!("Notification" in window)) return;
    if (Notification.permission !== "default") return;
    if (window.localStorage.getItem(PERM_PROMPTED_KEY) === "1") return;
    window.localStorage.setItem(PERM_PROMPTED_KEY, "1");
    // Defer slightly so it doesn't fire on the very first paint
    const t = window.setTimeout(() => {
      Notification.requestPermission().catch(() => {});
    }, 1500);
    return () => window.clearTimeout(t);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function poll() {
      try {
        const [monitor, attention] = await Promise.all([
          getMonitor(false) as Promise<ConvoMonitor[]>,
          getNeedsAttention() as Promise<NeedsAttention[]>,
        ]);
        if (cancelled) return;

        const seenHuman = loadSet(SEEN_KEYS.needsHuman);
        // For quote-ready we key on `${session_id}|${quote_requested_at}`
        // so an updated quote on the same conversation re-fires. Each
        // new version stamps a new ISO timestamp on the backend.
        const seenQuote = loadSet(SEEN_KEYS.quoteReady);
        const seenError = loadSet(SEEN_KEYS.error);

        const quoteKey = (c: ConvoMonitor) =>
          `${c.session_id}|${c.quote_requested_at || ""}`;

        // Update the snapshot ref AFTER we read it for diffing.
        const prevSnapshot = prevSnapshotRef.current;
        const nextSnapshot = new Map<string, ConvoMonitor>();
        monitor.forEach((c) => nextSnapshot.set(c.session_id, c));

        // First poll: just seed the seen-sets and bail. We don't want to
        // re-notify for things that were already on screen when the
        // dashboard opened.
        if (!seededRef.current) {
          attention.forEach((a) => seenHuman.add(a.session_id));
          monitor.forEach((c) => {
            if (c.stage === "esperando_precios") seenQuote.add(quoteKey(c));
            if (c.flags.some((f) => f.type === "error")) seenError.add(c.session_id);
          });
          saveSet(SEEN_KEYS.needsHuman, seenHuman);
          saveSet(SEEN_KEYS.quoteReady, seenQuote);
          saveSet(SEEN_KEYS.error, seenError);
          prevSnapshotRef.current = nextSnapshot;
          seededRef.current = true;
          return;
        }

        // Diff: fire a notification for each new id in each category.
        const newHuman = attention.filter((a) => !seenHuman.has(a.session_id));
        // Quote events split into "brand-new" (we never had a quote for
        // this session before) vs "changed" (we had a previous quote and
        // it just got updated). The latter gets a louder, distinct toast.
        const quoteEvents = monitor.filter(
          (c) => c.stage === "esperando_precios" && !seenQuote.has(quoteKey(c))
        );
        const brandNewQuotes: ConvoMonitor[] = [];
        const changedQuotes: Array<{ convo: ConvoMonitor; diffs: string[] }> = [];
        for (const c of quoteEvents) {
          const previous = prevSnapshot.get(c.session_id);
          const previouslyHadQuote =
            previous && previous.quote_requested_at && previous.quote_requested_at !== "";
          if (previouslyHadQuote) {
            const name = c.client_name || "El cliente";
            const diffs = diffQuoteRequests(name, previous!.quote_request || {}, c.quote_request || {});
            changedQuotes.push({ convo: c, diffs });
          } else {
            brandNewQuotes.push(c);
          }
        }
        const newErrors = monitor.filter(
          (c) => c.flags.some((f) => f.type === "error") && !seenError.has(c.session_id)
        );

        const totalNew =
          newHuman.length + brandNewQuotes.length + changedQuotes.length + newErrors.length;
        if (totalNew > 0) {
          // Changed quotes get a double-strength ping (two pings 350ms apart)
          // so the user can tell by ear that something changed vs was new.
          if (changedQuotes.length > 0) {
            playPing();
            window.setTimeout(() => playPing(), 350);
          } else {
            playPing();
          }

          newHuman.forEach((a) => {
            const name = a.client_name || "Cliente";
            toast(`${name} pide hablar con un agente`, {
              description: a.reason || "Atencion humana requerida",
            });
            fireBrowserNotification("Cliente pide agente", `${name} - ${a.reason || ""}`);
            bumpTitle();
            seenHuman.add(a.session_id);
          });

          brandNewQuotes.forEach((c) => {
            const name = c.client_name || "Cliente";
            const dest = c.destino || "destino sin especificar";
            toast(`${name} listo para cotizar`, { description: dest });
            fireBrowserNotification("Listo para cotizar", `${name} - ${dest}`);
            bumpTitle();
            seenQuote.add(quoteKey(c));
          });

          changedQuotes.forEach(({ convo: c, diffs }) => {
            const name = c.client_name || "Cliente";
            // Top 2 changes go in the description; fall back to a generic
            // line if the snapshot diff produced nothing (shouldn't happen
            // in practice but the fallback makes the UX safer).
            const top = diffs.slice(0, 2);
            const more = diffs.length > 2 ? `  +${diffs.length - 2} más` : "";
            const description =
              top.length > 0
                ? top.join("  ·  ") + more
                : "El cliente actualizó los datos del viaje.";
            toast.warning(`⚠ Cambio en cotización de ${name}`, {
              description,
              duration: 12000,
            });
            fireBrowserNotification(
              `Cambio en cotización de ${name}`,
              top.join(" · ") || "El cliente actualizó los datos del viaje."
            );
            bumpTitle();
            seenQuote.add(quoteKey(c));
          });

          newErrors.forEach((c) => {
            const name = c.client_name || "Cliente";
            toast.error(`Error en conversacion`, { description: name });
            fireBrowserNotification("Error en conversacion", name);
            bumpTitle();
            seenError.add(c.session_id);
          });
          saveSet(SEEN_KEYS.needsHuman, seenHuman);
          saveSet(SEEN_KEYS.quoteReady, seenQuote);
          saveSet(SEEN_KEYS.error, seenError);
        }

        // Always update the snapshot ref so the next poll has the latest
        // baseline to diff against.
        prevSnapshotRef.current = nextSnapshot;
      } catch (e) {
        // Network blip — don't notify, don't crash. Try again next tick.
        console.error("notifications poll failed", e);
      }
    }

    poll();
    const interval = window.setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, []);

  return null;
}

// ── Mute state external store ──────────────────────────────────────────────
// The sidebar reads the mute state via useSyncExternalStore (the React-19
// blessed way to read from a non-React data source). We notify subscribers
// via a custom event so a click in the sidebar refreshes any other readers
// without needing a global React context.

const MUTE_EVENT = "voyage:mute-changed";
const muteListeners = new Set<() => void>();

export function subscribeMuted(cb: () => void): () => void {
  muteListeners.add(cb);
  if (typeof window !== "undefined") {
    window.addEventListener(MUTE_EVENT, cb);
  }
  return () => {
    muteListeners.delete(cb);
    if (typeof window !== "undefined") {
      window.removeEventListener(MUTE_EVENT, cb);
    }
  };
}

// Imperative helpers exported for the bell-button toggle in the sidebar.
export function toggleMuted(): boolean {
  if (typeof window === "undefined") return false;
  const next = !isMuted();
  window.localStorage.setItem(MUTED_KEY, next ? "1" : "0");
  window.dispatchEvent(new Event(MUTE_EVENT));
  return next;
}

// Snapshot reader for useSyncExternalStore. Returns the current mute state.
// During SSR there's no localStorage so we return a stable false.
export function getMutedSnapshot(): boolean {
  return isMuted();
}

export function getMutedServerSnapshot(): boolean {
  return false;
}

// Legacy alias kept so older callers still work; prefer the snapshot pair.
export function getMuted(): boolean {
  return isMuted();
}

export async function requestNotificationPermission(): Promise<NotificationPermission> {
  if (typeof window === "undefined") return "denied";
  if (!("Notification" in window)) return "denied";
  if (Notification.permission !== "default") return Notification.permission;
  try {
    return await Notification.requestPermission();
  } catch {
    return "denied";
  }
}
