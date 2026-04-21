"use client";

import { useState, forwardRef, useImperativeHandle, useEffect, useRef } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { submitPrices } from "@/lib/api";
import {
  Send,
  Plus,
  X,
  Check,
  Loader2,
  Hotel,
  Plane,
  FileText,
  Eraser,
} from "lucide-react";

const ease = [0.23, 1, 0.32, 1] as const;

export const PROVIDERS = [
  "Travel Inn", "Hotel DO", "Expedia TAAP", "Euromundo", "Europamundo",
  "Magnicharters", "Ruta Maya", "RIU PRO", "AOL Xcaret", "Azabache",
  "Imacop", "Sierra Madre", "Lomas Travel", "Xiinbal", "Barcelo Pro",
  "Assist Card", "Compranet", "Cafe Mega Travel", "Nefertari", "Otro",
];

/**
 * Find the closest matching provider from the dropdown list given an
 * arbitrary supplier string from the scraper. Mirrors the dev branch
 * fuzzy match: lowercase + first-word substring. Falls back to the
 * raw input if no match (which the dropdown will then ignore).
 */
export function matchProvider(supplier: string | undefined): string {
  if (!supplier) return "Travel Inn";
  // Normalize both sides by stripping all whitespace so "TravelInn"
  // (scraper) matches "Travel Inn" (dropdown label). Explicit aliases
  // come first for the handful of scrapers we control directly.
  const normalize = (s: string) => s.toLowerCase().replace(/\s+/g, "");
  const needle = normalize(supplier);
  const aliases: Record<string, string> = {
    "travelinn": "Travel Inn",
    "traveinn": "Travel Inn",
    "hoteldo": "Hotel DO",
    "xiinbal": "Xiinbal",
    "azabache": "Azabache",
  };
  if (aliases[needle]) return aliases[needle];
  for (const p of PROVIDERS) {
    if (normalize(p) === needle) return p;
  }
  for (const p of PROVIDERS) {
    if (normalize(p).includes(needle) || needle.includes(normalize(p))) return p;
  }
  return supplier;
}

interface PriceOption {
  provider: string;
  hotel: string;
  price_per_person: string;
  flight_airline: string;         // Ida carrier
  flight_airline_vuelta: string;  // Regreso carrier (can differ from ida)
  // Split into ida + vuelta so each direction has its own visible
  // text field — TravelInn often returns long route+time strings
  // that don't fit in a single field. Submitted to the backend
  // as a combined "flight_schedule" string for compatibility with
  // the existing /api/submit-prices endpoint.
  flight_schedule_ida: string;
  flight_schedule_vuelta: string;
  notes: string;
  // True when price_per_person came directly from a TravelInn combo
  // (cheapest_combo banner or hotel header Usar). Flips to false on
  // any room/flight picker change or manual edit, signaling to the
  // agent that the displayed price is composed from independent
  // pieces and should be sanity-checked on TravelInn before quoting.
  verified?: boolean;
}

const emptyOption: PriceOption = {
  provider: "Travel Inn",
  hotel: "",
  price_per_person: "",
  flight_airline: "",
  flight_airline_vuelta: "",
  flight_schedule_ida: "",
  flight_schedule_vuelta: "",
  notes: "",
  verified: false,
};

// Format a number as MXN currency string (matches the dev format).
function fmtMoney(n: number): string {
  return "$" + Math.round(n).toLocaleString("es-MX");
}

// Parse a money-formatted string back to a number ("$12,345" -> 12345).
function parseMoney(s: string): number {
  if (!s) return 0;
  const cleaned = s.replace(/[$,\s]/g, "");
  const n = parseFloat(cleaned);
  return isNaN(n) ? 0 : n;
}

interface QuoteFormProps {
  sessionId: string;
  clientName: string;
  /** Total traveler count for auto-calculating the package total
   *  (price_per_person × travelers). Defaults to 1. */
  totalTravelers?: number;
  onSubmitted: () => void;
}

// Imperative handle exposed via ref so a parent (e.g. QuoteCard) can
// pre-fill the form when the agent clicks "Usar esta opción" on a
// scraper-suggested option. The parent gets to add a new option without
// having to lift the entire options state up.
//
// addOption: append (or replace first empty) — used by the row Usar button.
// updateLastOption: replace fields in the most recent option in place —
//   used by per-room and per-flight Usar buttons in the dropdowns, so the
//   agent can swap a room/flight without losing the rest of the option
//   they already filled in.
export interface QuoteFormHandle {
  addOption: (partial: Partial<PriceOption>) => void;
  updateLastOption: (partial: Partial<PriceOption>) => void;
}

export const QuoteForm = forwardRef<QuoteFormHandle, QuoteFormProps>(
function QuoteForm({ sessionId, clientName, totalTravelers = 1, onSubmitted }, ref) {
  const [options, setOptions] = useState<PriceOption[]>([{ ...emptyOption }]);
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  // Index of the option that just got filled/updated by a Usar click,
  // used to play a brief highlight animation so the agent visually
  // tracks WHICH card received the latest data.
  const [flashedIndex, setFlashedIndex] = useState<number | null>(null);
  const flashTimer = useRef<number | null>(null);

  // Compute the auto-total for an option from its per-person price ×
  // travelers count. Returns "" when there's no price yet.
  function totalForOption(opt: PriceOption): string {
    const pp = parseMoney(opt.price_per_person);
    if (pp <= 0) return "";
    return fmtMoney(pp * totalTravelers);
  }

  // Briefly flash an option index so the agent sees which card got filled.
  function flash(idx: number) {
    setFlashedIndex(idx);
    if (flashTimer.current) window.clearTimeout(flashTimer.current);
    flashTimer.current = window.setTimeout(() => setFlashedIndex(null), 1200);
  }

  useEffect(() => {
    return () => {
      if (flashTimer.current) window.clearTimeout(flashTimer.current);
    };
  }, []);

  // The "next target" — the option that will receive the next Usar click.
  // Rule: first empty option, OR the last option if all are filled.
  // Matches the addOption logic so the visual indicator is honest.
  function nextTargetIndex(opts: PriceOption[]): number {
    const empty = opts.findIndex((o) => !o.hotel && !o.price_per_person);
    return empty >= 0 ? empty : opts.length - 1;
  }
  const nextIdx = nextTargetIndex(options);

  useImperativeHandle(ref, () => ({
    addOption(partial) {
      setOptions((prev) => {
        // Always REPLACE the next-target option (first empty, or last
        // if all are filled). Never auto-append a new card. The user
        // explicitly creates new cards via the "+ Agregar opción"
        // button — that way picking different rooms/flights keeps
        // refining the same card instead of accidentally spawning
        // duplicates.
        const empty = prev.findIndex((o) => !o.hotel && !o.price_per_person);
        const idx = empty >= 0 ? empty : prev.length - 1;
        const merged: PriceOption = { ...emptyOption, ...partial };
        const next = [...prev];
        next[idx] = merged;
        flash(idx);
        return next;
      });
    },
    updateLastOption(partial) {
      // Replace fields in the most recently filled option (the one the
      // agent just added via addOption). Used by per-room / per-flight
      // Usar buttons inside the dropdowns so the agent can swap a room
      // or flight without losing the hotel + price they already chose.
      setOptions((prev) => {
        if (prev.length === 0) return prev;
        // Find the LAST non-empty option, falling back to the very last.
        let idx = prev.length - 1;
        for (let i = prev.length - 1; i >= 0; i--) {
          if (prev[i].hotel || prev[i].price_per_person) {
            idx = i;
            break;
          }
        }
        const next = [...prev];
        next[idx] = { ...next[idx], ...partial };
        flash(idx);
        return next;
      });
    },
  }));

  function clearOption(index: number) {
    setOptions((prev) => {
      const next = [...prev];
      next[index] = { ...emptyOption };
      return next;
    });
  }

  function updateOption(index: number, field: keyof PriceOption, value: string) {
    const updated = [...options];
    // Manual edit invalidates the "verified" badge — the displayed price
    // is no longer guaranteed to match a TravelInn combo.
    updated[index] = { ...updated[index], [field]: value, verified: false };
    setOptions(updated);
  }

  function addOption() {
    setOptions([...options, { ...emptyOption }]);
  }

  function removeOption(index: number) {
    if (options.length <= 1) return;
    setOptions(options.filter((_, i) => i !== index));
  }

  async function handleSubmit() {
    const valid = options.filter((o) => o.hotel && o.price_per_person);
    if (valid.length === 0) return;
    setSubmitting(true);
    try {
      // Backend's /api/submit-prices expects a single `flight_schedule`
      // string per option. Combine the split ida/vuelta fields into the
      // legacy "Ida ... / Regreso ..." shape so we don't have to touch
      // the backend or chat.py's quotation formatter.
      const payload = valid.map((o) => {
        const parts: string[] = [];
        if (o.flight_schedule_ida) parts.push(`Ida: ${o.flight_schedule_ida}`);
        if (o.flight_schedule_vuelta) parts.push(`Regreso: ${o.flight_schedule_vuelta}`);
        const flight_schedule = parts.join(" / ");
        return {
          provider: o.provider,
          hotel: o.hotel,
          price_per_person: o.price_per_person,
          flight_airline: o.flight_airline,
          // Both airlines + split schedule legs sent so chat.py's
          // generate_quotation can render each leg on its own line
          // (airline · aeropuertos · horario). Without these the
          // WhatsApp output only got a combined string with no carrier.
          flight_airline_vuelta: o.flight_airline_vuelta || o.flight_airline,
          flight_schedule_ida: o.flight_schedule_ida,
          flight_schedule_vuelta: o.flight_schedule_vuelta,
          flight_schedule,
          notes: o.notes,
        };
      });
      await submitPrices(sessionId, payload);
      setSubmitted(true);
      onSubmitted();
    } catch (e) {
      console.error(e);
    } finally {
      setSubmitting(false);
    }
  }

  if (submitted) {
    return (
      <motion.div
        initial={{ opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ ease }}
        className="flex flex-col items-center py-12"
      >
        <div className="flex h-12 w-12 items-center justify-center rounded-lg bg-emerald-500">
          <Check className="h-6 w-6 text-white" strokeWidth={2.5} />
        </div>
        <h3 className="mt-5 text-[16px] font-semibold text-[#0a0a0a]">
          Cotización enviada
        </h3>
        <p className="mt-1 text-[14px] text-[#999]">
          {clientName} recibirá su cotización
        </p>
      </motion.div>
    );
  }

  return (
    <div className="space-y-4" role="form" aria-label="Formulario de cotización">
      <div className="flex items-center justify-between">
        <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">
          Opciones de precio
        </p>
        <p className="text-[12px] text-[#bbb]">
          Sugerido: 2-3 opciones
        </p>
      </div>

      <div className="max-h-[70vh] space-y-7 overflow-y-auto overflow-x-hidden pr-1">
      <AnimatePresence>
        {options.map((opt, i) => {
          const isNext = i === nextIdx;
          const isFlashed = i === flashedIndex;
          const hasContent = !!(opt.hotel || opt.price_per_person);
          return (
          <div key={i}>
          {/* Visible divider before every option except the first.
              Makes the boundary between options unmissable so the
              agent never confuses where one ends and the next begins. */}
          {i > 0 && (
            <div className="my-6 flex items-center gap-3" aria-hidden="true">
              <div className="h-px flex-1 bg-gradient-to-r from-transparent via-[#635bff]/30 to-[#635bff]/30" />
              <span className="rounded-full border border-[#635bff]/30 bg-white px-3 py-1 text-[10px] font-bold uppercase tracking-[0.12em] text-[#635bff]">
                Opción {i + 1}
              </span>
              <div className="h-px flex-1 bg-gradient-to-l from-transparent via-[#635bff]/30 to-[#635bff]/30" />
            </div>
          )}
          <motion.div
            initial={{ opacity: 0, y: 8 }}
            animate={{
              opacity: 1,
              y: 0,
              // Brief background pulse when this option just got filled
              backgroundColor: isFlashed
                ? "rgba(99, 91, 255, 0.10)"
                : "rgba(255, 255, 255, 0.92)",
              borderColor: isFlashed
                ? "rgba(99, 91, 255, 0.55)"
                : isNext
                  ? "rgba(99, 91, 255, 0.40)"
                  : "rgba(99, 91, 255, 0.18)",
            }}
            exit={{ opacity: 0, height: 0 }}
            transition={{
              ease,
              backgroundColor: { duration: 0.6 },
              borderColor: { duration: 0.3 },
            }}
            className="rounded-xl border-2 p-5 backdrop-blur-sm"
            style={{ boxShadow: "0 4px 12px rgba(99, 91, 255, 0.06)" }}
          >
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="text-[14px] font-semibold text-[#635bff]">
                  Opción {i + 1}
                </span>
                {isNext && (
                  <span className="rounded-full bg-[#635bff]/10 px-2 py-0.5 text-[9px] font-bold uppercase tracking-[0.08em] text-[#635bff]">
                    Próxima
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1">
                {/* Limpiar — clears this option's fields without
                    deleting the card. Always available so the agent
                    can wipe data and start over without losing the
                    card slot. */}
                {hasContent && (
                  <button
                    type="button"
                    onClick={() => clearOption(i)}
                    className="rounded-md p-1 text-[#ccc] transition-colors hover:bg-amber-50 hover:text-amber-500"
                    aria-label="Limpiar campos de esta opción"
                    title="Limpiar campos"
                  >
                    <Eraser className="h-3.5 w-3.5" />
                  </button>
                )}
                {/* Eliminar — removes the entire option card. Only
                    when there are 2+ options so the form always
                    has at least one. */}
                {options.length > 1 && (
                  <button
                    type="button"
                    onClick={() => removeOption(i)}
                    className="rounded-md p-1 text-[#ccc] transition-colors hover:bg-red-50 hover:text-red-400"
                    aria-label="Eliminar opción"
                    title="Eliminar opción"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              {/* Provider — plain text input. Auto-filled by `Usar`
                  via matchProvider(), and the agent can edit it
                  freely when the scraper doesn't recognize the
                  supplier. Kept as text because the dropdown's 20
                  options were friction for a field that's 95%
                  correct from the card click. */}
              <FormField label="Proveedor" icon={<Hotel />}>
                <input
                  type="text"
                  value={opt.provider}
                  onChange={(e) => updateOption(i, "provider", e.target.value)}
                  list={`proveedores-${i}`}
                  className="h-9 w-full rounded-lg border border-black/[0.1] bg-white px-3 text-[14px] text-[#0a0a0a] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                  aria-label="Proveedor"
                  placeholder="Travel Inn, Xiinbal, Hotel DO, ..."
                />
                <datalist id={`proveedores-${i}`}>
                  {PROVIDERS.map((p) => (
                    <option key={p} value={p} />
                  ))}
                </datalist>
              </FormField>

              {/* Price PER PERSON. The package_total field below is
                  computed automatically as price_per_person × travelers.
                  Verified/Aproximado badge tells the agent whether the
                  number came directly from a TravelInn combo or was
                  composed from independent room/flight pieces. */}
              <FormField label="Precio por persona" icon={<FileText />}>
                <div className="relative">
                  <input
                    type="text"
                    placeholder="$0,000"
                    value={opt.price_per_person}
                    onChange={(e) => updateOption(i, "price_per_person", e.target.value)}
                    className="h-9 w-full rounded-lg border border-black/[0.1] bg-white px-3 pr-[88px] text-[14px] font-semibold text-[#0a0a0a] placeholder-[#ccc] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                    aria-label="Precio por persona"
                  />
                  {opt.price_per_person ? (
                    opt.verified ? (
                      <span
                        className="pointer-events-none absolute right-1.5 top-1/2 -translate-y-1/2 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide text-emerald-700"
                        title="Precio verificado: extraído directamente de TravelInn para esta combinación exacta"
                      >
                        ✓ Verificado
                      </span>
                    ) : (
                      <span
                        className="pointer-events-none absolute right-1.5 top-1/2 -translate-y-1/2 rounded-md border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[9px] font-bold uppercase tracking-wide text-amber-700"
                        title="Precio aproximado: calculado a partir de componentes independientes (habitación + ida + vuelta). Verificar en TravelInn antes de cotizar al cliente."
                      >
                        ≈ Aprox
                      </span>
                    )
                  ) : null}
                </div>
              </FormField>

              {/* Hotel — full-width textarea so long hotel+room
                  combos wrap instead of truncating at the right edge. */}
              <div className="col-span-2">
                <FormField label="Hotel / Habitación">
                  <textarea
                    placeholder="Nombre del hotel y tipo de habitación"
                    value={opt.hotel}
                    onChange={(e) => updateOption(i, "hotel", e.target.value)}
                    rows={2}
                    className="min-h-[56px] w-full resize-y rounded-lg border border-black/[0.1] bg-white px-3 py-2 text-[14px] text-[#0a0a0a] placeholder-[#ccc] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                    aria-label="Hotel"
                  />
                </FormField>
              </div>

              {/* Paquete total alone on its row, full width —
                  the Aerolínea standalone field was removed since
                  airline now lives inline with each flight row. */}
              <div className="col-span-2">
                <FormField label={`Paquete total (${totalTravelers} pax)`}>
                  <input
                    type="text"
                    readOnly
                    value={totalForOption(opt)}
                    placeholder="$0,000"
                    className="h-10 w-full rounded-lg border border-black/[0.1] bg-[#f4f4f5] px-3 text-[15px] font-bold text-[#0a0a0a] placeholder-[#ccc] outline-none"
                    aria-label="Total para todos los viajeros"
                    tabIndex={-1}
                  />
                </FormField>
              </div>

              {/* Two identical airline+schedule rows — one for ida,
                  one for regreso. Equal columns so the four inputs
                  form a tidy 2×2 grid. */}
              <div className="col-span-2 grid grid-cols-2 gap-3">
                <FormField label="Aerolínea ida" icon={<Plane />}>
                  <input
                    type="text"
                    placeholder="ej. Aeroméxico"
                    value={opt.flight_airline}
                    onChange={(e) => updateOption(i, "flight_airline", e.target.value)}
                    className="h-9 w-full rounded-lg border border-black/[0.1] bg-white px-3 text-[14px] text-[#0a0a0a] placeholder-[#ccc] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                    aria-label="Aerolínea ida"
                  />
                </FormField>
                <FormField label="Horario ida">
                  <input
                    type="text"
                    placeholder="ej. 12:15-13:37 MEX-SJD Directo"
                    value={opt.flight_schedule_ida}
                    onChange={(e) => updateOption(i, "flight_schedule_ida", e.target.value)}
                    className="h-9 w-full rounded-lg border border-black/[0.1] bg-white px-3 text-[14px] text-[#0a0a0a] placeholder-[#ccc] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                    aria-label="Horario ida"
                  />
                </FormField>
                <FormField label="Aerolínea regreso" icon={<Plane />}>
                  <input
                    type="text"
                    placeholder="ej. VIVA AEROBUS"
                    value={opt.flight_airline_vuelta}
                    onChange={(e) => updateOption(i, "flight_airline_vuelta", e.target.value)}
                    className="h-9 w-full rounded-lg border border-black/[0.1] bg-white px-3 text-[14px] text-[#0a0a0a] placeholder-[#ccc] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                    aria-label="Aerolínea regreso"
                  />
                </FormField>
                <FormField label="Horario regreso">
                  <input
                    type="text"
                    placeholder="ej. 19:55-23:05 SJD-MEX Directo"
                    value={opt.flight_schedule_vuelta}
                    onChange={(e) => updateOption(i, "flight_schedule_vuelta", e.target.value)}
                    className="h-9 w-full rounded-lg border border-black/[0.1] bg-white px-3 text-[14px] text-[#0a0a0a] placeholder-[#ccc] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                    aria-label="Horario regreso"
                  />
                </FormField>
              </div>

              {/* Notas — textarea so comments / conditions wrap. */}
              <div className="col-span-2">
                <FormField label="Notas">
                  <textarea
                    placeholder="Opcional — condiciones, observaciones, cortesías…"
                    value={opt.notes}
                    onChange={(e) => updateOption(i, "notes", e.target.value)}
                    rows={3}
                    className="min-h-[72px] w-full resize-y rounded-lg border border-black/[0.1] bg-white px-3 py-2 text-[14px] text-[#0a0a0a] placeholder-[#ccc] outline-none transition-all duration-200 focus:border-[#635bff]/40 focus:ring-2 focus:ring-[#635bff]/10"
                    aria-label="Notas"
                  />
                </FormField>
              </div>
            </div>
          </motion.div>
          </div>
          );
        })}
      </AnimatePresence>
      </div>

      {/* Add option */}
      <motion.button
        onClick={addOption}
        className="flex h-10 w-full items-center justify-center gap-2 rounded-xl border border-dashed border-black/[0.1] text-[14px] font-medium text-[#aaa] transition-all duration-200 hover:border-[#635bff]/30 hover:text-[#635bff]"
        whileHover={{ scale: 1.005 }}
        whileTap={{ scale: 0.995 }}
      >
        <Plus className="h-4 w-4" />
        Agregar opción
      </motion.button>

      {/* Submit */}
      <motion.button
        onClick={handleSubmit}
        disabled={submitting || !options.some((o) => o.hotel && o.price_per_person)}
        className="flex h-11 w-full items-center justify-center gap-2 rounded-xl text-[15px] font-semibold text-white disabled:opacity-40"
        style={{
          background: "linear-gradient(135deg, #635bff 0%, #764ba2 100%)",
          boxShadow: "0 2px 8px rgba(99,91,255,0.3)",
        }}
        whileHover={{ scale: 1.005 }}
        whileTap={{ scale: 0.98 }}
        transition={{ duration: 0.15, ease }}
      >
        {submitting ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : (
          <>
            <Send className="h-4 w-4" />
            Enviar cotización
          </>
        )}
      </motion.button>
    </div>
  );
});

function FormField({
  label,
  icon,
  children,
}: {
  label: string;
  icon?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div>
      <div className="mb-1.5 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#bbb]">
        {icon && <span className="[&>svg]:h-3 [&>svg]:w-3 [&>svg]:stroke-[1.5]">{icon}</span>}
        {label}
      </div>
      {children}
    </div>
  );
}
