# Mobile UX Audit — Voyage Frontend
**Date:** 2026-04-30  
**Auditor:** Claude (Tier 3 Worker)  
**Scope:** All 37 TSX/TS files in `frontend/src/` (app pages, dashboard, components)  
**Stack:** Next.js 15 + TypeScript + Tailwind CSS + shadcn/ui + Framer Motion

---

## Executive Summary

The application demonstrates solid mobile-first intent — hamburger menu, mobile drawer,
sticky headers, ARIA labels throughout — but has specific critical issues around viewport
configuration, input font sizes, and responsive table layouts that will harm usability on
small screens.

**18 issues found: 1 Critical, 9 High, 5 Medium, 3 Low.**

---

## Findings

### CRITICAL

#### 1. Missing Viewport Meta Tag
**File:** `app/layout.tsx` (entire file)  
**Issue:** The root layout contains no `<meta name="viewport" ...>` tag. iOS Safari
defaults to a 980px viewport width (desktop mode), zooming out all content. Responsive
Tailwind breakpoints exist but are useless without this tag.

**Fix:**
```tsx
export const metadata: Metadata = {
  viewport: "width=device-width, initial-scale=1, viewport-fit=cover",
  // ...rest
};
```

---

### HIGH

#### 2. Table Layout — No Horizontal Scroll Fallback
**File:** `app/dashboard/history/page.tsx` lines 110–174  
**Issue:** Standard `<table>` with `hidden … md:table-cell` columns for "Fechas" and
"Canal". No `overflow-x-auto` wrapper. On mobile the hidden columns are gone entirely
(no fallback data presentation) and the table can still overflow without scroll affordance.

**Fix:** Wrap in `<div className="overflow-x-auto">` or render a card list on mobile:
```tsx
// Mobile-only card view
{filtered.map(item => (
  <div key={item.session_id} className="md:hidden rounded-lg border p-4 mb-3">
    <p className="font-semibold">{item.client_name}</p>
    <p className="text-sm text-gray-500">{item.destino} · {formatDate(item.fecha_ida)}</p>
    <p className="text-xs text-gray-400">{item.canal}</p>
  </div>
))}
```

#### 3. Monitor Page Row Overflow Risk
**File:** `app/dashboard/monitor/page.tsx` lines 175–224  
**Issue:** Each conversation row packs avatar + name + flags + destination + count +
channel badge + archive + delete into a `flex` container without `flex-wrap`. On
iPhone SE (375 px) and narrower, the trailing buttons overflow.

**Fix:** Split into two rows on small screens:
```tsx
<div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-4 px-4 py-3">
  <div className="flex items-center gap-3 flex-1 min-w-0">{/* identity */}</div>
  <div className="flex items-center gap-2 justify-between sm:justify-end">{/* actions */}</div>
</div>
```

#### 4. Quote Card Header Breaks Below 375 px
**File:** `components/quote-card.tsx` lines 868–923  
**Issue:** `flex items-center justify-between` with Chat link + WhatsApp badge on one side
and avatar/name on the other. Below 375 px the two sides overlap or push horizontally.

**Fix:**
```tsx
<div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between px-6 py-5">
```

#### 5. Transcript Page — Four Status Pills Won't Fit on One Line
**File:** `app/dashboard/transcript/[id]/page.tsx` lines 342–360  
**Issue:** "Nuevo / Cotizado / Reservado / Perdido" rendered as four `rounded-full`
pills in a `flex gap-2` row. On a 375 px phone they don't all fit cleanly alongside
the back-button; pills wrap or clip.

**Fix:**
```tsx
<div className="flex flex-wrap gap-1.5 sm:gap-2">
  {statusOptions.map(s => (
    <button className="rounded-full border px-2 py-1 text-[10px] sm:text-[12px] font-semibold whitespace-nowrap" ...>
      {s.label}
    </button>
  ))}
</div>
```

#### 6. Input Font Sizes Below 16 px Trigger iOS Auto-Zoom
**Files & lines:**
- `app/login/page.tsx` line 115 — `text-[15px]`
- `app/dashboard/history/page.tsx` line 84 — `text-[14px]`
- `components/quote-form.tsx` lines 406, 428, 461 — `text-[14px]` / `text-[15px]`

**Issue:** iOS Safari zooms in automatically when the user taps an input whose
`font-size` is below 16 px. All form inputs in this app use 14–15 px.

**Fix:** Change every form input to `text-base` (16 px) on mobile:
```tsx
className="... text-base sm:text-[14px] ..."
```

#### 7. Missing Focus / Tap Styles on Interactive Elements
**Files:** `components/sidebar.tsx` lines 192–226; `components/quote-card.tsx` buttons;
`app/dashboard/monitor/page.tsx` archive/delete buttons.  
**Issue:** Elements have `hover:` styles for desktop but no `focus-visible:` ring.
WCAG 2.1 AA requires visible focus indicators.

**Fix:** Add to all interactive elements:
```tsx
"focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-[#635bff]"
```

#### 8. Touch Targets Below 44 px Minimum
**File:** `app/dashboard/monitor/page.tsx` lines 201–207  
**Issue:** Archive and delete buttons are `h-7 w-7` (28 × 28 px). WCAG 2.5.5 target
size is 44 × 44 px. Fingers are typically 10–15 mm; a 28 px button (~5.6 mm) causes
frequent mis-taps and accidental archives/deletes.

**Fix:** Increase to `h-11 w-11` (44 × 44 px).

#### 9. Snapshot Modal — Flight Pills Overflow on Narrow Screens
**File:** `app/dashboard/transcript/[id]/page.tsx` lines 693–862  
**Issue:** The historical snapshot modal renders flight details as inline pills:
`{dep}→{arr} {dt}–{at} · {airline}`. On a 288 px content width (320 px phone minus
padding) these multi-segment pills overflow without scroll.

**Fix:** Stack flight segments vertically on mobile:
```tsx
<div className="flex flex-col sm:flex-row sm:flex-wrap sm:gap-1.5 gap-1 text-[11px]">
  <span>{dir}: {dep}→{arr}</span>
  {dt && at && <span className="text-[#888]">{dt}–{at}</span>}
  {airline && <span className="text-[#888]">· {airline}</span>}
</div>
```

#### 10. Hamburger Button — Low Visual Weight
**File:** `components/dashboard-shell.tsx` lines 47–62  
**Issue:** Menu icon color `text-[#444]` on white background provides only ~3.8:1
contrast, just above the AA minimum and not noticeable at a glance. No `focus-visible`
ring. New mobile users may miss it.

**Fix:**
```tsx
className="flex h-12 w-12 items-center justify-center rounded-lg text-[#0a0a0a]
           hover:bg-black/[0.04] active:bg-black/[0.08]
           focus-visible:ring-2 focus-visible:ring-[#635bff]"
```

---

### MEDIUM

#### 11. Sidebar Drawer Width Squeezes Content on Small Phones
**File:** `components/sidebar.tsx` lines 107–110  
**Issue:** Drawer is always 260 px wide. On a 320 px phone it occupies 81 % of the
viewport, leaving 60 px for main content behind the backdrop.

**Fix:** Full-width on phones, fixed on larger screens:
```tsx
"w-full sm:w-[260px]"
```

#### 12. Two-Column Form Grid Too Narrow on Mobile
**File:** `components/quote-form.tsx` line 395  
**Issue:** `grid grid-cols-2 gap-3` — each field is ~181 px on a 375 px phone. A
14 px "Travel Inn" label overflows its column.

**Fix:** Single-column on mobile:
```tsx
"grid grid-cols-1 sm:grid-cols-2 gap-3"
```

#### 13. Three Sticky Elements Stack on Transcript Page
**File:** `app/dashboard/transcript/[id]/page.tsx` lines 296–542  
**Issue:** Header (~56 px) + search-history strip (~52 px) + quick-replies drawer
(~48 px+) all `sticky top-0`. On an iPhone 8 (667 px tall) the chat list starts 156 px
down, leaving only 511 px for messages.

**Fix:** Collapse search-history on mobile:
```tsx
<div className="... hidden sm:block"> {/* search history strip */} </div>
```
And reduce header padding: `px-4 py-2 sm:px-6 sm:py-4`.

#### 14. Textarea `resize-y` Handle Unusable on Touch
**File:** `components/quote-form.tsx` lines 458–465, 535–543  
**Issue:** `resize-y` renders a tiny drag handle in the corner. On touch screens this
handle is ~8 × 8 px and conflicts with page scroll.

**Fix:** Disable on mobile:
```tsx
"resize-none sm:resize-y"
```

#### 15. Hardcoded Font Sizes — No Responsive Scaling
**Files:** Multiple dashboard pages.  
**Issue:** Headings use `text-[22px]`/`text-[24px]` at all breakpoints. On a 320 px
phone a 22 px heading wraps awkwardly and wastes vertical space.

**Fix:** Use Tailwind responsive scale:
```tsx
"text-lg sm:text-xl md:text-[22px]"
```

---

### LOW

#### 16. No Loading Skeleton During Async Supplier Search
**File:** `components/quote-card.tsx` lines 963–976  
**Issue:** While searching, the suggestions area is blank except for a text status line.
On slow mobile connections users see empty space.

**Fix:** Add 3 pulse skeleton rows while `status === "searching"`.

#### 17. Sidebar Drawer — No Swipe-to-Close Gesture
**File:** `components/sidebar.tsx` lines 93–246  
**Issue:** The drawer opens via hamburger tap but doesn't support swipe-left to close.
Expected native mobile pattern; backdrop click and close button work, but the gesture
is missing.

**Fix:** Use Framer Motion `drag="x"` with `onDragEnd` velocity check:
```tsx
drag="x"
dragConstraints={{ left: -260 }}
onDragEnd={(_, info) => { if (info.velocity.x < -500) onMobileClose?.(); }}
```

#### 18. Sparkline SVG Aspect Ratio Distorts on Mobile
**File:** `app/dashboard/metrics/page.tsx` lines 24–41  
**Issue:** `viewBox="0 0 120 36"` with `preserveAspectRatio="none"` and `w-full`.
On a 300 px container the chart is squashed/stretched. The SVG is `aria-hidden`
(decorative only) so impact is purely aesthetic.

**Fix:** `preserveAspectRatio="xMidYMid meet"` and `className="h-8 w-full sm:h-9"`.

---

## What Is Done Well

- Hamburger menu and mobile drawer are present and functional.
- Backdrop click dismisses modals and drawers.
- ARIA labels on all buttons, links, and form fields.
- Most primary CTAs are 44 × 44 px or larger.
- Framer Motion animations are additive (do not block interaction).
- Color contrast passes AA on all primary text.
- No hover-only interactions — all functionality is tap-accessible.
- Responsive grid with `sm:` / `md:` breakpoints used consistently in most layouts.

---

## Summary Table

| Severity | Count | Top Example |
|----------|------:|-------------|
| Critical | 1 | Viewport meta tag missing — app is 980 px wide on iOS by default |
| High | 9 | iOS input zoom, 28 px touch targets, table overflow |
| Medium | 5 | Sticky header stack, two-column form too narrow on mobile |
| Low | 3 | Loading skeletons, swipe gesture, sparkline distortion |
| **Total** | **18** | |

---

## Remediation Priority

**Phase 1 — fix before next user-facing release**
1. Add `viewport` meta to `layout.tsx` (1 line)
2. Set all form inputs to `text-base` on mobile (prevents iOS zoom)

**Phase 2 — within one sprint**
3. History page: card view or `overflow-x-auto` wrapper on table
4. Monitor page: archive/delete buttons → `h-11 w-11`
5. Transcript page: status pills → `flex-wrap`
6. All interactive elements: `focus-visible:ring-2`
7. Snapshot modal: stack flight details vertically

**Phase 3 — within two sprints**
8. Responsive typography (`text-lg sm:text-xl`)
9. Quote form: `grid-cols-1 sm:grid-cols-2`
10. Transcript sticky headers: collapse search-history on mobile
11. Sidebar drawer: full-width on phones

**Phase 4 — polish / nice-to-have**
12. Loading skeletons
13. Swipe-to-close gesture
14. Sparkline aspect ratio

---

## Testing Recommendations

Real devices to hit before shipping any Phase 1/2 fixes:
- iPhone SE (375 × 667) — covers the smallest common viewport
- iPhone 12 (390 × 844) — current mainstream iOS
- Pixel 5 (393 × 851) — mainstream Android

Tools:
- Chrome DevTools responsive mode at 320, 375, 412 px
- Safari on iOS for actual zoom-on-input behavior
- Lighthouse mobile (Accessibility tab)
- axe DevTools for WCAG compliance

Flows to exercise:
1. Login on 320 px (does auto-zoom fire?)
2. Sidebar open/close on iPhone SE
3. History table on 375 px (scroll vs overflow)
4. Transcript sticky header depth on short viewport (iPhone SE portrait)
5. Quote form datalist on 320 px (field wide enough?)
