"use client";

/**
 * Minimal dashboard-notification helper.
 *
 * - playBeep(): short 2-tone chime via Web Audio API. No audio asset
 *   needed — generates the tone inline. Respects a user preference
 *   stored in localStorage so the agent can mute.
 * - notifyAgent({title, body}): plays the beep AND pops a native
 *   Notification when the tab is in the background (so the agent
 *   sees it even if looking at Chrome on another monitor).
 *
 * Browser autoplay policy: audio won't play until the user has
 * interacted with the page at least once. That's fine — once the
 * agent clicks anything on the dashboard, subsequent alerts play.
 * The helper catches and swallows any AudioContext errors so first
 * page load never throws.
 */

const MUTE_KEY = "voyage.alerts.muted";

export function isMuted(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem(MUTE_KEY) === "1";
  } catch {
    return false;
  }
}

export function setMuted(muted: boolean): void {
  if (typeof window === "undefined") return;
  try {
    if (muted) window.localStorage.setItem(MUTE_KEY, "1");
    else window.localStorage.removeItem(MUTE_KEY);
  } catch {
    /* ignore */
  }
}

type AudioContextCtor = typeof AudioContext;
interface WithWebkit {
  webkitAudioContext?: AudioContextCtor;
  AudioContext?: AudioContextCtor;
}

// Lazily instantiated so we don't spin up a context before the agent
// interacts with the page (which browsers forbid anyway).
let _ctx: AudioContext | null = null;
function getContext(): AudioContext | null {
  if (typeof window === "undefined") return null;
  if (_ctx) return _ctx;
  const w = window as unknown as WithWebkit;
  const Ctor = w.AudioContext || w.webkitAudioContext;
  if (!Ctor) return null;
  try {
    _ctx = new Ctor();
    return _ctx;
  } catch {
    return null;
  }
}

/** Short 2-tone chime (~350ms). Inline-generated via Web Audio API. */
export function playBeep(): void {
  if (isMuted()) return;
  const ctx = getContext();
  if (!ctx) return;
  try {
    const now = ctx.currentTime;
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0.0001, now);
    // Quick attack, slow decay so it's pleasant, not harsh.
    gain.gain.exponentialRampToValueAtTime(0.18, now + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.35);
    gain.connect(ctx.destination);

    const o1 = ctx.createOscillator();
    o1.type = "sine";
    o1.frequency.setValueAtTime(880, now); // A5
    o1.connect(gain);
    o1.start(now);
    o1.stop(now + 0.18);

    const o2 = ctx.createOscillator();
    o2.type = "sine";
    o2.frequency.setValueAtTime(1175, now + 0.14); // D6
    o2.connect(gain);
    o2.start(now + 0.14);
    o2.stop(now + 0.35);
  } catch {
    /* ignore audio errors — first-load autoplay block is expected */
  }
}

/** Show a browser Notification if the tab is hidden, else no-op. */
function maybeSystemNotify(title: string, body: string): void {
  if (typeof window === "undefined") return;
  if (document.visibilityState !== "hidden") return; // visible: the toast/UI change is enough
  if (!("Notification" in window)) return;
  if (Notification.permission !== "granted") return;
  try {
    new Notification(title, { body, icon: "/favicon.ico", silent: true });
  } catch {
    /* ignore */
  }
}

/** Ask for Notification permission once — call on first user interaction. */
export function requestNotifPermission(): void {
  if (typeof window === "undefined") return;
  if (!("Notification" in window)) return;
  if (Notification.permission === "default") {
    try { Notification.requestPermission().catch(() => {}); } catch { /* ignore */ }
  }
}

/** Play the chime AND (if the tab is hidden) pop a system notification. */
export function notifyAgent(opts: { title: string; body: string }): void {
  playBeep();
  maybeSystemNotify(opts.title, opts.body);
}
