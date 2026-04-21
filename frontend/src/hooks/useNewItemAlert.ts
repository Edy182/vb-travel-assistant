"use client";

import { useEffect, useRef } from "react";
import { notifyAgent } from "@/lib/notify";

/**
 * Fires notifyAgent() whenever a polled list grows — used for the
 * "nueva solicitud" and "cliente respondió" alerts on the dashboard.
 *
 * Compares the current list of IDs against the previous snapshot.
 * - First load never fires (ref starts empty; we seed then bail).
 * - Subsequent polls: if any new ID appears, we fire once per poll
 *   with the first new item's label in the notification body.
 *
 * `getId` is passed so a caller can key on session_id (for conversations)
 * or option_id (for quotes). `buildBody` makes the notification body
 * (typically "Client name from Channel").
 */
export function useNewItemAlert<T>(
  items: T[] | undefined,
  opts: {
    title: string;
    getId: (item: T) => string;
    buildBody: (item: T) => string;
    /** When false, skip everything. Lets callers disable based on mute
     *  state without unmounting the hook. Default: true. */
    enabled?: boolean;
  },
): void {
  const seenRef = useRef<Set<string> | null>(null);
  const { title, getId, buildBody, enabled = true } = opts;

  useEffect(() => {
    if (!enabled) return;
    if (!items) return;
    const ids = new Set(items.map(getId).filter(Boolean));

    // First observation: just seed, don't fire (avoid spamming on
    // initial page load).
    if (seenRef.current === null) {
      seenRef.current = ids;
      return;
    }

    const prev = seenRef.current;
    const newOnes = items.filter((it) => {
      const id = getId(it);
      return id && !prev.has(id);
    });

    if (newOnes.length > 0) {
      const first = newOnes[0];
      notifyAgent({ title, body: buildBody(first) });
    }

    seenRef.current = ids;
  }, [items, title, getId, buildBody, enabled]);
}
