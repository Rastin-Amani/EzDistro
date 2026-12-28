---
name: EzDistro Atlas — Editorial Operations Ledger
description: Flat paper-and-ink operations UI for EzDistro (Svelte 5 + Tailwind v4 + shadcn-svelte), with one rationed electric blue, mono uppercase pins, and flat hairline sheets.
colors:
  paper: "#ffffff"
  ash: "#f6f6f7"
  mist: "#e4e4e7"
  carbon: "#111113"
  muted-ink: "#62626b"
  electric-blue: "#0000ff"
  wireframe-green: "#047857"
  warning: "#8a5200"
  danger: "#c22736"
  ink-ground: "#1a1b21"
  ink-surface: "#23252d"
  ink-border: "#383b47"
  blue-dark: "#7575ff"
  green-dark: "#3fce7d"
typography:
  display:
    fontFamily: "Geist Variable, Geist, ui-sans-serif, system-ui, sans-serif"
    fontSize: "clamp(1.65rem, 1.38rem + 0.95vw, 2rem)"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: "-0.034em"
  body:
    fontFamily: "Geist Variable, Geist, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: "-0.008em"
  mono-label:
    fontFamily: "Geist Mono Variable, Geist Mono, ui-monospace, monospace"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.45
    letterSpacing: "0.075em"
  metric-count:
    fontSize: "1.85rem–2.05rem"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "-0.04em"
rounded:
  chip: "6px (rounded-md)"
  field: "8px (rounded-lg)"
  surface: "8px (rounded-lg)"
  popover: "8px–10px"
spacing:
  unit: "4px"
  sidebar: "15rem (240px)"
  page-gutter: "16px mobile / 40px desktop"
  section-gap: "24px"
components:
  button-primary:
    backgroundColor: "{colors.electric-blue}"
    textColor: "{colors.paper}"
    rounded: "{rounded.field}"
    height: "36px"
  button-outline:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.carbon}"
    border: "{colors.mist}"
    rounded: "{rounded.field}"
    height: "36px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.carbon}"
    hover: "muted"
    rounded: "{rounded.field}"
    height: "36px"
  status-badge:
    backgroundColor: "muted"
    textColor: "{colors.carbon}"
    note: "color lives in a 6px dot; label stays ink so every status clears AA"
    rounded: "6px"
  surface:
    backgroundColor: "{colors.paper}"
    border: "{colors.mist}"
    rounded: "{rounded.field}"
    shadow: "none"
  logo-block:
    backgroundColor: "{colors.electric-blue}"
    textColor: "{colors.paper}"
    rounded: "8px"
    size: "36px (desktop) / 32px (mobile)"
  nav-active-chip:
    backgroundColor: "primary/10"
    textColor: "{colors.carbon}"
    icon: "{colors.electric-blue}"
---

## Overview

EzDistro is a **flat editorial operations ledger** for a solo SEO operator's daily loop: Content plan → Draft → Review → Publish. The interface is Svelte 5 (runes) rendered from `frontend/` into `app/static/ui/`, built on Tailwind v4 tokens, shadcn-svelte/bits-ui primitives, and Lucide icons, with Geist Variable + Geist Mono self-hosted via `@fontsource-variable/*`. The older Jinja2/DaisyUI templates remain for partial routes and tests; new UI work lives in `frontend/src/`.

The visual system is white paper and carbon ink, structured by hairlines, spacing, and type scale — never by shadow, gradient, glow, glass, or a wall of cards. Electric blue `#0000ff` is rationed to the brand mark, the single primary action on a surface, live data nodes, focus rings, and links. Mono uppercase labels pin sections (`mono-label`, 12px minimum); display titles open top-level pages only at a restrained 2rem ceiling. Surfaces are flat hairline sheets (`surface`: 1px border, 8px radius, no shadow). Only floating layers (menus, modals, sheets, toasts, mobile dock) may carry `--shadow-pop`.

Information architecture follows the writing flow. Global navigation is **Workspace** (Overview, Websites) → **Operations** (Activity, Automation, Workers, Events) → **Account** (Plan & billing), rendered in a flat 15rem sidebar on desktop and a solid four-item mobile dock (Overview, Websites, Activity, Automation) plus a sheet for the full menu. Project tabs are a scrollable underline strip grouped Overview → Find opportunities → Opportunities → Content plan → Articles → Internal links → Parasite → Published → Index Now → Website setup → Advanced (hidden specialist tabs stay reachable by URL/build flags). The core writing workspace is three panes at ≥1280px: sticky outline (12.5rem) / writing desk / sticky context rail (19rem); two panes from 1024px; stacked on mobile.

## Colors

- Paper `#ffffff` canvas and sheets; Ash `#f6f6f7` muted fills; Mist `#e4e4e7` hairlines and dividers; Input `#cfcfd6`.
- Carbon `#111113` text and headings; muted ink `#62626b` for secondary copy (never alpha-faded foreground utilities such as `text-muted-foreground/70`, which fail AA).
- Electric blue `#0000ff`: logo block, primary filled button, active nav tint/icon, focus ring, links, live nodes. Never body text, resting icons, or decoration.
- Wireframe green `#047857` (adjusted from `#098551` so tinted status badges clear 4.5:1); warning ochre `#8a5200`; danger red `#c22736`.
- Dark theme mirrors the same rationing on ink ground `#1a1b21`: cards `#1a1b21`, surfaces `#23252d`, borders `#383b47`, text `#e9eaee`, muted `#a3a4ad`, lifted blue `#7575ff` with dark ink `#0d0e13` on fills, green `#3fce7d`, ochre `#e7bd66`.

## Typography

- **Geist Variable** for all UI and prose; body 14px (`0.875rem`) with `-0.008em` tracking. **Geist Mono Variable** for uppercase section labels, IDs, metrics, and code.
- `display-title` = `clamp(1.65rem, 1.38rem + 0.95vw, 2rem)`, 700, line-height 1.1, tracking `-0.034em`. Page titles use `PageHeader` (title + one-line subtitle + actions, closed by a hairline).
- `mono-label` = 12px minimum, 500, tracking `0.075em`, uppercase. Used for section headers inside sheets/tables and sidebar group labels; not as an eyebrow above headings.
- Headings use `text-wrap: balance`; counts use `tabular-nums`. No text below 12px anywhere in the UI.

## Shape, elevation, motion

- Radii: 8px for fields, buttons, sheets, popovers (6px chips, 4px inline code). No pills except status/count chips rendered with 6px radius.
- Elevation: flat. `--shadow-card` and `--shadow-raised` are transparent; `surface` has no shadow. Floating layers use `--shadow-pop` only.
- Motion: one authored entrance per navigation (`animate-rise` 300ms / `animate-fade` 180ms); 100ms color transitions; press scale `0.985`; skeletons use a soft opacity pulse. Respect `prefers-reduced-motion`.
- No gradients, radial glows, shimmer bars, decorative pulsing dots, inset highlights, or glass blur.

## Components (shadcn-svelte + app wrappers)

- `Button` (`$lib/components/ui/button`): variants default / outline / secondary / ghost / destructive / link; sizes sm (32px), default (36px), lg (40px), icons 36px. No inner shadow or glow; outline is card fill with mist border. Focus ring is a 2px ring using `--ring`.
- `Input` / `Textarea` / `SelectTrigger`: 36px height (sm 32px), 8px radius, flat card fill, border shift on hover, 2px ring on focus.
- `Badge` / `StatusBadge`: 24px height, 6px radius, 12px label. `StatusBadge` keeps the label ink and carries state color in a 6px dot (neutral / info / success / warning / destructive).
- `Card` / `.surface`: 8px radius, 1px mist border, no shadow, 20px padding (`--card-spacing`). Never nest sheets inside sheets for visual grouping — use hairlines and spacing.
- `Tabs` / project tab strip: underline strip (2px bottom border on active) for project sections; segmented tabs are 8px radius, muted track.
- `DropdownMenu` / `Dialog` / `Sheet`: popover surface with `--shadow-pop`, 8–10px radius, compact padding.
- App wrappers: `PageHeader`, `SectionHead`, `Empty`, `Logo` (flat blue block), `Modal`, `SelectField`, `Field`, `Lazy` (flat skeleton), `ThemeSwitcher`, `AccountMenu`, `AppShell` (skip link uses fixed transform-only reveal so focus never shifts layout).
- Dashboard pattern: one flat pipeline ledger (label + count + note in four hairline cells), a "Needs your attention" ledger of project rows with one outline action each, a compact "Behind the scenes" rail, and a collapsed "System health" disclosure with definition rows. Projects is an index ledger with four inline counts per row (published / writing / review / planned), not a card wall.
- Article workspace: sections render as finished prose (`.article-prose`, 70ch max) with an "Edit section" switch into the source form; outline exposes jump / move / delete / add; the context rail groups title & meta, checks, article facts, internal links, and collapsible publish history under one hairline sheet.
- Review / detail: the review page shows validation and Editorial QA criteria with a clear approve gate; article detail shows preview, flat accordion sections, and meta/checks rail.

## Content and voice

Plain, operational English. Titles name the object or job ("Overview", "Websites", "Activity", "Title and meta"); buttons name the action ("Add website", "Review and approve", "Save section"). No marketing eyebrows, numbered steps, exclamation, or invented metrics. Counts are described honestly as production counts, never traffic or rankings. Empty states say what to do next.

## Accessibility

WCAG AA contrast (4.5:1 body, 3:1 large; muted ink `#62626b` on white, status colors on tinted fills); focus-visible 2px ring; skip-to-content link; touch targets ≥36px interactive / 44px on mobile dock; safe-area padding for the dock and top bar; English-only; logical properties (`ps-*`, `pe-*`, `start/end`, `text-start/end`) so layouts stay direction-agnostic; reduced-motion respected.
