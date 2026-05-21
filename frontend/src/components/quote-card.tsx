"use client";

import { useRef, useState, useEffect, useMemo } from "react";
import { motion, AnimatePresence } from "framer-motion";
import Link from "next/link";
import {
  Users,
  Plane,
  Star,
  Calendar,
  Sparkles,
  MessageSquare,
  RefreshCw,
  Bot,
  Loader2,
  Copy,
  Check,
  X,
  GitCompare,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { QuoteForm, type QuoteFormHandle, matchProvider } from "@/components/quote-form";
import { triggerSupplierSearch, stopSupplierSearch } from "@/lib/api";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

// ────────────────────────────────────────────────────────────────────────────
// Per-quote card. Holds:
//   - the customer's quote_request rendered in the header
//   - the auto-fetched supplier suggestions (if any)
//   - the manual QuoteForm with a ref so a click on a suggestion's
//     "Usar esta opción" pre-fills it without lifting state up
//
// Why a separate component instead of inlining in the Pendientes page:
// each card needs its own QuoteForm ref. Creating refs inside a .map() in
// the parent is awkward; extracting one component per card is cleaner and
// also keeps the Pendientes page readable.
// ────────────────────────────────────────────────────────────────────────────

export interface SupplierRoom {
  // The real TravelInn scraper (browser_agent.py _dom_extract_rooms) uses
  // `room_type` as the label and `board` for the meal plan. Older mock /
  // travelgatex paths use `name` or `description`. Accept all of them.
  room_type?: string;
  name?: string;
  description?: string;
  board?: string;
  price?: number;
  price_total?: number;
  cancellation?: string;
  refundable?: boolean;
  badge?: string;
}

export interface SupplierFlightLeg {
  direction?: "ida" | "vuelta" | string;
  airline?: string;
  departure_time?: string;
  arrival_time?: string;
  stops?: number;
  departure_airport?: string;
  arrival_airport?: string;
  route?: string;
  // Per-person package price for the package WITH this flight selected.
  // The scraper extracts this from .flightCard__price--value on TravelInn's
  // 'Cambiar vuelo' screen — different flights cost different amounts
  // because the package is "hotel + this specific flight".
  package_price?: number;
  duration?: string;
  // True when this leg is the one currently picked by the portal (the
  // combo that produced the shown package total). Used as the baseline
  // for delta calculations on flight swaps.
  selected?: boolean;
  // Portal-verified per-person package total WITH this leg selected,
  // captured by the Xiinbal scraper at search time by actually clicking
  // each alternative on the vmash page and reading the recomputed
  // sidebar price. When present, the frontend uses this as the exact
  // baseline for swap deltas (no Aprox badge) instead of compounding
  // the raw card price with tax rounding.
  portal_total_per_person?: number;
  // Placeholder copy when the provider confirms a flight is included
  // but hasn't exposed the itinerary yet ("Vuelo incluido en precio…").
  // Rendered as a single info line in place of the leg pill.
  note?: string;
  // HotelDO-only (so far): every cluster in the picker is a different
  // package bundle with its own total. Populated by the popup-path
  // scraper. `cluster_price` is the total for this leg's cluster,
  // `cluster_price_delta` is the diff vs the committed cluster's
  // total — lets the banner expansion preview "if I switch to this
  // flight the quote moves by X" without re-running the search.
  cluster_idx?: number;
  cluster_price?: number;
  cluster_currency?: string;
  cluster_price_delta?: number;
}

export interface SupplierResult {
  hotel_name?: string;
  hotel_code?: string;
  board?: string;
  price_per_person?: number;
  price_per_night?: number;
  price_total?: number;
  price_currency?: string;
  rooms?: SupplierRoom[] | string[];
  recommended_room?: SupplierRoom;
  flight_details?: SupplierFlightLeg[];
  // Populated by browser_agent.py's "second pass" Cambiar-vuelo loop —
  // contains every flight option the portal offers per hotel, ida + vuelta.
  // Empty / undefined when the search was hotels-only or the second pass
  // was skipped.
  all_flight_options?: SupplierFlightLeg[];
  supplier?: string;
  stars?: number;
  zone?: string;
  badge?: string;
  highlights?: string;
  nights?: number;
  airline?: string;
  flight_included?: boolean;
  option_id?: string;
  rank?: number;
  value_score?: number;
  recommendation?: string;
  alternatives?: { supplier: string; price_total: number; price_currency: string; board?: string }[];
  // True when the client asked for a specific origin airport (e.g. AICM)
  // but this supplier's portal returned a flight from a different airport
  // in the same metro area (e.g. NLU/AIFA or TLC/Toluca). Surfaced in
  // the UI as a yellow badge so the agent can warn the client.
  origin_mismatch?: boolean;
  return_mismatch?: boolean;
  return_predawn?: boolean;
  // HotelDO renders a "No hay paquetes" banner when the portal has no
  // flight+hotel combo for the search (typically dates too far out or
  // unusual route). Row still shows hotel price but no flight info.
  // Surfaced as a pill so the agent doesn't quote it as a package.
  no_package_available?: boolean;
  // Debug field — populated by intelligence.process_results when this
  // row didn't survive the dedup/rank pipeline. Surfaced in the
  // "Detalle por proveedor" panel next to the "descartado" label so
  // the agent can see why a hotel was dropped.
  discarded_reason?: string;
  // True when the scraper had to force-swap the default flight combo
  // (e.g. via Xiinbal's picker-page airport filter). The MEX flights
  // are correct but the hotel total is still computed against the
  // portal's default NLU combo — off by ~10-15%. Shows a warning and
  // flips the form badge to ≈ Aprox so the agent verifies before
  // quoting.
  price_approximate?: boolean;
  provider_count?: number;
  flight_only?: boolean;
  // Deep link back to TravelInn's "Cambiar vuelo" screen for this hotel,
  // captured during the scraper's second pass. Lets the agent finalize
  // baggage / combo selection on TravelInn directly when the in-app
  // picker isn't enough.
  travelinn_url?: string;
  // TravelInn's own "Paquete más económico" suggestion for this hotel,
  // captured from the .mainPackageCard at the top of the Cambiar vuelo
  // screen. Pre-computed optimal flight pair + room + price.
  cheapest_combo?: {
    price_per_person?: number;
    airline?: string;
    room_type?: string;
    meal_plan?: string;
    ida_text?: string;
    vuelta_text?: string;
  };
}

export interface PendingQuote {
  session_id: string;
  quote_request: {
    destino: string;
    fecha_ida: string;
    fecha_vuelta: string;
    adultos: number;
    ninos: number;
    categoria_hotel: string;
    tipo: string;
    ciudad_salida: string;
    preferencias: string;
    nombre_cliente: string;
  };
  lead_status: string;
  supplier_status?: "searching" | "done" | "error" | null;
  supplier_results?: SupplierResult[];
  supplier_source?: string;
  supplier_searched_at?: string;
  // Debug/QA: raw scraper output before dedup + AI ranking. Rendered in
  // a collapsible panel while we're building trust in the pipeline.
  // Drop this (and the <details> block below) once we trust the ranker.
  supplier_stats?: {
    total_raw?: number;
    total_deduped?: number;
    total_ranked?: number;
    providers_searched?: string[];
    search_time_seconds?: number;
    errors?: string[];
    provider_raw_counts?: Record<string, number>;
  };
  // Live per-provider status emitted while a search is running so the
  // "Buscando opciones en..." chip row can hide failed providers and the
  // agent can decide whether to let it finish or click Detener early.
  supplier_provider_status?: Record<string, "pending" | "ok" | "failed">;
  supplier_raw?: {
    results?: SupplierResult[];
    errors?: string[];
    providers_searched?: string[];
    search_time_seconds?: number;
  };
}

function formatDate(d: string) {
  if (!d) return "";
  const months = ["", "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
  try {
    const [y, mo, da] = d.split("-").map(Number);
    return `${da} ${months[mo]} ${y}`;
  } catch {
    return d;
  }
}

function fmtPrice(n?: number) {
  if (n == null) return "—";
  return `$${Math.round(n).toLocaleString("es-MX")}`;
}

/**
 * Critical context for understanding prices in the agent panel:
 *
 * The TravelInn scraper extracts room.price_total from .tot-mainRate,
 * which on TravelInn IS the package total for ALL travelers and ALL
 * nights — not per-person, not per-room-per-night, the full party
 * package price. The legacy hotel.price_per_person field is set
 * equal to that same total for backward compat.
 *
 * Mexican travel agents quote PER-PERSON prices to customers
 * ("$11,587 por persona"), so the agent panel needs to show both:
 * the per-person figure (prominent) AND the package total (smaller,
 * for sanity-check). They're related by × travelers exactly.
 *
 * These two helpers compute both consistently from any "package
 * total" number, so every surface (card header, dropdown rows, form
 * fields) shows the same math.
 */
function packageToPerPerson(packageTotal?: number, travelers: number = 1): number | undefined {
  if (packageTotal == null || packageTotal <= 0) return undefined;
  if (travelers <= 1) return packageTotal;
  return Math.round(packageTotal / travelers);
}

function roomLabel(r?: SupplierRoom): string {
  if (!r) return "";
  // The real TravelInn scraper uses `room_type`. Older mock / travelgatex
  // paths might use `name` or `description`. Try them in order.
  return r.room_type || r.name || r.description || "";
}

function pickRoomLabel(opt: SupplierResult): string {
  // Prefer the AI-recommended room, then the first room. Rooms can be
  // either an array of objects (real scraper) or array of strings
  // (mock fallback / older format).
  const recLabel = roomLabel(opt.recommended_room);
  if (recLabel) return recLabel;
  const rooms = opt.rooms;
  if (rooms && rooms.length > 0) {
    const first = rooms[0];
    if (typeof first === "string") return first;
    return roomLabel(first);
  }
  return "";
}

function fmtFlightSummary(legs?: SupplierFlightLeg[]): string {
  if (!legs || legs.length === 0) return "";
  // Group by direction. Show airline once if both legs share it.
  const ida = legs.find((l) => l.direction === "ida") || legs[0];
  const vuelta = legs.find((l) => l.direction === "vuelta") || legs[1];
  const sameAirline = ida?.airline && vuelta?.airline && ida.airline === vuelta.airline;
  const fmtLeg = (l?: SupplierFlightLeg) => {
    if (!l) return "";
    const t = l.departure_time && l.arrival_time
      ? `${l.departure_time}→${l.arrival_time}`
      : "";
    const stops = l.stops === 0 ? " directo" : "";
    return [t, stops].filter(Boolean).join("");
  };
  const idaStr = fmtLeg(ida);
  const vueltaStr = fmtLeg(vuelta);
  if (sameAirline) {
    return [
      ida?.airline,
      idaStr && `ida ${idaStr}`,
      vueltaStr && `vuelta ${vueltaStr}`,
    ].filter(Boolean).join(" · ");
  }
  return [
    ida && `${ida.airline || ""} ida ${idaStr}`,
    vuelta && `${vuelta.airline || ""} vuelta ${vueltaStr}`,
  ].filter(Boolean).join(" · ");
}

// Format a single flight leg for the form's flight_schedule_ida or
// flight_schedule_vuelta input. Compact inline format like
// "06:00-10:30 MEX-CUN Directo". Airline is DROPPED here because
// the form now has a dedicated Aerolínea column next to each
// schedule — including airline in both places duplicates it and
// overflows the narrow schedule box.
function fmtLegForField(l?: SupplierFlightLeg): string {
  if (!l) return "";
  const time = l.departure_time && l.arrival_time
    ? `${l.departure_time}-${l.arrival_time}`
    : "";
  const route = l.route || (l.departure_airport && l.arrival_airport
    ? `${l.departure_airport}-${l.arrival_airport}`
    : "");
  const stops = l.stops === 0
    ? "Directo"
    : l.stops
      ? `${l.stops} esc.`
      : "";
  return [time, route, stops].filter(Boolean).join(" ");
}

// Split a flight_details list into the ida and vuelta legs that go into
// the form's two separate schedule fields.
function splitFlightLegs(legs?: SupplierFlightLeg[]): { ida: string; vuelta: string } {
  if (!legs || legs.length === 0) return { ida: "", vuelta: "" };
  const ida = legs.find((l) => (l.direction || "").includes("ida")) || legs[0];
  const vuelta = legs.find((l) => {
    const d = l.direction || "";
    return d.includes("vuelta") || d.includes("regreso");
  });
  return {
    ida: fmtLegForField(ida),
    vuelta: fmtLegForField(vuelta),
  };
}

// Compact one-line representation of a single flight leg for the dropdown
// row UI. Example: "ida · 06:00→11:30 · MEX-PUJ · directo".
function fmtSingleFlightLeg(l: SupplierFlightLeg): string {
  const dir = l.direction === "vuelta" ? "vuelta" : "ida";
  const time = l.departure_time && l.arrival_time
    ? `${l.departure_time}→${l.arrival_time}`
    : "";
  const route = l.route || (l.departure_airport && l.arrival_airport
    ? `${l.departure_airport}-${l.arrival_airport}`
    : "");
  const stops = l.stops === 0
    ? "directo"
    : l.stops
      ? `${l.stops} esc.`
      : "";
  return [dir, time, route, stops].filter(Boolean).join(" · ");
}


const ease = [0.23, 1, 0.32, 1] as const;

interface Props {
  quote: PendingQuote;
  index: number;
  onSubmitted: (sessionId: string) => void;
}

export function QuoteCard({ quote: q, index: i, onSubmitted }: Props) {
  const r = q.quote_request;
  const isWa = q.session_id.startsWith("wa_");
  const initials = (r.nombre_cliente || "C")[0].toUpperCase();
  const formRef = useRef<QuoteFormHandle>(null);

  // Local copy of supplier_status so a manual re-search updates the UI
  // immediately without waiting for the next poll cycle. The effect
  // below keeps it in sync with the prop so when the backend finishes
  // and the next poll arrives, the UI updates automatically without
  // needing a manual page refresh.
  const [localStatus, setLocalStatus] = useState(q.supplier_status);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    // Always reflect the latest supplier_status from the prop. When the
    // user clicks Re-buscar we set localStatus to "searching"
    // optimistically; the effect overwrites it as soon as the next poll
    // brings the real status back. Without this, the UI got stuck on
    // "Buscando..." forever after a refresh trigger.
    setLocalStatus(q.supplier_status);
    if (q.supplier_status === "done" || q.supplier_status === "error") {
      setRefreshing(false);
    }
  }, [q.supplier_status]);

  // While searching, cycle through the provider names so the agent sees
  // a reassuring "Buscando en TravelInn → Xiinbal → HotelDO..." loop.
  // Prefers live per-provider status (filters out failed ones); falls back
  // to the last-search providers_searched list, then a sensible default.
  const nice = (p: string) =>
    ({ travelinn: "TravelInn", xiinbal: "Xiinbal", hoteldo: "HotelDO", azabache: "Azabache" }[p.toLowerCase()] || p);
  const providerStatuses = useMemo(() => {
    const live = q.supplier_provider_status;
    if (live && Object.keys(live).length) {
      // Only show providers that are still actively searching. "ok" and
      // "failed" both mean the provider finished — failed ones should
      // disappear from the cycler, and "ok" ones likewise (their results
      // are already in the list so no need to keep spinning their name).
      return Object.entries(live)
        .filter(([, s]) => s === "pending")
        .map(([name, status]) => ({ name: nice(name), status }));
    }
    const fromStats = q.supplier_stats?.providers_searched || [];
    const fallback = fromStats.length ? fromStats : ["travelinn", "xiinbal", "hoteldo"];
    return fallback.map((name) => ({ name: nice(name), status: "pending" as const }));
  }, [q.supplier_provider_status, q.supplier_stats?.providers_searched]);
  const searchingProviders = useMemo(() => providerStatuses.map((p) => p.name), [providerStatuses]);
  const [providerIdx, setProviderIdx] = useState(0);
  useEffect(() => {
    if (localStatus !== "searching") return;
    const t = setInterval(() => setProviderIdx((i) => (i + 1) % Math.max(1, searchingProviders.length)), 1500);
    return () => clearInterval(t);
  }, [localStatus, searchingProviders.length]);

  // Per-hotel dropdown state. The string keys are the suggestion option_id
  // (or fallback index). When a key is in the set, that hotel's
  // habitaciones / vuelos panel is expanded.
  const [openRooms, setOpenRooms] = useState<Set<string>>(new Set());
  const [openFlights, setOpenFlights] = useState<Set<string>>(new Set());
  // Per-banner "what-if I switched flight" preview state. Two
  // independent slots per banner — ida and vuelta — so clicking one
  // direction doesn't clobber the other. Was previously a single
  // SupplierFlightLeg slot which caused the user-reported "se regresa"
  // bug: click ida → vuelta ring snapped back to banner default; click
  // vuelta → ida ring snapped back. With two slots each direction's
  // ring + delta is held independently and only changes when the agent
  // clicks something in that column.
  type BannerPreviewSlots = {
    ida?: SupplierFlightLeg;
    vuelta?: SupplierFlightLeg;
  };
  const [bannerPreview, setBannerPreview] = useState<
    Map<string, BannerPreviewSlots>
  >(new Map());

  // Per-option selection state for combined room + ida + vuelta pricing.
  //
  // Air+hotel packages on TravelInn are linear: room base + ida upgrade
  // + vuelta upgrade priced as independent line items. To compute the
  // correct combined per-person price for ANY (room, ida, vuelta)
  // combination we track three deltas independently per option card:
  //
  //   roomPerPerson      = chosen room's price_total / travelers
  //   idaFlightDelta     = chosen ida.package_price - cheapest ida.package_price
  //   vueltaFlightDelta  = chosen vuelta.package_price - cheapest vuelta.package_price
  //
  // Combined per-person displayed in the form:
  //   = roomPerPerson + idaFlightDelta + vueltaFlightDelta
  //
  // Picking the hotel header resets all three to baseline values.
  // Picking only ida updates idaFlightDelta and preserves vueltaFlightDelta.
  // Picking only vuelta updates vueltaFlightDelta and preserves idaFlightDelta.
  // Picking a room updates roomPerPerson and preserves both flight deltas.
  const [selections, setSelections] = useState<
    Record<
      string,
      {
        roomPerPerson?: number;
        idaFlightDelta?: number;
        vueltaFlightDelta?: number;
        // Bookkeeping for the Verified/Aproximado badge: which axes
        // has the agent touched away from TravelInn's default? At most
        // one axis touched still means the displayed price is a single
        // direct TravelInn data point — verified. Two or more axes
        // touched means we're composing pieces — aproximado.
        roomChanged?: boolean;
        idaChanged?: boolean;
        vueltaChanged?: boolean;
        // True when the last swap couldn't compute a real price delta
        // (e.g. Xiinbal alternative flights show no explicit price).
        // Forces the Aprox badge so the agent re-verifies against the
        // portal.
        priceDirty?: boolean;
      }
    >
  >({});

  // Phase 2: top-3 collapse + filter/sort. Default view shows top-3
  // AI-ranked options; rest hide behind a "Ver N opciones más" toggle.
  // Filter chips above the list narrow by supplier, board, AICM-only,
  // refundable.
  const [showAllOptions, setShowAllOptions] = useState(false);
  type SortMode = "rank" | "price-asc" | "civil-first";
  const [sortMode, setSortMode] = useState<SortMode>("rank");
  const [filterSuppliers, setFilterSuppliers] = useState<Set<string>>(new Set());
  const [filterBoards, setFilterBoards] = useState<Set<string>>(new Set());
  const [filterAicmOnly, setFilterAicmOnly] = useState(false);
  const [filterRefundableOnly, setFilterRefundableOnly] = useState(false);

  // Compare mode — set of option keys the agent has ticked to compare
  // side-by-side. Cap at 3 (matches "3 cotizaciones para el cliente").
  // When >= 2 we render a sticky bottom bar; when the agent clicks it
  // a 3-column dialog renders the picked options for copy-paste.
  const [comparedKeys, setComparedKeys] = useState<Set<string>>(new Set());
  const [compareOpen, setCompareOpen] = useState(false);
  function toggleCompared(key: string) {
    setComparedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else if (next.size < 3) next.add(key);
      return next;
    });
  }

  // Verified iff the displayed price is a single direct TravelInn
  // data point (cheapest combo, hotel header default, or exactly one
  // axis changed). Two or more axis changes = composition = aprox.
  function isVerified(sel?: {
    roomChanged?: boolean;
    idaChanged?: boolean;
    vueltaChanged?: boolean;
  }): boolean {
    if (!sel) return true;
    const touched =
      (sel.roomChanged ? 1 : 0) +
      (sel.idaChanged ? 1 : 0) +
      (sel.vueltaChanged ? 1 : 0);
    return touched <= 1;
  }

  // Baseline price for a direction. Prefers the flight marked as
  // `selected` (the combo that produced the current package total),
  // falling back to the cheapest one with a price. Returning the
  // SELECTED flight's price is what makes `new - baseline` a true
  // swap-delta even when alternatives are cheaper than the selected.
  function baselineForDirection(
    opt: SupplierResult,
    isVuelta: boolean,
  ): number {
    const flights = opt.all_flight_options || [];
    const sameDir = flights.filter((f) => {
      const d = f.direction || "ida";
      const v = d.includes("vuelta") || d.includes("regreso");
      return isVuelta ? v : !v;
    });
    // Prefer the portal-verified per-person total on the selected leg
    // when the scraper managed to click through and record it. That's
    // the exact Xiinbal number — deltas against it match the portal
    // to the MXN. Falls back to the raw per-leg package_price, then
    // to min-of-alternatives, so older cached searches still work.
    const selected = sameDir.find((f) => f.selected);
    if (selected?.portal_total_per_person) {
      return selected.portal_total_per_person;
    }
    if (selected && typeof selected.package_price === "number") {
      return selected.package_price;
    }
    const prices = sameDir
      .map((f) => f.package_price)
      .filter((p): p is number => typeof p === "number" && p > 0);
    return prices.length > 0 ? Math.min(...prices) : 0;
  }

  function baselineIdaPrice(opt: SupplierResult): number {
    return baselineForDirection(opt, false);
  }
  function baselineVueltaPrice(opt: SupplierResult): number {
    return baselineForDirection(opt, true);
  }

  function fmtMoneyStr(n?: number): string {
    if (n == null || !isFinite(n) || n <= 0) return "";
    return "$" + Math.round(n).toLocaleString("es-MX");
  }

  function toggleRooms(key: string) {
    setOpenRooms((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }
  function toggleFlights(key: string) {
    setOpenFlights((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  // Suggestions come from the parent's polling; just read them. We don't
  // mirror them in local state — when the parent re-fetches and the
  // status flips to "done", new results will arrive on the next render.
  const suggestions = q.supplier_results || [];
  const status = localStatus ?? q.supplier_status ?? null;
  // Show suggestions whenever we actually have them — including when status
  // is "error" (a partial-success run where one provider crashed but others
  // returned data). Previously this required status==="done" and the agent
  // saw nothing on partial failures even though 15 ranked results existed.
  const hasSuggestions = (status === "done" || status === "error") && suggestions.length > 0;

  // Total traveler count for per-person price calculation. The scraper
  // stores room.price_total as the TOTAL package price (all travelers
  // combined, room + flight); we divide by travelers to get the
  // displayed per-person value. Mirrors dev branch behavior.
  const totalTravelers = (r.adultos || 0) + (r.ninos || 0) || 1;

  // Compose the notes field from board + cancellation + zone joined
  // with " - ", same as the dev branch did.
  function composeNotes(opt: SupplierResult, room?: SupplierRoom): string {
    const parts: string[] = [];
    const board = room?.board || opt.board;
    if (board) parts.push(board);
    if (room?.cancellation) parts.push(room.cancellation);
    if (opt.zone) parts.push(opt.zone);
    return parts.join(" - ");
  }

  // Compute a numeric per-person value from a room (room.price_total
  // is the party package total — divide by travelers).
  function roomToPerPerson(room?: SupplierRoom): number | undefined {
    if (!room?.price_total || room.price_total <= 0) return undefined;
    return totalTravelers > 1
      ? Math.round(room.price_total / totalTravelers)
      : room.price_total;
  }

  // Numeric per-person fallback chain matching pricePerPerson() above.
  function optToPerPerson(opt: SupplierResult, room?: SupplierRoom): number | undefined {
    const raw = room?.price_total
      || opt.price_per_person
      || opt.price_per_night
      || 0;
    if (raw <= 0) return undefined;
    return totalTravelers > 1 ? Math.round(raw / totalTravelers) : raw;
  }

  function handleUse(
    option: SupplierResult,
    preview?: {
      ida?: SupplierFlightLeg;
      vuelta?: SupplierFlightLeg;
      delta?: number;
      approximate?: boolean;
    },
  ) {
    // Pick the AI-recommended room if present, else the first room.
    const rec = option.recommended_room;
    const room: SupplierRoom = rec && rec.room_type
      ? rec
      : (option.rooms && option.rooms.length > 0 && typeof option.rooms[0] === "object"
        ? (option.rooms[0] as SupplierRoom)
        : {});

    const roomName = roomLabel(room);
    const hotelLabel = roomName
      ? `${option.hotel_name || ""} - ${roomName}`
      : option.hotel_name || "";

    // Airline from the first leg of flight_details (or top-level fallback).
    const firstLeg = option.flight_details?.[0];
    const airline = firstLeg?.airline || option.airline || "";

    let { ida: idaStr, vuelta: vueltaStr } = splitFlightLegs(option.flight_details);
    let airlineIda = airline;
    let airlineVuelta = airline;

    // Two-slot preview: each direction overrides its own form field
    // independently. The OTHER direction keeps the banner default.
    // Without this, the form would quote the previewed total against
    // banner-default flight times — and the agent would send the
    // client a price + schedule that don't correspond.
    if (preview?.ida) {
      idaStr = fmtLegForField(preview.ida);
      airlineIda = preview.ida.airline || airlineIda;
    }
    if (preview?.vuelta) {
      vueltaStr = fmtLegForField(preview.vuelta);
      airlineVuelta = preview.vuelta.airline || airlineVuelta;
    }

    // Reset selections for this card to recommended-room baseline +
    // combined preview delta. The delta was already resolved by the
    // caller (single-cluster exact when both legs share a cluster, or
    // sum-of-deltas approximate when they don't) so we just divide
    // by totalTravelers to get the per-person form-field number.
    const optionId = option.option_id || "";
    const baselineRoom = optToPerPerson(option, room) || 0;
    const previewDeltaPerPerson =
      typeof preview?.delta === "number" && preview.delta !== 0
        ? Math.round(preview.delta / totalTravelers)
        : 0;
    const previewedRoom = baselineRoom + previewDeltaPerPerson;
    if (optionId) {
      setSelections((prev) => ({
        ...prev,
        [optionId]: {
          roomPerPerson: previewedRoom,
          idaFlightDelta: 0,
          vueltaFlightDelta: 0,
          roomChanged: false,
          idaChanged: false,
          vueltaChanged: false,
        },
      }));
    }

    formRef.current?.addOption({
      provider: matchProvider(option.supplier),
      hotel: hotelLabel,
      price_per_person: fmtMoneyStr(previewedRoom),
      flight_airline: airlineIda,
      flight_airline_vuelta: airlineVuelta,
      flight_schedule_ida: idaStr,
      flight_schedule_vuelta: vueltaStr,
      notes: composeNotes(option, room),
      // Verified only when the hotel header price truly came from
      // the portal for the shown combo. Scraper-side approximation
      // (price_approximate=true) AND preview-side approximation
      // (preview.approximate=true, meaning the agent combined an ida
      // + vuelta from different clusters) both flip this to false so
      // the agent reconfirms the price in the portal before sending.
      // An exact single-cluster preview leaves verified as-is.
      verified: !option.price_approximate && !preview?.approximate,
    });
  }

  // Per-room Usar: update the room baseline for this option's selection
  // state, then push (room + ida + vuelta deltas) to the form. Both
  // flight deltas are preserved so the agent's flight upgrades stay
  // applied across room changes.
  function handleUseRoom(option: SupplierResult, room: SupplierRoom) {
    const optionId = option.option_id || "";
    const newRoomPP = roomToPerPerson(room) || 0;
    const prevSel = (optionId && selections[optionId]) || {};
    const idaDelta = prevSel.idaFlightDelta || 0;
    const vueltaDelta = prevSel.vueltaFlightDelta || 0;

    const nextSel = {
      roomPerPerson: newRoomPP,
      idaFlightDelta: idaDelta,
      vueltaFlightDelta: vueltaDelta,
      roomChanged: true,
      idaChanged: !!prevSel.idaChanged,
      vueltaChanged: !!prevSel.vueltaChanged,
    };
    if (optionId) {
      setSelections((prev) => ({ ...prev, [optionId]: nextSel }));
    }

    const roomName = roomLabel(room);
    const hotelLabel = roomName
      ? `${option.hotel_name || ""} - ${roomName}`
      : option.hotel_name || "";
    formRef.current?.updateLastOption({
      hotel: hotelLabel,
      provider: matchProvider(option.supplier),
      price_per_person: fmtMoneyStr(newRoomPP + idaDelta + vueltaDelta),
      notes: composeNotes(option, room),
      // Verified iff at most ONE axis is touched (single direct
      // TravelInn data point). Two or more axes touched = composition.
      verified: isVerified(nextSel),
    });
  }

  // Per-flight Usar: update either idaFlightDelta or vueltaFlightDelta
  // depending on the leg's direction, preserving the other axis. The
  // delta is the chosen flight's per-person price minus the CHEAPEST
  // flight in the same direction — that's TravelInn's baseline for
  // each direction independently, so picking the cheapest of either
  // adds zero and any upgrade adds a positive delta on top.
  function handleUseFlight(opt: SupplierResult, leg: SupplierFlightLeg) {
    const direction = leg.direction || "ida";
    const isVuelta = direction.includes("vuelta") || direction.includes("regreso");
    const formatted = fmtLegForField(leg);

    const optionId = opt.option_id || "";
    const baseline = isVuelta
      ? baselineVueltaPrice(opt)
      : baselineIdaPrice(opt);
    // If both the chosen leg and the baseline have real prices, use the
    // signed delta (picking a cheaper alternative SHOULD lower the total).
    // If the chosen leg has no price (common on Xiinbal alternatives that
    // only show a "Seleccionar" button without a visible amount), keep
    // the previous delta so the flight info updates but the price stays
    // where it was and the form flips to Aprox for the agent to verify.
    // Baseline may legitimately be 0 when the selected leg in this
    // direction has no displayed price (Xiinbal vuelta pattern: selected
    // shows "Seleccionado", alternatives show "+ $X MXN"). Accept it as
    // long as the baseline came from a `selected`-flagged leg.
    const sameDir = (opt.all_flight_options || []).filter((f) => {
      const d = f.direction || "ida";
      const v = d.includes("vuelta") || d.includes("regreso");
      return isVuelta ? v : !v;
    });
    const baselineIsReal = sameDir.some((f) => f.selected) || baseline > 0;
    // Use the portal-verified per-person total when the scraper
    // recorded one for this specific alt (Xiinbal reprice loop); that
    // gives Xiinbal-exact deltas with no tax drift. Otherwise fall
    // back to the raw package_price. `portalExact` gates whether we
    // keep the Verified badge after the swap.
    const legPortal = leg.portal_total_per_person;
    const legPrice = typeof legPortal === "number" && legPortal > 0
      ? legPortal
      : (typeof leg.package_price === "number" ? leg.package_price : undefined);
    const portalExact = typeof legPortal === "number" && legPortal > 0;
    const hasUsablePrice =
      typeof legPrice === "number" &&
      legPrice >= 0 &&
      baselineIsReal;
    const newDelta = hasUsablePrice
      ? Math.round((legPrice as number) - baseline)
      : (isVuelta
          ? (selections[optionId]?.vueltaFlightDelta ?? 0)
          : (selections[optionId]?.idaFlightDelta ?? 0));

    const prevSel = (optionId && selections[optionId]) || {};
    // If the agent never clicked Usar on the hotel/room, fall back to
    // optToPerPerson as the room baseline so the price still computes.
    const roomPP = prevSel.roomPerPerson != null
      ? prevSel.roomPerPerson
      : (optToPerPerson(opt) || 0);
    const idaDelta = isVuelta ? (prevSel.idaFlightDelta || 0) : newDelta;
    const vueltaDelta = isVuelta ? newDelta : (prevSel.vueltaFlightDelta || 0);

    // Mark the direction changed so the form flips to Aprox when the
    // agent composes a non-default combo (and explicitly unreliable
    // when we couldn't compute a real delta for this swap).
    const nextSel = {
      roomPerPerson: roomPP,
      idaFlightDelta: idaDelta,
      vueltaFlightDelta: vueltaDelta,
      roomChanged: !!prevSel.roomChanged,
      idaChanged: isVuelta ? !!prevSel.idaChanged : true,
      vueltaChanged: isVuelta ? true : !!prevSel.vueltaChanged,
      // Only mark priceDirty when the swap had NO usable price AND
      // no portal-exact verification — a portal-verified swap should
      // stay Verified even though an axis was touched.
      priceDirty: (!hasUsablePrice && !portalExact)
        || !!(prevSel as { priceDirty?: boolean }).priceDirty,
    };
    if (optionId) {
      setSelections((prev) => ({ ...prev, [optionId]: nextSel }));
    }

    const partial: {
      flight_airline?: string;
      flight_airline_vuelta?: string;
      flight_schedule_ida?: string;
      flight_schedule_vuelta?: string;
      price_per_person?: string;
      verified?: boolean;
    } = {
      verified: isVerified(nextSel) && !nextSel.priceDirty,
    };
    if (isVuelta) {
      partial.flight_airline_vuelta = leg.airline || "";
      partial.flight_schedule_vuelta = formatted;
    } else {
      partial.flight_airline = leg.airline || "";
      partial.flight_schedule_ida = formatted;
    }
    const combined = roomPP + idaDelta + vueltaDelta;
    if (combined > 0) {
      partial.price_per_person = fmtMoneyStr(combined);
    }
    formRef.current?.updateLastOption(partial);
  }

  // One-click "use TravelInn's suggested cheapest combo" — fills the
  // form with the data from .mainPackageCard. Resets selection state
  // for this card too, so subsequent room/flight tweaks compose
  // correctly on top of it.
  function handleUseCheapestCombo(option: SupplierResult) {
    const combo = option.cheapest_combo;
    if (!combo) return;

    const optionId = option.option_id || "";
    const perPerson = combo.price_per_person || 0;
    if (optionId) {
      setSelections((prev) => ({
        ...prev,
        [optionId]: {
          roomPerPerson: perPerson,
          idaFlightDelta: 0,
          vueltaFlightDelta: 0,
          roomChanged: false,
          idaChanged: false,
          vueltaChanged: false,
        },
      }));
    }

    const hotelLabel = combo.room_type
      ? `${option.hotel_name || ""} - ${combo.room_type}`
      : option.hotel_name || "";

    const notesParts: string[] = [];
    if (combo.meal_plan) notesParts.push(combo.meal_plan);
    if (option.zone) notesParts.push(option.zone);

    formRef.current?.addOption({
      provider: matchProvider(option.supplier),
      hotel: hotelLabel,
      price_per_person: fmtMoneyStr(perPerson),
      flight_airline: combo.airline || "",
      flight_airline_vuelta: combo.airline || "",
      flight_schedule_ida: combo.ida_text || "",
      flight_schedule_vuelta: combo.vuelta_text || "",
      notes: notesParts.join(" - "),
      // Verified: this exact price came directly from TravelInn's
      // .mainPackageCard__price-amount for this combo.
      verified: true,
    });
  }

  async function handleRefresh() {
    setRefreshing(true);
    setLocalStatus("searching");
    try {
      await triggerSupplierSearch(q.session_id);
      // The parent's polling will update the data on the next tick;
      // we just flipped the status optimistically.
    } catch (e) {
      console.error(e);
      setLocalStatus("error");
    } finally {
      setRefreshing(false);
    }
  }

  async function handleStop() {
    // Optimistic: flip status immediately so the UI unblocks. The backend
    // sets the same state; polling will confirm. Partial results already
    // rendered stay visible. Background scraper keeps running but can't be
    // truly killed mid-flight.
    setLocalStatus("done");
    try {
      await stopSupplierSearch(q.session_id);
    } catch (e) {
      console.error(e);
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: i * 0.05, duration: 0.5, ease }}
    >
      <div
        role="article"
        aria-label={`Cotización de ${r.nombre_cliente || "Cliente"} para ${r.destino}`}
        className="group rounded-xl bg-white shadow-[var(--elev-1)] transition-shadow hover:shadow-[var(--elev-2)]"
      >
        {/* Header — client + chat link + channel badge */}
        <div className="flex items-center justify-between px-6 py-5">
          <div className="flex items-center gap-4">
            <div
              className="flex h-11 w-11 items-center justify-center rounded-full text-[15px] font-bold text-white"
              style={{
                background: "linear-gradient(135deg, #f59e0b 0%, #f43f5e 50%, #c026d3 100%)",
                boxShadow: "0 2px 8px rgba(244,63,94,0.3)",
              }}
            >
              {initials}
            </div>
            <div>
              <h3 className="text-[16px] font-semibold tracking-[-0.01em] text-[#0a0a0a]">
                {r.nombre_cliente || "Cliente"}
              </h3>
              <p className="mt-0.5 text-[15px] text-[#999]">
                {r.destino}
                {r.fecha_ida && (
                  <span> · {formatDate(r.fecha_ida)} – {formatDate(r.fecha_vuelta)}</span>
                )}
              </p>
              {(() => {
                // Far-dates warning: >11 months out most airlines haven't
                // released fares and wholesalers' catalogs are sparse.
                // Agent should know the quote is approximate.
                if (!r.fecha_ida) return null;
                const daysOut = (new Date(r.fecha_ida).getTime() - Date.now()) / 86400000;
                if (daysOut < 335) return null; // ~11 months
                return (
                  <p
                    className="mt-0.5 text-[11px] font-medium text-amber-700"
                    title="Las aerolíneas liberan tarifas con ~12 meses de antelación. Para fechas más lejanas los precios pueden ser parciales o más altos de lo normal. Confirma disponibilidad con el cliente antes de cotizar."
                  >
                    ⚠ Fechas lejanas — disponibilidad parcial de aerolíneas
                  </p>
                );
              })()}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Link
              href={`/dashboard/transcript/${q.session_id}`}
              className="flex items-center gap-1.5 rounded-full border border-black/[0.06] px-3 py-1 text-[14px] font-medium text-[#aaa] transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] hover:border-[#635bff]/20 hover:text-[#635bff]"
              aria-label="Ver conversación"
            >
              <MessageSquare className="h-3 w-3" />
              Chat
            </Link>
            <span className={cn(
              "rounded-full px-3 py-1 text-[14px] font-semibold",
              isWa ? "bg-emerald-500/10 text-emerald-600" : "bg-[#635bff]/10 text-[#635bff]"
            )}>
              {isWa ? "WhatsApp" : "Web"}
            </span>
          </div>
        </div>

        <div className="mx-6 h-px bg-black/[0.04]" />

        {/* Trip summary */}
        <div className="px-6 py-5">
          <div className="grid grid-cols-2 gap-x-8 gap-y-5 sm:grid-cols-4">
            <Detail icon={<Users />} label="Viajeros" value={`${r.adultos} adultos${r.ninos ? `, ${r.ninos} niños` : ""}`} />
            <Detail icon={<Star />} label="Categoría" value={r.categoria_hotel || "—"} />
            <Detail icon={<Sparkles />} label="Tipo" value={r.tipo || "—"} />
            {r.ciudad_salida ? (
              <Detail icon={<Plane />} label="Salida" value={r.ciudad_salida} />
            ) : (
              <Detail icon={<Calendar />} label="Noches" value={
                r.fecha_ida && r.fecha_vuelta
                  ? `${Math.round((new Date(r.fecha_vuelta).getTime() - new Date(r.fecha_ida).getTime()) / 86400000)}`
                  : "—"
              } />
            )}
          </div>

          {r.preferencias && r.preferencias.toLowerCase() !== "ninguna" && (
            <div
              className="mt-5 rounded-xl px-4 py-3"
              style={{
                background: "linear-gradient(135deg, rgba(99,91,255,0.04) 0%, rgba(118,75,162,0.03) 100%)",
                boxShadow: "inset 0 0 0 1px rgba(99,91,255,0.06)",
              }}
            >
              <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Preferencias</p>
              <p className="mt-1 text-[15px] text-[#444]">{r.preferencias}</p>
            </div>
          )}

          {/* Two-column workspace: suggestions scroll on the LEFT, the
              manual form sticks on the RIGHT so the agent can scroll the
              hotel list while keeping the form in view. Stacks on mobile. */}
          <div className="mt-6 flex flex-col gap-5 border-t border-black/[0.04] pt-6 lg:flex-row lg:items-start">
            {/* LEFT: suggestions list */}
            <div className="min-w-0 flex-1">
              {(status || hasSuggestions) ? (
                <>
                  <div className="mb-3 flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Bot className="h-3.5 w-3.5 text-[#635bff]" strokeWidth={1.75} />
                      <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#888]">
                        Sugerencias automáticas
                      </p>
                      <SupplierStatusPill
                        status={status}
                        source={q.supplier_source}
                        count={suggestions.length}
                      />
                    </div>
                    <div className="flex items-center gap-2">
                      {status === "searching" && (
                        <button
                          type="button"
                          onClick={handleStop}
                          className="flex items-center gap-1.5 rounded-full border border-rose-200 bg-rose-50 px-3 py-1 text-[14px] font-medium text-rose-600 transition-colors hover:bg-rose-100"
                          aria-label="Detener búsqueda"
                        >
                          Detener
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={handleRefresh}
                        disabled={refreshing || status === "searching"}
                        className="flex items-center gap-1.5 rounded-full border border-black/[0.06] px-3 py-1 text-[14px] font-medium text-[#888] transition-colors hover:border-[#635bff]/20 hover:text-[#635bff] disabled:opacity-40"
                        aria-label="Volver a buscar opciones"
                      >
                        {refreshing || status === "searching" ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <RefreshCw className="h-3 w-3" />
                        )}
                        Volver a buscar
                      </button>
                    </div>
                  </div>
                </>
              ) : null}

              {hasSuggestions && (() => {
                // Per-supplier flight banners. Xiinbal and Travel Inn run
                // separate searches with separate inventories, so a single
                // global "dominant flight" banner conflates them. Group by
                // supplier first, then surface one banner per supplier
                // whose hotels share a dominant ida+vuelta pair. Per-card
                // pills hide only when the card matches its own supplier's
                // banner (cards whose flights differ from their supplier's
                // dominant still render their pills so the agent can see
                // exactly what's different).
                type FlightSig = {
                  sig: string;
                  ida?: SupplierFlightLeg;
                  vu?: SupplierFlightLeg;
                  supplier: string;
                };
                const flightSigs: FlightSig[] = suggestions.slice(0, 10).map((opt) => {
                  const ida =
                    (opt.flight_details || []).find((l) =>
                      (l.direction || "ida").includes("ida"),
                    ) || opt.flight_details?.[0];
                  const vu = (opt.flight_details || []).find((l) => {
                    const d = l.direction || "";
                    return d.includes("vuelta") || d.includes("regreso");
                  });
                  const sig = `${ida?.departure_time || ""}>${ida?.arrival_time || ""}/${vu?.departure_time || ""}>${vu?.arrival_time || ""}`;
                  return { sig, ida, vu, supplier: opt.supplier || "Otro" };
                });

                // Group by supplier and find each supplier's dominant
                // signature (only when ≥2 of that supplier's hotels share
                // the same flight pair).
                const bySupplier: Record<string, FlightSig[]> = {};
                flightSigs.forEach((s) => {
                  if (!bySupplier[s.supplier]) bySupplier[s.supplier] = [];
                  bySupplier[s.supplier].push(s);
                });
                type Banner = {
                  supplier: string;
                  sig: string;
                  ida?: SupplierFlightLeg;
                  vu?: SupplierFlightLeg;
                  count: number;
                  total: number;
                };
                const banners: Banner[] = [];
                Object.entries(bySupplier).forEach(([supplier, group]) => {
                  if (group.length < 2) return;
                  const counts: Record<string, number> = {};
                  group.forEach((s) => {
                    counts[s.sig] = (counts[s.sig] || 0) + 1;
                  });
                  const top = Object.entries(counts).sort(
                    ([, a], [, b]) => b - a,
                  )[0];
                  if (!top) return;
                  const [domSig, domCountRaw] = top;
                  const domCount = domCountRaw as number;
                  if (domCount < 2) return;
                  const d = group.find((s) => s.sig === domSig);
                  if (!d || (!d.ida && !d.vu)) return;
                  banners.push({
                    supplier,
                    sig: domSig,
                    ida: d.ida,
                    vu: d.vu,
                    count: domCount,
                    total: group.length,
                  });
                });
                const bannerByKey = new Map<string, Banner>(
                  banners.map((b) => [`${b.supplier}|${b.sig}`, b]),
                );

                return (
                  <div className="space-y-5">
                    {banners.map((b) => {
                      // Pull all_flight_options from any suggestion that
                      // matches this banner. All of them share the same
                      // list (HotelDO packages bind one flight to every
                      // hotel) so the first match is enough.
                      const bannerKey = `banner|${b.supplier}|${b.sig}`;
                      const previewKey = `${b.supplier}|${b.sig}`;
                      const previewSlots = bannerPreview.get(previewKey) || {};
                      const previewIda = previewSlots.ida;
                      const previewVuelta = previewSlots.vuelta;
                      // Set or clear one direction's preview slot without
                      // touching the other. Pass null to clear that slot.
                      const setPreviewSlot = (
                        which: "ida" | "vuelta",
                        leg: SupplierFlightLeg | null,
                      ) => {
                        setBannerPreview((prev) => {
                          const next = new Map(prev);
                          const cur = next.get(previewKey) || {};
                          const updated: BannerPreviewSlots = { ...cur };
                          if (leg) updated[which] = leg;
                          else delete updated[which];
                          if (!updated.ida && !updated.vuelta) {
                            next.delete(previewKey);
                          } else {
                            next.set(previewKey, updated);
                          }
                          return next;
                        });
                      };
                      const sourceOpt = suggestions.find(
                        (o) =>
                          o.supplier === b.supplier &&
                          (o.all_flight_options || []).length > 0,
                      );
                      const allLegs = sourceOpt?.all_flight_options || [];
                      // Dedupe — each cluster repeats common time-options
                      // as separate package bundles, but for the agent's
                      // mental model "MEX-CUN at 14:55" is one flight.
                      const dedupe = (legs: SupplierFlightLeg[]) => {
                        // The same time-option (e.g. Aeroméxico 16:55→20:26)
                        // appears in multiple clusters because each cluster
                        // is a different package bundle. Collapse them by
                        // (direction, IATAs, times, airline). When duplicates
                        // exist, PREFER the one with selected=true — otherwise
                        // the agent sees the banner header time but no ring
                        // on the same time in the expansion (the flag lives
                        // on the duplicate from the committed cluster, which
                        // dedupe used to discard arbitrarily).
                        const byKey = new Map<string, SupplierFlightLeg>();
                        const order: string[] = [];
                        for (const leg of legs) {
                          const k = [
                            leg.direction,
                            leg.departure_airport,
                            leg.arrival_airport,
                            leg.departure_time,
                            leg.arrival_time,
                            leg.airline,
                          ].join("|");
                          const prev = byKey.get(k);
                          if (!prev) {
                            byKey.set(k, leg);
                            order.push(k);
                          } else if (!prev.selected && leg.selected) {
                            byKey.set(k, leg);
                          }
                        }
                        return order.map((k) => byKey.get(k)!);
                      };
                      const idaAlts = dedupe(
                        allLegs.filter((l) => (l.direction || "ida").includes("ida")),
                      );
                      const vuAlts = dedupe(
                        allLegs.filter((l) => {
                          const d = l.direction || "";
                          return d.includes("vuelta") || d.includes("regreso");
                        }),
                      );
                      const hasAlts = idaAlts.length + vuAlts.length > 2;
                      const bannerOpen = openFlights.has(bannerKey);
                      return (
                        <div
                          key={`${b.supplier}|${b.sig}`}
                          className="rounded-xl border border-orange-200/60 bg-gradient-to-br from-orange-50/55 via-white/60 to-rose-50/40 px-4 py-2.5 backdrop-blur-md"
                        >
                          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                            <span className="text-[10px] font-bold uppercase tracking-[0.12em] text-orange-700">
                              Vuelo · {b.supplier}
                            </span>
                            {b.ida && (
                              <div className="flex items-center gap-1.5 text-[12px]">
                                <Plane
                                  className="h-3.5 w-3.5 text-orange-500"
                                  strokeWidth={2.25}
                                />
                                <span className="font-semibold text-[#0a0a0a]">
                                  {b.ida.departure_time} - {b.ida.arrival_time}
                                </span>
                                <span className="text-[#888]">
                                  {b.ida.departure_airport}-{b.ida.arrival_airport}
                                </span>
                              </div>
                            )}
                            {b.vu && (
                              <div className="flex items-center gap-1.5 text-[12px]">
                                <Plane
                                  className="h-3.5 w-3.5 -scale-x-100 text-fuchsia-600"
                                  strokeWidth={2.25}
                                />
                                <span className="font-semibold text-[#0a0a0a]">
                                  {b.vu.departure_time} - {b.vu.arrival_time}
                                </span>
                                <span className="text-[#888]">
                                  {b.vu.departure_airport}-{b.vu.arrival_airport}
                                </span>
                              </div>
                            )}
                            <span className="ml-auto text-[10px] text-[#888]">
                              {b.count === b.total
                                ? `aplica a las ${b.total} opciones`
                                : `aplica a ${b.count} de ${b.total} — los demás difieren`}
                            </span>
                            {hasAlts && (
                              <button
                                type="button"
                                onClick={() => toggleFlights(bannerKey)}
                                className="rounded-full border border-orange-400/40 bg-white/60 px-2.5 py-1 text-[11px] font-semibold text-orange-700 backdrop-blur-md hover:bg-orange-50/70"
                                title="El portal devolvió varias opciones de vuelo. La pre-seleccionada está en la fila de arriba; estas son las demás disponibles."
                              >
                                {bannerOpen ? "▴ Ocultar" : "▾"} {idaAlts.length}{" "}
                                ida · {vuAlts.length} regreso
                              </button>
                            )}
                          </div>
                          {bannerOpen && hasAlts && (
                            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                              {(["ida", "vuelta"] as const).map((dir) => {
                                const legs = dir === "ida" ? idaAlts : vuAlts;
                                if (legs.length === 0) return null;
                                const label = dir === "ida" ? "Ida" : "Regreso";
                                return (
                                  <div key={dir} className="space-y-1.5">
                                    <p className="text-[10px] font-bold uppercase tracking-[0.1em] text-[#666]">
                                      {label} · {legs.length} opciones
                                    </p>
                                    {legs.map((leg, li) => {
                                      // Source of truth for "this is the
                                      // currently picked flight" is the
                                      // banner header (b.ida/b.vu) unless
                                      // the agent has previewed an
                                      // alternative on this direction's
                                      // slot — in which case the preview
                                      // leg wins. The other direction is
                                      // independent (different slot).
                                      const banner = dir === "ida" ? b.ida : b.vu;
                                      const slotLeg =
                                        dir === "ida" ? previewIda : previewVuelta;
                                      const previewMatch = !!(
                                        slotLeg &&
                                        slotLeg.departure_time === leg.departure_time &&
                                        slotLeg.arrival_time === leg.arrival_time &&
                                        slotLeg.departure_airport === leg.departure_airport &&
                                        slotLeg.arrival_airport === leg.arrival_airport
                                      );
                                      const bannerMatch = !!(
                                        banner &&
                                        leg.departure_time === banner.departure_time &&
                                        leg.arrival_time === banner.arrival_time &&
                                        leg.departure_airport === banner.departure_airport &&
                                        leg.arrival_airport === banner.arrival_airport
                                      );
                                      // Ring goes on the previewed leg if
                                      // this direction's slot is set;
                                      // otherwise it falls back to the
                                      // banner default. Other direction's
                                      // preview state has zero effect here.
                                      const isSelected = slotLeg
                                        ? previewMatch
                                        : bannerMatch;
                                      // Banner alts should always be
                                      // clickable so the agent can swap the
                                      // headline pair regardless of provider.
                                      // HotelDO legs carry cluster_price_delta
                                      // (used for the +/-$X label below); other
                                      // providers like TravelInn don't, but the
                                      // click still works because the preview
                                      // path uses package_price OR keeps the
                                      // previous total when no price field is
                                      // present. Previously this gate disabled
                                      // every TravelInn alt — agents could see
                                      // 5 idas but none of them responded to
                                      // click. We keep the previous
                                      // "click does nothing if it would be a
                                      // no-op" branch below; the gate just
                                      // unlocks the cursor/disabled state.
                                      const isClickable = true;
                                      const deltaLabel =
                                        typeof leg.cluster_price_delta === "number" &&
                                        leg.cluster_price_delta !== 0
                                          ? (leg.cluster_price_delta > 0 ? "+" : "−") +
                                            "$" +
                                            Math.abs(
                                              Math.round(leg.cluster_price_delta),
                                            ).toLocaleString("es-MX")
                                          : null;
                                      const times =
                                        leg.departure_time && leg.arrival_time
                                          ? `${leg.departure_time}→${leg.arrival_time}`
                                          : "";
                                      const route =
                                        leg.departure_airport && leg.arrival_airport
                                          ? `${leg.departure_airport}-${leg.arrival_airport}`
                                          : leg.route || "";
                                      const onClick = isClickable
                                        ? () => {
                                            // Toggle within THIS direction
                                            // only. Re-click the active
                                            // preview → clear that slot.
                                            // Click banner default with no
                                            // preview → no-op. Click banner
                                            // default while a preview is
                                            // active in this slot → clear.
                                            // Anything else → set new slot.
                                            if (slotLeg && previewMatch) {
                                              setPreviewSlot(dir, null);
                                            } else if (bannerMatch && !slotLeg) {
                                              // already on default
                                            } else if (bannerMatch && slotLeg) {
                                              setPreviewSlot(dir, null);
                                            } else {
                                              setPreviewSlot(dir, leg);
                                            }
                                          }
                                        : undefined;
                                      return (
                                        <button
                                          key={li}
                                          type="button"
                                          onClick={onClick}
                                          disabled={!isClickable}
                                          className={`flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left ${
                                            isSelected
                                              ? "bg-emerald-50/80 ring-1 ring-emerald-300/40"
                                              : "bg-white/80"
                                          } ${
                                            isClickable
                                              ? "cursor-pointer hover:bg-amber-50/60"
                                              : "cursor-default"
                                          }`}
                                        >
                                          <div className="min-w-0 flex-1">
                                            <p className="truncate text-[12px] font-semibold text-[#0a0a0a]">
                                              {leg.airline || "Aerolínea"}
                                            </p>
                                            <p className="flex flex-wrap items-baseline gap-x-2 text-[#333]">
                                              <span className="font-mono text-[12px] font-bold tabular-nums">
                                                {times}
                                              </span>
                                              {route && (
                                                <span className="text-[11px] text-[#555]">
                                                  {route}
                                                </span>
                                              )}
                                              {leg.duration && (
                                                <span className="text-[10px] text-[#888]">
                                                  {leg.duration}
                                                </span>
                                              )}
                                            </p>
                                          </div>
                                          {deltaLabel && (
                                            <span
                                              className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
                                                leg.cluster_price_delta! > 0
                                                  ? "bg-rose-50 text-rose-700"
                                                  : "bg-emerald-50 text-emerald-700"
                                              }`}
                                              title="Diferencia en el total del paquete si el cliente elige este vuelo."
                                            >
                                              {deltaLabel}
                                            </span>
                                          )}
                                          {isSelected && (
                                            <span className="shrink-0 rounded-full border border-emerald-500/40 bg-emerald-50 px-1.5 py-0.5 text-[9px] font-semibold text-emerald-700">
                                              {slotLeg ? "previsualizando" : "seleccionado"}
                                            </span>
                                          )}
                                        </button>
                                      );
                                    })}
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      );
                    })}

                    {/* Phase 2: filter chip row — discovers unique
                        supplier/board values from current suggestions,
                        renders toggleable chips, plus a sort dropdown. */}
                    {(() => {
                      const all = suggestions.slice(0, 10);
                      const supplierSet = new Set<string>();
                      const boardSet = new Set<string>();
                      all.forEach((o) => {
                        if (o.supplier) supplierSet.add(o.supplier);
                        const b = (o.board || o.recommended_room?.board || "")
                          .replace(/\s*(Mejor Oferta Disponible|Best Available Rate|Tarifa más conveniente)\s*$/i, "")
                          .trim();
                        if (b) boardSet.add(b);
                      });
                      const supplierList = Array.from(supplierSet).sort();
                      const boardList = Array.from(boardSet).sort();
                      const toggleSet = (s: Set<string>, v: string, setter: (next: Set<string>) => void) => {
                        const next = new Set(s);
                        if (next.has(v)) next.delete(v);
                        else next.add(v);
                        setter(next);
                      };
                      const chipCls = (active: boolean) =>
                        `inline-flex h-7 items-center rounded-full px-3 text-[11px] font-semibold transition-all ${
                          active
                            ? "bg-[#0a0a0a]/90 text-white shadow-sm backdrop-blur-md"
                            : "bg-white/55 text-[#444] ring-1 ring-white/60 backdrop-blur-md hover:bg-white/80 hover:text-[#0a0a0a]"
                        }`;
                      const anyActive =
                        filterSuppliers.size > 0 ||
                        filterBoards.size > 0 ||
                        filterAicmOnly ||
                        filterRefundableOnly ||
                        sortMode !== "rank";
                      return (
                        <div className="mb-2 flex flex-wrap items-center gap-1.5 rounded-2xl bg-white/40 px-2.5 py-2 ring-1 ring-white/50 backdrop-blur-xl shadow-[0_4px_16px_rgba(15,23,42,0.04)]">
                          <label className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-[#888]">
                            Orden
                            <select
                              value={sortMode}
                              onChange={(e) => setSortMode(e.target.value as SortMode)}
                              className="rounded-md border border-[#ddd] bg-white px-2 py-0.5 text-[11px] font-medium text-[#0a0a0a]"
                            >
                              <option value="rank">Top valor (AI)</option>
                              <option value="price-asc">Precio ↑</option>
                              <option value="civil-first">Vuelos civilizados</option>
                            </select>
                          </label>
                          {supplierList.length > 1 && (
                            <>
                              <span className="ml-1 text-[10px] font-semibold uppercase tracking-wider text-[#888]">Proveedor</span>
                              {supplierList.map((s) => (
                                <button
                                  key={`sup-${s}`}
                                  type="button"
                                  onClick={() => toggleSet(filterSuppliers, s, setFilterSuppliers)}
                                  className={chipCls(filterSuppliers.has(s))}
                                >
                                  {s}
                                </button>
                              ))}
                            </>
                          )}
                          {boardList.length > 1 && (
                            <>
                              <span className="ml-1 text-[10px] font-semibold uppercase tracking-wider text-[#888]">Régimen</span>
                              {boardList.map((b) => (
                                <button
                                  key={`brd-${b}`}
                                  type="button"
                                  onClick={() => toggleSet(filterBoards, b, setFilterBoards)}
                                  className={chipCls(filterBoards.has(b))}
                                >
                                  {b.length > 22 ? b.slice(0, 20) + "…" : b}
                                </button>
                              ))}
                            </>
                          )}
                          <button
                            type="button"
                            onClick={() => setFilterAicmOnly((v) => !v)}
                            className={chipCls(filterAicmOnly)}
                            title="Solo opciones donde el vuelo sale/regresa por AICM"
                          >
                            Solo AICM
                          </button>
                          <button
                            type="button"
                            onClick={() => setFilterRefundableOnly((v) => !v)}
                            className={chipCls(filterRefundableOnly)}
                            title="Solo opciones reembolsables"
                          >
                            Reembolsable
                          </button>
                          {anyActive && (
                            <button
                              type="button"
                              onClick={() => {
                                setFilterSuppliers(new Set());
                                setFilterBoards(new Set());
                                setFilterAicmOnly(false);
                                setFilterRefundableOnly(false);
                                setSortMode("rank");
                              }}
                              className="ml-auto rounded-full px-3 py-1 text-[11px] font-semibold text-rose-600 hover:bg-rose-50"
                            >
                              Limpiar
                            </button>
                          )}
                        </div>
                      );
                    })()}
                    {(() => {
                      // Compute filtered + sorted + sliced list ONCE.
                      // The existing per-card render block below iterates
                      // over `phaseTwoVisible`; the variable is closed over
                      // via the IIFE wrapper so we don't pollute the
                      // outer scope.
                      let filtered = suggestions.slice(0, 10).filter((o) => {
                        if (filterSuppliers.size > 0 && !filterSuppliers.has(o.supplier || "")) return false;
                        const b = (o.board || o.recommended_room?.board || "")
                          .replace(/\s*(Mejor Oferta Disponible|Best Available Rate|Tarifa más conveniente)\s*$/i, "")
                          .trim();
                        if (filterBoards.size > 0 && !filterBoards.has(b)) return false;
                        if (filterAicmOnly && (o.origin_mismatch || o.return_mismatch)) return false;
                        if (filterRefundableOnly && !(o.recommended_room?.refundable)) return false;
                        return true;
                      });
                      if (sortMode === "price-asc") {
                        filtered = [...filtered].sort((a, b) =>
                          (a.price_total || 9e9) - (b.price_total || 9e9)
                        );
                      } else if (sortMode === "civil-first") {
                        const isCivilLeg = (leg?: SupplierFlightLeg) => {
                          if (!leg) return false;
                          const h = parseInt((leg.departure_time || "").split(":")[0] || "-1", 10);
                          return !Number.isNaN(h) && h >= 7 && h < 22;
                        };
                        filtered = [...filtered].sort((a, b) => {
                          const aCivil = (a.flight_details || []).every(isCivilLeg) ? 1 : 0;
                          const bCivil = (b.flight_details || []).every(isCivilLeg) ? 1 : 0;
                          if (aCivil !== bCivil) return bCivil - aCivil;
                          return (a.price_total || 9e9) - (b.price_total || 9e9);
                        });
                      }
                      const visible = showAllOptions ? filtered : filtered.slice(0, 3);
                      const hiddenCount = filtered.length - visible.length;
                      if (filtered.length === 0) {
                        return (
                          <p className="rounded-xl bg-amber-50/60 px-3 py-2 text-[12px] text-amber-800">
                            Ningún hotel cumple los filtros. Limpia alguno arriba.
                          </p>
                        );
                      }
                      return (
                        <>
                          {visible.map((opt, idx) => {
                      const sigEntry = flightSigs[suggestions.indexOf(opt)] ?? flightSigs[idx];
                      const matchesDominantFlight = sigEntry
                        ? bannerByKey.has(`${sigEntry.supplier}|${sigEntry.sig}`)
                        : false;
                    // Two-slot preview: each direction is independent.
                    // When BOTH slots are set, try to find a single
                    // cluster in opt.all_flight_options that contains
                    // both legs together; if it exists, use that
                    // cluster's delta (exact, because that combo is a
                    // real package HotelDO sells). If no cluster has
                    // both, sum the per-direction deltas and flag as
                    // approximate so the agent knows the combo isn't
                    // guaranteed to be quotable as one package.
                    const slotsForOpt: BannerPreviewSlots = sigEntry
                      ? bannerPreview.get(`${sigEntry.supplier}|${sigEntry.sig}`) || {}
                      : {};
                    const slotIda = slotsForOpt.ida;
                    const slotVuelta = slotsForOpt.vuelta;
                    const optLegs = opt.all_flight_options || [];
                    const matchesLeg = (
                      a?: SupplierFlightLeg,
                      b?: SupplierFlightLeg,
                    ): boolean =>
                      !!a &&
                      !!b &&
                      a.departure_time === b.departure_time &&
                      a.arrival_time === b.arrival_time &&
                      a.departure_airport === b.departure_airport &&
                      a.arrival_airport === b.arrival_airport;
                    let previewDelta = 0;
                    let previewApproximate = false;
                    // Helper: delta against the currently-selected leg in
                    // the same direction, using package_price. Used as
                    // the fallback when cluster_price_delta isn't present
                    // (HotelDO-only field). Both legs must have a
                    // package_price for this to mean anything; if either
                    // is missing we leave delta=0 and mark approximate.
                    const packageDelta = (clicked: SupplierFlightLeg, isVuelta: boolean): { delta: number; aprox: boolean } => {
                      const baselineFn = isVuelta ? baselineVueltaPrice : baselineIdaPrice;
                      const baseline = baselineFn(opt);
                      const cp = typeof clicked.package_price === "number" ? clicked.package_price : undefined;
                      if (typeof cp === "number" && cp >= 0 && baseline > 0) {
                        return { delta: Math.round(cp - baseline), aprox: false };
                      }
                      return { delta: 0, aprox: true };
                    };
                    if (slotIda && slotVuelta) {
                      // HotelDO cluster path first: a single cluster_idx
                      // that contains both legs is the exact package
                      // price the portal sells.
                      const idaClusters = new Set(
                        optLegs
                          .filter((l) => matchesLeg(l, slotIda))
                          .map((l) => l.cluster_idx)
                          .filter((c): c is number => typeof c === "number"),
                      );
                      const matchCluster = optLegs.find(
                        (l) =>
                          matchesLeg(l, slotVuelta) &&
                          typeof l.cluster_idx === "number" &&
                          idaClusters.has(l.cluster_idx),
                      );
                      if (matchCluster && typeof matchCluster.cluster_price_delta === "number") {
                        previewDelta = matchCluster.cluster_price_delta;
                      } else {
                        // No single cluster sells both (TravelInn/Xiinbal
                        // never set cluster_idx). Sum per-direction deltas
                        // — prefer cluster_price_delta when present,
                        // otherwise fall back to package_price against
                        // the selected baseline.
                        const idaDeltaInfo =
                          typeof slotIda.cluster_price_delta === "number"
                            ? { delta: slotIda.cluster_price_delta, aprox: false }
                            : packageDelta(slotIda, false);
                        const vuDeltaInfo =
                          typeof slotVuelta.cluster_price_delta === "number"
                            ? { delta: slotVuelta.cluster_price_delta, aprox: false }
                            : packageDelta(slotVuelta, true);
                        previewDelta = idaDeltaInfo.delta + vuDeltaInfo.delta;
                        previewApproximate = true;
                      }
                    } else if (slotIda) {
                      if (typeof slotIda.cluster_price_delta === "number") {
                        previewDelta = slotIda.cluster_price_delta;
                      } else {
                        const info = packageDelta(slotIda, false);
                        previewDelta = info.delta;
                        previewApproximate = info.aprox;
                      }
                    } else if (slotVuelta) {
                      if (typeof slotVuelta.cluster_price_delta === "number") {
                        previewDelta = slotVuelta.cluster_price_delta;
                      } else {
                        const info = packageDelta(slotVuelta, true);
                        previewDelta = info.delta;
                        previewApproximate = info.aprox;
                      }
                    }
                    const previewedTotal = (opt.price_per_person || 0) + previewDelta;
                    const roomTopLabel = pickRoomLabel(opt);
                    const flightSummary = fmtFlightSummary(opt.flight_details);
                    const roomList = (opt.rooms || []).filter(
                      (rm): rm is SupplierRoom => typeof rm === "object" && rm !== null
                    );
                    const flightList = opt.all_flight_options || [];
                    const key = opt.option_id || `idx-${idx}`;
                    const roomsOpen = openRooms.has(key);
                    const flightsOpen = openFlights.has(key);

                    const isCompared = comparedKeys.has(key);
                    return (
                      <div
                        key={key}
                        className={`relative rounded-2xl px-4 py-3 backdrop-blur-2xl transition-all ${
                          isCompared
                            ? "bg-fuchsia-50/45 ring-2 ring-fuchsia-400/60 shadow-[0_8px_32px_rgba(217,70,239,0.22)]"
                            : opt.rank === 1
                              ? "bg-white/40 ring-1 ring-orange-300/55 shadow-[0_12px_36px_rgba(253,160,133,0.28)]"
                              : "bg-white/30 ring-1 ring-white/50 shadow-[0_4px_20px_rgba(15,23,42,0.08)] hover:bg-white/45"
                        }`}
                      >
                        {/* Compare-mode checkbox (top-right corner). Pick up to
                            3 cards; sticky bar at the bottom of the page opens
                            a side-by-side dialog for copy-to-WhatsApp. */}
                        <button
                          type="button"
                          onClick={() => toggleCompared(key)}
                          aria-label={isCompared ? "Quitar de comparar" : "Agregar a comparar (máx 3)"}
                          disabled={!isCompared && comparedKeys.size >= 3}
                          className={`absolute right-2 top-2 z-10 inline-flex h-6 items-center gap-1 rounded-full border px-2 text-[10px] font-semibold transition-colors ${
                            isCompared
                              ? "border-fuchsia-400 bg-fuchsia-500 text-white shadow-sm"
                              : "border-[#ddd] bg-white text-[#666] hover:border-fuchsia-300 hover:text-fuchsia-700 disabled:cursor-not-allowed disabled:opacity-40"
                          }`}
                        >
                          {isCompared ? <Check className="h-3 w-3" strokeWidth={3} /> : <GitCompare className="h-3 w-3" strokeWidth={2.5} />}
                          <span>{isCompared ? "Comparando" : "Comparar"}</span>
                        </button>
                        {/* Clean top row: rank + name + stars + price + Usar */}
                        <div className="flex items-center gap-2.5 pr-24">
                          {opt.rank ? (
                            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-amber-500 via-rose-500 to-fuchsia-600 text-[11px] font-bold text-white shadow-sm">
                              {opt.rank}
                            </span>
                          ) : null}
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-1.5">
                              <p className="truncate text-[13px] font-semibold text-[#0a0a0a]">
                                {opt.flight_only ? (opt.flight_details?.[0] as SupplierFlightLeg)?.airline || "Vuelo" : opt.hotel_name || "Hotel"}
                              </p>
                              {opt.stars ? (
                                <span className="shrink-0 text-[9px] text-amber-500">{"★".repeat(opt.stars)}</span>
                              ) : null}
                            </div>
                            {(() => {
                              // Fall back to recommended_room.board when the
                              // root board is empty (TravelInn frequently
                              // leaves it blank but populates the room). Strip
                              // the trailing marketing copy ("Mejor Oferta
                              // Disponible", "Best Available Rate", etc.) so
                              // the agent sees a clean meal-plan label.
                              const rawBoard = opt.board || opt.recommended_room?.board || "";
                              const cleanBoard = rawBoard
                                .replace(/\s*(Mejor Oferta Disponible|Best Available Rate|Tarifa más conveniente)\s*$/i, "")
                                .trim();
                              // Density reduction: nights are already in
                              // the request header (e.g. "15-20 jul"), so
                              // repeating "X noches" per card is noise.
                              // Supplier becomes a small dot+name chip;
                              // board (if present) joins as a soft tag.
                              const supplierDot: Record<string, string> = {
                                "HotelDO": "bg-blue-500",
                                "Travel Inn": "bg-fuchsia-500",
                                "Xiinbal": "bg-emerald-500",
                              };
                              return (
                                <p className="flex items-center gap-1.5 text-[11px] text-[#555]">
                                  <span className={`inline-block h-1.5 w-1.5 rounded-full ${supplierDot[opt.supplier || ""] || "bg-[#888]"}`} />
                                  <span className="text-[#666]">{opt.supplier}</span>
                                  {cleanBoard && (
                                    <span className="rounded-full bg-white/40 px-1.5 py-0.5 text-[10px] text-[#555] ring-1 ring-white/60 backdrop-blur-sm">{cleanBoard}</span>
                                  )}
                                </p>
                              );
                            })()}
                            {opt.origin_mismatch ? (
                              <p
                                className="mt-0.5 text-[10px] font-medium text-amber-700"
                                title="El cliente pidió salir de AICM pero el portal regresó vuelos desde otro aeropuerto (AIFA/Toluca). Confirma con el cliente antes de cotizar."
                              >
                                ⚠ Vuelo no sale de AICM
                              </p>
                            ) : null}
                            {opt.return_mismatch ? (
                              <p
                                className="mt-0.5 text-[10px] font-medium text-amber-700"
                                title="El vuelo de regreso no aterriza en AICM sino en otro aeropuerto (AIFA/Toluca). HotelDO empareja el regreso automáticamente y no siempre puede forzarse a AICM. Confirma con el cliente antes de cotizar."
                              >
                                ⚠ Vuelo no regresa a AICM
                              </p>
                            ) : null}
                            {opt.return_predawn ? (
                              <p
                                className="mt-0.5 text-[10px] font-medium text-amber-700"
                                title="El vuelo de regreso está fuera del horario civil (11:00-22:00) — el cliente tendría que dejar el hotel de madrugada o llegar muy tarde a casa. El portal no tenía otra opción con horario civil para esta combinación. Confirma con el cliente antes de cotizar."
                              >
                                ⚠ Regreso fuera de horario civil — verifica
                              </p>
                            ) : null}
                            {opt.no_package_available ? (
                              <p
                                className="mt-0.5 text-[10px] font-medium text-rose-700"
                                title="HotelDO no tiene paquete vuelo+hotel para estas fechas/ruta. El precio mostrado es solo del hotel — el vuelo se cotiza por separado con otro proveedor o se ajustan las fechas."
                              >
                                ⚠ Sin paquete con vuelo — solo hotel
                              </p>
                            ) : null}
                            {opt.price_approximate ? (
                              <p
                                className="mt-0.5 text-[10px] font-medium text-amber-700"
                                title="Los vuelos mostrados son del aeropuerto solicitado, pero el precio aún refleja la combinación default del portal. Confirma el total en Xiinbal antes de cotizar."
                              >
                                ⚠ Precio aproximado — verifica en el portal
                              </p>
                            ) : null}
                          </div>
                          <div className="shrink-0 text-right">
                            <p className="text-[17px] font-bold leading-tight tracking-tight text-[#0a0a0a]">
                              {fmtPrice(packageToPerPerson(previewedTotal, totalTravelers))}
                              <span className="ml-0.5 text-[9px] font-medium text-[#888]">p/p</span>
                            </p>
                            <p className="text-[10px] text-[#888]">
                              {fmtPrice(previewedTotal)} total
                              {previewDelta !== 0 && (
                                <span
                                  className={`ml-1 text-[10px] font-bold ${
                                    previewDelta > 0 ? "text-rose-700" : "text-emerald-700"
                                  }`}
                                  title={
                                    previewApproximate
                                      ? "Esta combinación de ida + vuelta no existe como un solo paquete en HotelDO. El precio es la SUMA de los deltas individuales — verifica en el portal antes de cotizar."
                                      : "Diferencia vs precio original — viene de la previsualización de vuelo activa."
                                  }
                                >
                                  ({previewDelta > 0 ? "+" : "−"}$
                                  {Math.abs(Math.round(previewDelta)).toLocaleString("es-MX")}
                                  {previewApproximate ? " aprox" : ""})
                                </span>
                              )}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              handleUse(opt, {
                                ida: slotIda,
                                vuelta: slotVuelta,
                                delta: previewDelta,
                                approximate: previewApproximate,
                              })
                            }
                            className="shrink-0 rounded-lg bg-gradient-to-br from-amber-500 via-rose-500 to-fuchsia-600 px-2.5 py-1 text-[11px] font-semibold text-white shadow-sm transition-shadow hover:shadow-md"
                          >
                            Usar
                          </button>
                        </div>

                        {/* AI recommendation — collapsed by default. The
                            agent gets the recommendation as a hover tooltip
                            on the rank badge, OR expands it inline by
                            clicking "Por qué" pill. Reduces visual density
                            in the default top-3 view. */}
                        {opt.recommendation ? (
                          <details className="mt-1 group">
                            <summary
                              className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-white/40 px-2 py-0.5 text-[10px] font-medium text-[#666] ring-1 ring-white/60 backdrop-blur-sm transition-colors hover:bg-white/70 hover:text-[#0a0a0a] [&::-webkit-details-marker]:hidden"
                              title={opt.recommendation}
                            >
                              <Sparkles className="h-2.5 w-2.5 text-fuchsia-500" strokeWidth={2.5} />
                              Por qué
                            </summary>
                            <p className="mt-1 text-[10px] italic text-[#666]">
                              {opt.recommendation}
                            </p>
                          </details>
                        ) : null}

                        {/* Alternatives + cheapest combo — compact row */}
                        {(opt.alternatives && opt.alternatives.length > 0) || (opt.cheapest_combo && opt.cheapest_combo.price_per_person) ? (
                          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                            {opt.cheapest_combo && opt.cheapest_combo.price_per_person ? (
                              <button
                                type="button"
                                onClick={() => handleUseCheapestCombo(opt)}
                                className="rounded-full border border-emerald-500/30 bg-emerald-50 px-2 py-0.5 text-[9px] font-medium text-emerald-700 hover:bg-emerald-100"
                              >
                                Mejor combo: {opt.cheapest_combo.airline} {fmtMoneyStr(opt.cheapest_combo.price_per_person)} p/p
                              </button>
                            ) : null}
                            {opt.alternatives?.map((alt, ai) => (
                              <span
                                key={ai}
                                className="rounded-full border border-amber-300/40 bg-amber-50/60 px-2 py-0.5 text-[9px] text-amber-700"
                              >
                                {alt.supplier}: ${(alt.price_total || 0).toLocaleString()}
                              </span>
                            ))}
                          </div>
                        ) : null}

                        {/* Habitación line — label + value, plus a "▾ N habitaciones"
                            toggle if there are multiple rooms to choose from. */}
                        {(roomTopLabel || roomList.length > 0) && (
                          <div className="mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-1 text-[14px]">
                            <span className="shrink-0 text-[9px] font-semibold uppercase tracking-[0.08em] text-[#bbb]">
                              Habitación
                            </span>
                            <span className="truncate text-[#555]">{roomTopLabel || "—"}</span>
                            {roomList.length > 1 && (
                              <button
                                type="button"
                                onClick={() => toggleRooms(key)}
                                className="text-[10px] font-semibold text-[#635bff] hover:underline"
                              >
                                {roomsOpen ? "▴" : "▾"} {roomList.length} habitaciones
                              </button>
                            )}
                          </div>
                        )}
                        {roomsOpen && roomList.length > 0 && (
                          <div className="mt-2 space-y-1.5 rounded-lg border border-amber-200/60 bg-amber-50/30 p-2.5">
                            {roomList.map((rm, ri) => {
                              const perPerson = packageToPerPerson(rm.price_total, totalTravelers);
                              return (
                                <div
                                  key={ri}
                                  className="flex items-center gap-2 rounded-md bg-white/60 px-2.5 py-1.5"
                                >
                                  <div className="min-w-0 flex-1">
                                    <p className="truncate text-[14px] font-medium text-[#0a0a0a]">
                                      {roomLabel(rm) || `Habitación ${ri + 1}`}
                                    </p>
                                    <p className="text-[10px] text-[#888]">
                                      {rm.board || ""}
                                      {rm.cancellation && ` · ${rm.cancellation}`}
                                    </p>
                                  </div>
                                  {perPerson != null && (
                                    <div className="shrink-0 text-right">
                                      <p className="text-[14px] font-bold text-[#0a0a0a]">
                                        {fmtPrice(perPerson)}
                                      </p>
                                      <p className="text-[9px] text-[#aaa]">
                                        total {fmtPrice(rm.price_total)}
                                      </p>
                                    </div>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() => handleUseRoom(opt, rm)}
                                    className="shrink-0 rounded border border-rose-400/40 px-2 py-0.5 text-[10px] font-semibold text-rose-600 transition-colors hover:bg-gradient-to-br hover:from-amber-500 hover:to-fuchsia-600 hover:text-white hover:border-transparent"
                                  >
                                    Usar
                                  </button>
                                </div>
                              );
                            })}
                          </div>
                        )}

                        {/* Vuelo line — each direction gets its own pill with
                            large, colored times so the agent can parse them
                            at a glance instead of squinting through gray
                            text. Keeps the ida/vuelta dropdown toggle. */}
                        {(flightSummary || flightList.length > 0) && !matchesDominantFlight && (() => {
                          const idaSel = (opt.flight_details || []).find(
                            (l) => (l.direction || "ida").includes("ida")
                          ) || opt.flight_details?.[0];
                          const vueltaSel = (opt.flight_details || []).find((l) => {
                            const d = l.direction || "";
                            return d.includes("vuelta") || d.includes("regreso");
                          });
                          const idaCount = flightList.filter((l) =>
                            (l.direction || "ida").includes("ida")
                          ).length;
                          const vueltaCount = flightList.filter((l) => {
                            const d = l.direction || "";
                            return d.includes("vuelta") || d.includes("regreso");
                          }).length;
                          const LegPill = ({
                            leg, label, tone,
                          }: {
                            leg?: SupplierFlightLeg;
                            label: string;
                            tone: "ida" | "regreso";
                          }) => {
                            // Missing leg = scraper extracted ida but no vuelta
                            // (or vice versa). Render a clear placeholder so
                            // the agent knows to verify in the portal instead
                            // of silently dropping the pill — silently dropping
                            // makes it look like "this is a one-way flight".
                            if (!leg) {
                              // Slim placeholder — empty regreso/ida used to
                              // render at the same size as a populated pill,
                              // wasting half the card width. One-line strip
                              // makes the missing direction visible without
                              // dominating the layout.
                              const empty = tone === "ida"
                                ? { ring: "ring-amber-200/70", bg: "bg-amber-50/40", labelFg: "text-amber-700", dotFg: "text-amber-600" }
                                : { ring: "ring-fuchsia-200/70", bg: "bg-fuchsia-50/40", labelFg: "text-fuchsia-700", dotFg: "text-fuchsia-600" };
                              return (
                                <div className={`flex items-center gap-1.5 rounded-md ${empty.bg} px-2 py-1 ring-1 ${empty.ring}`}>
                                  <Plane className={`h-3 w-3 shrink-0 ${empty.dotFg} ${tone === "regreso" ? "-scale-x-100" : ""}`} strokeWidth={2.25} />
                                  <span className={`text-[9px] font-bold uppercase tracking-[0.1em] ${empty.labelFg}`}>{label}</span>
                                  <span className="text-[10px] italic text-[#999]">por confirmar</span>
                                </div>
                              );
                            }
                            const dep = leg.departure_airport || "";
                            const arr = leg.arrival_airport || "";
                            const dt = leg.departure_time || "";
                            const at = leg.arrival_time || "";
                            // Note-only leg: scraper confirmed a flight is
                            // included but couldn't extract the itinerary.
                            // Render the note verbatim in a tinted pill so
                            // the agent sees "vuelo incluido" instead of an
                            // empty card.
                            if (leg.note && !dep && !arr && !dt && !at && !leg.airline) {
                              const placeholder = tone === "ida"
                                ? { ring: "ring-amber-200", bg: "bg-amber-50/70", labelFg: "text-amber-700", dotFg: "text-amber-600" }
                                : { ring: "ring-fuchsia-200", bg: "bg-fuchsia-50/60", labelFg: "text-fuchsia-700", dotFg: "text-fuchsia-600" };
                              return (
                                <div className={`flex items-center gap-2 rounded-lg ${placeholder.bg} px-3 py-2 ring-1 ${placeholder.ring} sm:col-span-2`}>
                                  <Plane className={`h-3.5 w-3.5 shrink-0 ${placeholder.dotFg}`} strokeWidth={2.25} />
                                  <span className="text-[11px] italic text-[#666]">{leg.note}</span>
                                </div>
                              );
                            }
                            // Provider returned a leg object but every field is
                            // blank (scraper fallback with partial data).
                            // Rendering empty dashes looks broken — render a
                            // compact "sin datos" line instead so the agent
                            // knows to check the portal manually.
                            if (!dep && !arr && !dt && !at && !leg.airline) {
                              const empty = tone === "ida"
                                ? { ring: "ring-amber-200", bg: "bg-amber-50/70", labelFg: "text-amber-700", dotFg: "text-amber-600" }
                                : { ring: "ring-fuchsia-200", bg: "bg-fuchsia-50/60", labelFg: "text-fuchsia-700", dotFg: "text-fuchsia-600" };
                              return (
                                <div className={`flex items-center gap-2 rounded-lg ${empty.bg} px-3 py-2 ring-1 ${empty.ring}`}>
                                  <Plane className={`h-3.5 w-3.5 shrink-0 ${empty.dotFg} ${tone === "regreso" ? "-scale-x-100" : ""}`} strokeWidth={2.25} />
                                  <div className="flex items-baseline gap-1.5">
                                    <span className={`text-[9px] font-bold uppercase tracking-[0.12em] ${empty.labelFg}`}>{label}</span>
                                    <span className="text-[11px] italic text-[#999]">vuelo sin detalles — verifica en portal</span>
                                  </div>
                                </div>
                              );
                            }
                            const colors = tone === "ida"
                              ? { ring: "ring-amber-200", bg: "bg-amber-50/70", labelFg: "text-amber-700", dotFg: "text-amber-600" }
                              : { ring: "ring-fuchsia-200", bg: "bg-fuchsia-50/60", labelFg: "text-fuchsia-700", dotFg: "text-fuchsia-600" };
                            // Surface redeye warnings inline so the agent sees
                            // "this is a 6am departure" before pasting the
                            // quote to the client. Hour windows:
                            //   < 07:00 → "Madrugador" (early morning)
                            //   > 22:00 → "Nocturno" (late night)
                            // We only badge the actual non-civilized hour
                            // and never suppress the option — the agent
                            // decides what to ship.
                            const depHour = parseInt((dt || "").split(":")[0] || "-1", 10);
                            const redeyeBadge =
                              !Number.isNaN(depHour) && depHour >= 0
                                ? depHour < 7
                                  ? "Madrugador"
                                  : depHour >= 22
                                    ? "Nocturno"
                                    : null
                                : null;
                            return (
                              <div className={`group flex min-w-0 items-center gap-3 rounded-lg ${colors.bg} px-3 py-2 ring-1 ${colors.ring}`}>
                                <Plane
                                  className={`h-3.5 w-3.5 shrink-0 ${colors.dotFg} ${tone === "regreso" ? "-scale-x-100" : ""}`}
                                  strokeWidth={2.25}
                                />
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-baseline gap-1.5">
                                    <span className={`text-[9px] font-bold uppercase tracking-[0.12em] ${colors.labelFg}`}>{label}</span>
                                    {leg.stops === 0 && (
                                      <span className="rounded-full bg-emerald-100/80 px-1.5 text-[9px] font-semibold text-emerald-700">directo</span>
                                    )}
                                    {redeyeBadge && (
                                      <span
                                        className="rounded-full bg-orange-100 px-1.5 text-[9px] font-semibold text-orange-700"
                                        title={`Salida a las ${dt} hrs — confirmá con el cliente antes de enviar la cotización.`}
                                      >
                                        ⚠ {redeyeBadge}
                                      </span>
                                    )}
                                  </div>
                                  <div className="mt-0.5 flex items-baseline gap-1.5">
                                    <span className="text-[13px] font-bold tabular-nums text-[#0a0a0a]">{dt || "—"}</span>
                                    <span className="text-[11px] text-[#aaa]">→</span>
                                    <span className="text-[13px] font-bold tabular-nums text-[#0a0a0a]">{at || "—"}</span>
                                    <span className="ml-1 truncate text-[11px] font-semibold text-[#555]">
                                      {dep}<span className="text-[#bbb]">→</span>{arr}
                                    </span>
                                  </div>
                                  {leg.airline && (
                                    <p className="mt-0.5 truncate text-[10px] text-[#888]">{leg.airline}</p>
                                  )}
                                </div>
                              </div>
                            );
                          };
                          return (
                            <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                              <LegPill leg={idaSel} label="Ida" tone="ida" />
                              <LegPill leg={vueltaSel} label="Regreso" tone="regreso" />
                              {(idaCount > 1 || vueltaCount > 1) && (
                                <button
                                  type="button"
                                  onClick={() => toggleFlights(key)}
                                  className="col-span-full justify-self-start rounded-full border border-rose-400/30 bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-100"
                                >
                                  {flightsOpen ? "▴ Ocultar alternativas" : "▾"} {idaCount} ida · {vueltaCount} regreso
                                </button>
                              )}
                            </div>
                          );
                        })()}
                        {flightsOpen && flightList.length > 0 && (() => {
                          // Split into ida vs vuelta the same way the dev
                          // branch did, so the agent picks ONE ida + ONE
                          // vuelta instead of scrolling a 100-row flat list.
                          const idaLegs = flightList.filter((l) =>
                            (l.direction || "ida").includes("ida")
                          );
                          const vueltaLegs = flightList.filter((l) => {
                            const d = l.direction || "";
                            return d.includes("vuelta") || d.includes("regreso");
                          });
                          // Baselines for delta display. On Xiinbal and
                          // TravelInn the per-leg `package_price` can be
                          // an absolute round-trip price OR a delta from
                          // the portal's default combo — rendering it as
                          // a standalone "$2,747 p/p" misleads the agent
                          // into thinking the flight alone costs that
                          // much. Instead, show each alternative as the
                          // DELTA against the selected leg in the same
                          // direction, which is what the total will
                          // actually move by if the agent clicks Usar.
                          const idaBaseline = baselineIdaPrice(opt);
                          const vueltaBaseline = baselineVueltaPrice(opt);
                          const fmtSignedMoney = (n: number): string => {
                            if (!isFinite(n) || Math.round(n) === 0) return "Sin cambio";
                            const abs = Math.abs(Math.round(n)).toLocaleString("es-MX");
                            return `${n > 0 ? "+" : "−"}$${abs}`;
                          };
                          const renderLeg = (leg: SupplierFlightLeg, fi: number) => {
                            const isVueltaLeg = (leg.direction || "").includes("vuelta")
                              || (leg.direction || "").includes("regreso");
                            const baseline = isVueltaLeg ? vueltaBaseline : idaBaseline;
                            // Same precedence as handleUseFlight: portal
                            // verified > raw card price > nothing.
                            const legPrice = typeof leg.portal_total_per_person === "number"
                                && leg.portal_total_per_person > 0
                              ? leg.portal_total_per_person
                              : (typeof leg.package_price === "number"
                                ? leg.package_price
                                : undefined);
                            const isSelected = !!leg.selected;
                            const deltaPerPerson = legPrice != null
                              ? legPrice - baseline
                              : undefined;
                            const deltaTotal = deltaPerPerson != null
                              ? deltaPerPerson * totalTravelers
                              : undefined;
                            const times = leg.departure_time && leg.arrival_time
                              ? `${leg.departure_time}→${leg.arrival_time}`
                              : "";
                            const route = leg.departure_airport && leg.arrival_airport
                              ? `${leg.departure_airport}-${leg.arrival_airport}`
                              : leg.route || "";
                            return (
                              <div
                                key={fi}
                                className={`flex items-center gap-2 rounded-md px-2.5 py-2 ${
                                  isSelected ? "bg-emerald-50/80 ring-1 ring-emerald-300/40" : "bg-white/70"
                                }`}
                              >
                                <div className="min-w-0 flex-1">
                                  <p className="truncate text-[14px] font-semibold text-[#0a0a0a]">
                                    {leg.airline || "Aerolínea"}
                                  </p>
                                  <p className="flex flex-wrap items-baseline gap-x-2 text-[#333]">
                                    <span className="font-mono text-[14px] font-bold tabular-nums">
                                      {times}
                                    </span>
                                    {route && (
                                      <span className="text-[12px] font-semibold text-[#444]">{route}</span>
                                    )}
                                    {leg.stops === 0 && (
                                      <span className="text-[10px] font-medium text-emerald-700">directo</span>
                                    )}
                                  </p>
                                </div>
                                {isSelected ? (
                                  <span
                                    className="shrink-0 rounded-full border border-emerald-500/40 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700"
                                    title="Este es el vuelo que el portal seleccionó por default — su precio ya está incluido en el total del paquete."
                                  >
                                    ✓ Seleccionado
                                  </span>
                                ) : deltaPerPerson != null ? (
                                  <div
                                    className="shrink-0 text-right"
                                    title="Diferencia respecto al vuelo seleccionado. Así cambiará el total del paquete si eliges este vuelo."
                                  >
                                    <p
                                      className={`text-[13px] font-bold ${
                                        deltaPerPerson > 0
                                          ? "text-rose-600"
                                          : deltaPerPerson < 0
                                            ? "text-emerald-700"
                                            : "text-[#666]"
                                      }`}
                                    >
                                      {fmtSignedMoney(deltaPerPerson)} p/p
                                    </p>
                                    <p className="text-[9px] text-[#aaa]">
                                      total {fmtSignedMoney(deltaTotal || 0)}
                                    </p>
                                  </div>
                                ) : null}
                                <button
                                  type="button"
                                  onClick={() => handleUseFlight(opt, leg)}
                                  className="shrink-0 rounded border border-[#635bff]/30 px-2 py-0.5 text-[10px] font-semibold text-[#635bff] transition-colors hover:bg-[#635bff] hover:text-white hover:border-[#635bff]"
                                >
                                  Usar
                                </button>
                              </div>
                            );
                          };
                          return (
                            <div className="mt-2 space-y-2 rounded-lg border border-amber-200/60 bg-amber-50/30 p-2.5">
                              {idaLegs.length > 0 && (
                                <div>
                                  <div className="mb-2 flex items-center gap-2 border-b border-[#635bff]/15 pb-1">
                                    <span className="rounded bg-amber-100 px-2 py-0.5 text-[14px] font-bold uppercase tracking-wider text-amber-700">
                                      ✈ Ida
                                    </span>
                                    <span className="text-[10px] text-[#888]">
                                      {idaLegs.length} {idaLegs.length === 1 ? "vuelo" : "vuelos"}
                                    </span>
                                  </div>
                                  <div className="space-y-1.5">
                                    {idaLegs.map(renderLeg)}
                                  </div>
                                </div>
                              )}
                              {vueltaLegs.length > 0 && (
                                <div className="mt-3 border-t-2 border-dashed border-[#635bff]/20 pt-3">
                                  <div className="mb-2 flex items-center gap-2 border-b border-[#635bff]/15 pb-1">
                                    <span className="rounded bg-amber-100 px-2 py-0.5 text-[14px] font-bold uppercase tracking-wider text-amber-700">
                                      ↩ Regreso
                                    </span>
                                    <span className="text-[10px] text-[#888]">
                                      {vueltaLegs.length} {vueltaLegs.length === 1 ? "vuelo" : "vuelos"}
                                    </span>
                                  </div>
                                  <div className="space-y-1.5">
                                    {vueltaLegs.map(renderLeg)}
                                  </div>
                                </div>
                              )}
                            </div>
                          );
                        })()}
                      </div>
                    );
                  })}
                          {hiddenCount > 0 && (
                            <button
                              type="button"
                              onClick={() => setShowAllOptions(true)}
                              className="mt-1 self-start rounded-full border border-[#ddd] bg-white px-3 py-1.5 text-[11px] font-semibold text-[#555] hover:border-[#bbb] hover:text-[#0a0a0a]"
                            >
                              Ver {hiddenCount} opcion{hiddenCount === 1 ? "" : "es"} más ▾
                            </button>
                          )}
                          {showAllOptions && filtered.length > 3 && (
                            <button
                              type="button"
                              onClick={() => setShowAllOptions(false)}
                              className="mt-1 self-start rounded-full border border-[#ddd] bg-white px-3 py-1.5 text-[11px] font-semibold text-[#555] hover:border-[#bbb] hover:text-[#0a0a0a]"
                            >
                              ▴ Mostrar solo top 3
                            </button>
                          )}
                        </>
                      );
                    })()}
                </div>
                );
              })()}

              {status === "searching" && !hasSuggestions && (
                <div className="mt-1 overflow-hidden rounded-xl bg-gradient-to-br from-amber-50 via-white to-fuchsia-50 p-4 ring-1 ring-amber-100 sm:p-5">
                  <div className="mb-2.5 flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-700">
                    <span className="relative flex h-2 w-2 shrink-0">
                      <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-amber-500 opacity-60"></span>
                      <span className="relative inline-flex h-2 w-2 rounded-full bg-amber-500"></span>
                    </span>
                    Búsqueda multi-proveedor con IA
                  </div>

                  {/* Heading: cycles through providers still pending.
                      Stacks on mobile so the gradient name never gets
                      crushed against the prefix. Wraps as a flex line on sm+. */}
                  {(() => {
                    const pending = providerStatuses.filter((p) => p.status === "pending");
                    const rotation = pending.length ? pending : providerStatuses;
                    if (!rotation.length) {
                      return (
                        <div className="text-[15px] font-medium text-[#333]">
                          <span>Completando búsqueda…</span>
                        </div>
                      );
                    }
                    const current = rotation[providerIdx % rotation.length].name;
                    return (
                      <div className="flex flex-col gap-0.5 text-[15px] font-medium text-[#333] sm:flex-row sm:flex-wrap sm:items-baseline sm:gap-2 sm:text-[15px]">
                        <span>Buscando opciones en</span>
                        <AnimatePresence mode="wait">
                          <motion.span
                            key={current}
                            initial={{ y: 8, opacity: 0 }}
                            animate={{ y: 0, opacity: 1 }}
                            exit={{ y: -8, opacity: 0 }}
                            transition={{ duration: 0.25 }}
                            className="voyage-pink-gradient-text text-[15px] font-bold sm:text-[17px]"
                          >
                            {current}
                          </motion.span>
                        </AnimatePresence>
                      </div>
                    );
                  })()}

                  {/* Sweeping progress bar — replaces the bouncing dots.
                      Single elegant line that scans left-to-right, looks
                      premium and reads cleanly at any width. */}
                  <div className="relative mt-3 h-[2px] overflow-hidden rounded-full bg-[#f0f0f2]">
                    <motion.div
                      className="absolute inset-y-0 w-1/3 rounded-full bg-gradient-to-r from-amber-500 via-rose-500 to-fuchsia-600"
                      animate={{ x: ["-100%", "300%"] }}
                      transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }}
                    />
                  </div>

                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {providerStatuses.map((p, idx) => {
                      const isDone = p.status === "ok";
                      const active = !isDone && idx === providerIdx % Math.max(1, providerStatuses.length);
                      return (
                        <span
                          key={p.name}
                          className={
                            "inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[14px] font-medium transition-all " +
                            (isDone
                              ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                              : active
                              ? "bg-gradient-to-r from-amber-500 to-fuchsia-600 text-white shadow-sm"
                              : "bg-white text-[#777] ring-1 ring-[#e5e7eb]")
                          }
                        >
                          {isDone ? <span aria-hidden>✓</span> : null}
                          {p.name}
                        </span>
                      );
                    })}
                  </div>
                </div>
              )}

              {status === "error" && !hasSuggestions && (
                <p className="text-[15px] text-red-500">
                  No pudimos obtener resultados automáticamente. Captura los precios manualmente al lado.
                </p>
              )}
              {status === "error" && hasSuggestions && (
                <p className="mt-2 text-[14px] text-amber-700">
                  ⚠ Búsqueda parcial: uno o más proveedores fallaron. Mostrando lo que sí respondió.
                </p>
              )}

              {status === "done" && !hasSuggestions && (
                <p className="text-[15px] text-[#888]">
                  Sin resultados automáticos. Captura los precios manualmente al lado.
                </p>
              )}

              {/* DEBUG/QA panel — shows raw scraper output before dedup + AI
                  ranking. Collapsed by default. Hidden while a fresh search
                  is running so stale results don't confuse the agent. Remove
                  this <details> block (and the supplier_raw/supplier_stats
                  fields in PendingQuote) once the ranking pipeline is trusted. */}
              {status !== "searching" && (q.supplier_raw?.results?.length || q.supplier_stats?.providers_searched?.length) ? (
                <details className="mt-4 rounded-lg border border-dashed border-[#ddd] bg-[#fafafa] p-3">
                  <summary className="cursor-pointer select-none text-[14px] font-semibold uppercase tracking-[0.1em] text-[#888]">
                    Detalle por proveedor
                  </summary>
                  <div className="mt-3 space-y-3 text-[14px] text-[#555]">
                    {(() => {
                      const stats = q.supplier_stats || {};
                      const rawAll = q.supplier_raw?.results || [];
                      const rankedIds = new Set(
                        (q.supplier_results || [])
                          .map((x) => `${x.supplier || ""}::${x.hotel_name || ""}::${x.price_total || ""}`)
                      );
                      const byProv: Record<string, SupplierResult[]> = {};
                      for (const x of rawAll) {
                        const p = x.supplier || "?";
                        (byProv[p] = byProv[p] || []).push(x);
                      }
                      const provs = Object.keys(byProv).sort();
                      return (
                        <>
                          <div className="flex flex-wrap gap-1.5">
                            {provs.map((p) => {
                              const rawCount = stats.provider_raw_counts?.[p.toLowerCase()];
                              const afterFilter = byProv[p].length;
                              return (
                                <span key={p} className="rounded-full bg-white px-2 py-0.5 text-[10px] font-medium text-[#333] ring-1 ring-[#e5e5e5]"
                                  title={rawCount !== undefined
                                    ? `${rawCount} raw cards scraped from the portal, ${afterFilter} survived the per-provider star/meal filter`
                                    : undefined}>
                                  {p}: {afterFilter}
                                  {rawCount !== undefined && rawCount !== afterFilter ? (
                                    <span className="text-[#888]"> / {rawCount} raw</span>
                                  ) : null}
                                </span>
                              );
                            })}
                            {stats.total_raw != null && (
                              <span className="rounded-full bg-white px-2 py-0.5 text-[10px] text-[#555] ring-1 ring-[#e5e5e5]">
                                raw {stats.total_raw} → dedup {stats.total_deduped ?? "?"} → AI top {stats.total_ranked ?? "?"}
                              </span>
                            )}
                            {stats.search_time_seconds != null && (
                              <span className="rounded-full bg-white px-2 py-0.5 text-[10px] text-[#888] ring-1 ring-[#e5e5e5]">
                                {stats.search_time_seconds.toFixed(0)}s
                              </span>
                            )}
                          </div>

                          {(stats.errors?.length || 0) > 0 && (
                            <div className="rounded bg-red-50 p-2 text-[10px] text-red-700 ring-1 ring-red-100">
                              {(stats.errors || []).map((e, idx) => (
                                <div key={idx} className="truncate">⚠ {e}</div>
                              ))}
                            </div>
                          )}

                          {provs.map((p) => (
                            <div key={p}>
                              <div className="mb-1 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#888]">{p}</div>
                              <div className="overflow-hidden rounded border border-[#eee] bg-white">
                                <table className="w-full text-left text-[14px]">
                                  <thead className="bg-[#f4f4f4] text-[10px] uppercase tracking-wide text-[#888]">
                                    <tr>
                                      <th className="px-2 py-1 font-medium">Hotel</th>
                                      <th className="px-2 py-1 font-medium">Régimen</th>
                                      <th className="px-2 py-1 font-medium text-right">★</th>
                                      <th className="px-2 py-1 font-medium">Vuelo</th>
                                      <th className="px-2 py-1 font-medium text-right">Total</th>
                                      <th className="px-2 py-1 font-medium">AI</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {byProv[p].map((x, idx) => {
                                      const key = `${x.supplier || ""}::${x.hotel_name || ""}::${x.price_total || ""}`;
                                      const ranked = rankedIds.has(key);
                                      const rankedHit = (q.supplier_results || []).find(
                                        (y) => y.supplier === x.supplier && y.hotel_name === x.hotel_name && y.price_total === x.price_total
                                      );
                                      const fd = (x as { flight_details?: Array<{ direction?: string; departure_airport?: string; arrival_airport?: string; departure_time?: string; arrival_time?: string; airline?: string; stops?: number }> }).flight_details || [];
                                      const ida = fd.find((f) => f.direction === "ida") || fd[0];
                                      const vuelta = fd.find((f) => f.direction === "vuelta") || fd[1];
                                      const flightCell = ida?.departure_airport && ida?.arrival_airport
                                        ? `${ida.departure_airport}-${ida.arrival_airport}`
                                          + (vuelta?.departure_airport && vuelta?.arrival_airport
                                            ? ` / ${vuelta.departure_airport}-${vuelta.arrival_airport}`
                                            : "")
                                        : "—";
                                      const flightTitle = ida || vuelta
                                        ? [
                                            ida ? `Ida: ${ida.departure_airport || "?"} ${ida.departure_time || ""} → ${ida.arrival_airport || "?"} ${ida.arrival_time || ""}${ida.airline ? ` · ${ida.airline}` : ""}${ida.stops ? ` · ${ida.stops} escala${ida.stops === 1 ? "" : "s"}` : " · directo"}` : "",
                                            vuelta ? `Vuelta: ${vuelta.departure_airport || "?"} ${vuelta.departure_time || ""} → ${vuelta.arrival_airport || "?"} ${vuelta.arrival_time || ""}${vuelta.airline ? ` · ${vuelta.airline}` : ""}${vuelta.stops ? ` · ${vuelta.stops} escala${vuelta.stops === 1 ? "" : "s"}` : " · directo"}` : "",
                                          ].filter(Boolean).join("\n")
                                        : "Sin información de vuelo";
                                      return (
                                        <tr key={idx} className={ranked ? "" : "text-[#aaa]"}>
                                          <td className="px-2 py-1 truncate max-w-[220px]" title={x.hotel_name || ""}>{x.hotel_name || "?"}</td>
                                          <td className="px-2 py-1 truncate max-w-[130px]" title={x.board || ""}>{x.board || "—"}</td>
                                          <td className="px-2 py-1 text-right">{x.stars ?? "—"}</td>
                                          <td className="px-2 py-1 truncate max-w-[140px] font-mono text-[12px]" title={flightTitle}>{flightCell}</td>
                                          <td className="px-2 py-1 text-right font-mono">
                                            {x.price_total != null ? `$${Math.round(Number(x.price_total)).toLocaleString()}` : "—"}
                                          </td>
                                          <td className="px-2 py-1">
                                            {ranked && rankedHit ? (
                                              <span className="text-emerald-700">pos #{rankedHit.rank}</span>
                                            ) : (
                                              <span
                                                className="text-[#bbb]"
                                                title={x.discarded_reason || "Descartado"}
                                              >
                                                descartado
                                                {x.discarded_reason ? (
                                                  <span className="ml-1 text-[#888]">
                                                    · {x.discarded_reason}
                                                  </span>
                                                ) : null}
                                              </span>
                                            )}
                                          </td>
                                        </tr>
                                      );
                                    })}
                                  </tbody>
                                </table>
                              </div>
                            </div>
                          ))}

                        </>
                      );
                    })()}
                  </div>
                </details>
              ) : null}
            </div>
            {/* end LEFT column */}

            {/* RIGHT: sticky form panel. On lg+ it stays in view as the
                agent scrolls the suggestions list on the left. On smaller
                screens it stacks below. */}
            <div className="w-full shrink-0 lg:sticky lg:top-24 lg:w-[420px]">
              <QuoteForm
                ref={formRef}
                sessionId={q.session_id}
                clientName={r.nombre_cliente || "Cliente"}
                totalTravelers={totalTravelers}
                onSubmitted={() => onSubmitted(q.session_id)}
              />
            </div>
          </div>
          {/* end two-column workspace */}
        </div>
      </div>

      {/* Compare-mode UI: sticky bar at the bottom of this card's section
          when 2 or 3 cards are ticked, and a side-by-side dialog the
          agent opens to copy a WhatsApp-ready 3-quote message. */}
      {comparedKeys.size >= 1 && (
        <div className="sticky bottom-3 z-30 mx-auto mt-3 flex w-full max-w-3xl items-center justify-between gap-3 rounded-full border border-fuchsia-300 bg-white/95 px-4 py-2 shadow-lg backdrop-blur">
          <span className="text-[12px] font-semibold text-[#0a0a0a]">
            <GitCompare className="mr-1 inline h-3.5 w-3.5 text-fuchsia-600" strokeWidth={2.5} />
            {comparedKeys.size}/3 opciones marcadas para comparar
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setComparedKeys(new Set())}
              className="rounded-full px-3 py-1 text-[11px] font-semibold text-[#666] hover:bg-[#f4f4f4]"
            >
              Limpiar
            </button>
            <button
              type="button"
              onClick={() => setCompareOpen(true)}
              disabled={comparedKeys.size < 2}
              className="rounded-full bg-fuchsia-600 px-3 py-1 text-[11px] font-semibold text-white shadow-sm hover:bg-fuchsia-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {comparedKeys.size < 2 ? "Marca al menos 2" : "Ver comparativa →"}
            </button>
          </div>
        </div>
      )}

      <CompareDialog
        open={compareOpen}
        onOpenChange={setCompareOpen}
        selected={(q.supplier_results || [])
          .map((opt, idx) => ({ opt, key: opt.option_id || `idx-${idx}` }))
          .filter((x) => comparedKeys.has(x.key))
          .map((x) => x.opt)}
        destino={q.quote_request?.destino || ""}
        fecha_inicio={q.quote_request?.fecha_ida || ""}
        fecha_fin={q.quote_request?.fecha_vuelta || ""}
        totalTravelers={totalTravelers}
      />
    </motion.div>
  );
}

// ────────────────────────────────────────────────────────────────────────────
// Compare-3 dialog. Renders the selected supplier options side-by-side and
// exposes a "Copiar para WhatsApp" button that builds an agent-friendly
// plain-text message ready to paste into the customer chat. The format
// preserves the same structure the agent already sees on the card so
// nothing surprising shows up in the customer's message:
//   - Hotel name + stars + meal plan
//   - Total + per-person price in MXN
//   - Ida and vuelta flight lines (airline + route + time)
// Designed for paste-friendly text — uses bullets and emojis sparingly so
// it renders well in WhatsApp's plain-text view.
// ────────────────────────────────────────────────────────────────────────────
function CompareDialog({
  open,
  onOpenChange,
  selected,
  destino,
  fecha_inicio,
  fecha_fin,
  totalTravelers,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  selected: SupplierResult[];
  destino: string;
  fecha_inicio: string;
  fecha_fin: string;
  totalTravelers: number;
}) {
  const [copied, setCopied] = useState(false);

  function fmtMoney(n?: number) {
    if (typeof n !== "number" || !isFinite(n) || n <= 0) return "";
    return "$" + n.toLocaleString("es-MX", { maximumFractionDigits: 0 }) + " MXN";
  }

  // Same redeye rule used on the leg pill in the main card: <07h or >=22h
  // is off-civilized hours and the agent should explicitly confirm with
  // the client before pasting. Returns null when no badge applies.
  function redeyeBadge(timeStr?: string): "Madrugador" | "Nocturno" | null {
    if (!timeStr) return null;
    const h = parseInt(timeStr.split(":")[0] || "-1", 10);
    if (Number.isNaN(h) || h < 0) return null;
    if (h < 7) return "Madrugador";
    if (h >= 22) return "Nocturno";
    return null;
  }

  function legLine(leg: SupplierFlightLeg | undefined, label: string): string {
    if (!leg) return `  ${label}: (sin datos — verificar en portal)`;
    const airline = leg.airline || "";
    const route = (leg.departure_airport || "") + "-" + (leg.arrival_airport || "");
    const time = (leg.departure_time || "") + "-" + (leg.arrival_time || "");
    const stops = leg.stops === 0 ? "directo" : leg.stops ? `${leg.stops} escala${leg.stops > 1 ? "s" : ""}` : "";
    return `  ${label}: ${airline} ${route} ${time}${stops ? " " + stops : ""}`.trim();
  }

  function buildWhatsAppText(): string {
    const lines: string[] = [];
    const where = destino || "tu destino";
    const dates = fecha_inicio && fecha_fin ? `(${fecha_inicio} a ${fecha_fin})` : "";
    lines.push(`🌴 *${selected.length} opciones para ${where}* ${dates}`.trim());
    if (totalTravelers > 0) lines.push(`👥 ${totalTravelers} viajero${totalTravelers !== 1 ? "s" : ""}`);
    lines.push("");
    selected.forEach((opt, i) => {
      const ida = (opt.flight_details || []).find((l) => (l.direction || "ida").includes("ida")) || opt.flight_details?.[0];
      const vuelta = (opt.flight_details || []).find((l) => {
        const d = l.direction || "";
        return d.includes("vuelta") || d.includes("regreso");
      });
      const rawBoard = opt.board || opt.recommended_room?.board || "";
      const board = rawBoard
        .replace(/\s*(Mejor Oferta Disponible|Best Available Rate|Tarifa más conveniente)\s*$/i, "")
        .trim();
      const stars = opt.stars ? " " + "⭐".repeat(opt.stars) : "";
      const room = opt.recommended_room?.room_type || "";
      lines.push(`*${i + 1}. ${opt.hotel_name || "Hotel"}*${stars}`);
      if (board || room) lines.push(`  ${[room, board].filter(Boolean).join(" · ")}`);
      const total = opt.price_total;
      const pp = opt.price_per_person;
      if (total) lines.push(`  💰 ${fmtMoney(total)} total${pp && pp !== total ? ` / ${fmtMoney(pp)} p/p` : ""}`);
      if (ida) lines.push(legLine(ida, "✈ Ida"));
      if (vuelta) lines.push(legLine(vuelta, "↩ Vuelta"));
      lines.push("");
    });
    lines.push("¿Cuál prefieres?");
    return lines.join("\n");
  }

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(buildWhatsAppText());
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] w-[95vw] max-w-[1100px] overflow-y-auto sm:max-w-[1100px]">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <GitCompare className="h-4 w-4 text-fuchsia-600" />
            Comparar {selected.length} opciones
          </DialogTitle>
        </DialogHeader>

        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
          {selected.map((opt, idx) => {
            const ida = (opt.flight_details || []).find((l) => (l.direction || "ida").includes("ida")) || opt.flight_details?.[0];
            const vuelta = (opt.flight_details || []).find((l) => {
              const d = l.direction || "";
              return d.includes("vuelta") || d.includes("regreso");
            });
            const rawBoard = opt.board || opt.recommended_room?.board || "";
            const board = rawBoard
              .replace(/\s*(Mejor Oferta Disponible|Best Available Rate|Tarifa más conveniente)\s*$/i, "")
              .trim();
            return (
              <div
                key={`cmp-${idx}`}
                className="flex flex-col gap-2 rounded-xl border border-[#eee] bg-white p-4 shadow-sm"
              >
                <div className="flex items-start gap-2">
                  <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-fuchsia-500 to-amber-500 text-[12px] font-bold text-white">
                    {idx + 1}
                  </span>
                  <div className="min-w-0 flex-1">
                    {/* Wrap to two lines instead of truncating — narrow
                        comparison columns made one-char names like "G..."
                        useless. Stars are stacked BELOW so they don't
                        compete with the name for horizontal space. */}
                    <p
                      className="line-clamp-2 text-[14px] font-bold leading-tight text-[#0a0a0a]"
                      style={{ wordBreak: "break-word" }}
                      title={opt.hotel_name || ""}
                    >
                      {opt.hotel_name || "Hotel"}
                    </p>
                    {opt.stars ? (
                      <p className="mt-0.5 text-[11px] leading-none text-amber-500">{"★".repeat(opt.stars)}</p>
                    ) : null}
                    <p className="mt-0.5 text-[11px] text-[#666]">
                      <span className="font-semibold text-[#635bff]">{opt.supplier}</span>
                    </p>
                  </div>
                </div>

                {board && (
                  <p className="text-[12px]">
                    <span className="text-[#666]">Régimen:</span>{" "}
                    <span className="font-semibold text-[#0a0a0a]">{board}</span>
                  </p>
                )}
                {opt.recommended_room?.room_type && (
                  <p className="text-[12px]">
                    <span className="text-[#666]">Habitación:</span>{" "}
                    <span className="font-semibold text-[#0a0a0a]">{opt.recommended_room.room_type}</span>
                  </p>
                )}

                <div className="mt-1 rounded-lg bg-fuchsia-50/60 p-2">
                  <p className="text-[10px] uppercase tracking-wider text-fuchsia-700">Precio</p>
                  <p className="text-[16px] font-bold tabular-nums text-[#0a0a0a]">
                    {fmtMoney(opt.price_total) || "—"}
                  </p>
                  {opt.price_per_person && opt.price_per_person !== opt.price_total && (
                    <p className="text-[11px] text-[#666]">{fmtMoney(opt.price_per_person)} p/p</p>
                  )}
                </div>

                <div className="rounded-lg bg-amber-50/40 p-2">
                  <div className="flex items-center gap-1.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-amber-700">Ida</p>
                    {ida && redeyeBadge(ida.departure_time) && (
                      <span
                        className="rounded-full bg-orange-100 px-1.5 text-[9px] font-semibold text-orange-700"
                        title={`Salida ${ida.departure_time} — confirmar con cliente`}
                      >
                        ⚠ {redeyeBadge(ida.departure_time)}
                      </span>
                    )}
                  </div>
                  {ida ? (
                    <p className="text-[11px] text-[#0a0a0a]">
                      <span className="font-semibold">{ida.departure_time}→{ida.arrival_time}</span>
                      <span className="text-[#666]"> · {ida.departure_airport}-{ida.arrival_airport}</span>
                      {ida.airline && <span className="text-[#666]"> · {ida.airline}</span>}
                    </p>
                  ) : (
                    <p className="text-[11px] italic text-[#999]">sin datos</p>
                  )}
                </div>

                <div className="rounded-lg bg-fuchsia-50/40 p-2">
                  <div className="flex items-center gap-1.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-fuchsia-700">Vuelta</p>
                    {vuelta && redeyeBadge(vuelta.departure_time) && (
                      <span
                        className="rounded-full bg-orange-100 px-1.5 text-[9px] font-semibold text-orange-700"
                        title={`Salida ${vuelta.departure_time} — confirmar con cliente`}
                      >
                        ⚠ {redeyeBadge(vuelta.departure_time)}
                      </span>
                    )}
                  </div>
                  {vuelta ? (
                    <p className="text-[11px] text-[#0a0a0a]">
                      <span className="font-semibold">{vuelta.departure_time}→{vuelta.arrival_time}</span>
                      <span className="text-[#666]"> · {vuelta.departure_airport}-{vuelta.arrival_airport}</span>
                      {vuelta.airline && <span className="text-[#666]"> · {vuelta.airline}</span>}
                    </p>
                  ) : (
                    <p className="text-[11px] italic text-[#999]">sin datos — verificar en portal</p>
                  )}
                </div>

                {(opt.origin_mismatch || opt.return_mismatch) && (
                  <p className="rounded-md bg-amber-100 px-2 py-1 text-[10px] font-semibold text-amber-800">
                    ⚠ Aeropuerto alternativo — confirmar con cliente
                  </p>
                )}
              </div>
            );
          })}
        </div>

        <div className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-[11px] text-[#666]">
            Copia el mensaje y pégalo directo en WhatsApp Web — incluye precio, vuelos, régimen y habitación.
          </p>
          <button
            type="button"
            onClick={handleCopy}
            className={`inline-flex items-center gap-2 rounded-full px-4 py-2 text-[12px] font-bold text-white shadow-sm transition-colors ${
              copied ? "bg-emerald-600" : "bg-fuchsia-600 hover:bg-fuchsia-700"
            }`}
          >
            {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
            {copied ? "Copiado" : "Copiar para WhatsApp"}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function Detail({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div>
      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#bbb]">
        <span className="[&>svg]:h-3 [&>svg]:w-3 [&>svg]:stroke-[1.5]">{icon}</span>
        {label}
      </div>
      <p className="mt-1.5 text-[15px] font-medium text-[#333]">{value}</p>
    </div>
  );
}

function SupplierStatusPill({
  status,
  source,
  count,
}: {
  status: PendingQuote["supplier_status"];
  source?: string;
  count: number;
}) {
  if (status === "searching") {
    return (
      <span className="rounded-full bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-600">
        Buscando
      </span>
    );
  }
  if (status === "error" && count === 0) {
    return (
      <span className="rounded-full bg-red-500/10 px-2 py-0.5 text-[10px] font-semibold text-red-500">
        Error
      </span>
    );
  }
  // status===done or partial-success: render nothing. The suggestions
  // list below already communicates the result count.
  return null;
}
