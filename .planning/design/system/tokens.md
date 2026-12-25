# Design tokens

**Created**: 2026-12-22 · **Direction**: civic utility (see `.planning/design-config.md`)

These tokens are binding for every screen. They are implemented as CSS custom properties in `frontend/src/styles/tokens.css` and used through CSS modules. There's no Tailwind.

## Colors

| Token | Value | Usage | Contrast checked |
|---|---|---|---|
| `--color-bg` | `#F7F6F2` | Page background (warm off-white) | text 15.3:1 |
| `--color-surface` | `#FFFFFF` | Cards, inputs, panels | |
| `--color-surface-sunken` | `#EFEDE7` | Notice boxes, the photo drop area, read-only blocks | |
| `--color-text` | `#1B1F23` | Body text and headings | 15.3:1 on bg |
| `--color-text-secondary` | `#4A5159` | Hints, metadata, captions | 7.4:1 on bg, 8.0:1 on surface |
| `--color-border` | `#D4D1C8` | Dividers, card edges (decorative) | |
| `--color-border-strong` | `#7C828A` | Input and checkbox borders (non-text UI) | 3.9:1 on surface |
| `--color-primary` | `#0B6E69` | The single primary button, links, the selected state | white on it 6.1:1; as text on bg 5.6:1 |
| `--color-primary-hover` | `#085853` | Primary hover and active | white on it 8.3:1 |
| `--color-on-primary` | `#FFFFFF` | Text on primary | |
| `--color-focus` | `#0B6E69` | 3 px focus ring with a 2 px offset, on light surfaces | 5.6:1 on bg |
| `--color-focus-on-dark` | `#FFFFFF` | Focus ring on dark or saturated surfaces (the 911 banner) | 6.6:1 on emergency |
| `--color-disabled-bg` | `#DAD7CF` | Disabled button | |
| `--color-disabled-text` | `#4A5159` | Text on a disabled button | 5.6:1 |
| `--color-success` | `#1E6B37` | Success text and icon | 5.8:1 on success-bg |
| `--color-success-bg` | `#E6F4EA` | Success line background | |
| `--color-warning` | `#7A4F00` | Warning text and icon | 6.5:1 on warning-bg |
| `--color-warning-bg` | `#FFF4DB` | Warning line background | |
| `--color-danger` | `#A41F14` | Error text, invalid input border | 6.6:1 on danger-bg |
| `--color-danger-bg` | `#FDECEA` | Error message background | |
| `--color-emergency` | `#B42318` | Full-width 911 banner background | white text 6.6:1 |
| `--color-on-emergency` | `#FFFFFF` | Text on the 911 banner | |
| `--color-backdrop` | `rgba(27,31,35,.5)` | Dialog backdrop | |

**Priority colors** (dispatcher screens, Feature 4). Each is always paired with the number, the band word, and a pin shape per band (square for High, diamond for Medium, circle for Low, a white circle with a dotted `--border-thick` border for Not ranked), never used alone.

| Token | Value | Band | On surface |
|---|---|---|---|
| `--color-priority-high` | `#B42318` | ≥ 70 | 6.6:1 |
| `--color-priority-medium` | `#B25E09` | 40–69 | 4.7:1 |
| `--color-priority-low` | `#3E6E8E` | < 40 | 5.5:1 |
| `--color-unclassified` | `#6B7178` | No damage type | 4.9:1 |

**Priority badge tints and map (dispatcher screens).** Each band's text sits on its own tint; pins carry white numbers.

| Token | Value | Usage | Contrast checked |
|---|---|---|---|
| `--color-priority-high-bg` | `#FDECEA` | High badge background | `--color-danger` text 6.6:1 |
| `--color-priority-medium-bg` | `#FFF1E0` | Medium badge background | `--color-priority-medium-text` 6.2:1 |
| `--color-priority-medium-text` | `#8A4A07` | Medium badge text | |
| `--color-priority-low-bg` | `#E8F0F6` | Low badge background | `--color-priority-low-text` 6.8:1 |
| `--color-priority-low-text` | `#2F5670` | Low badge text | |
| `--color-on-priority` | `#FFFFFF` | Numbers on map pins | high 6.6, medium 4.7, low 5.5, unranked 4.9 :1 |
| `--color-selected-bg` | `#E6F2F1` | Selected list row | text 14.5:1, primary 5.3:1 |
| `--opacity-uncertainty` | 0.15 | Fill of uncertainty circles on the map | |

Pins against the light "positron" base map (about `#F2F2F2`): high 5.9, medium 4.2, low 4.9, unranked 4.4 :1, so all pass the 3:1 minimum for graphics.

## Typography

- **Font:** `--font-family: "Public Sans", system-ui, sans-serif` (the system fonts are only a fallback while Public Sans loads).
- **Line height:** body 1.5, headings 1.25, dense dispatcher list rows 1.25.
- **Font size minimum on inputs:** 16 px, so iOS doesn't zoom in on focus.

| Token | Size / weight | Usage |
|---|---|---|
| `--text-xs` | 12 px / 400 | Map attribution, legal fine print only |
| `--text-pin` | 12 px / 700 | The number inside a map pin (tabular numbers) |
| `--text-sm` | 14 px / 400 | Hints, metadata, status captions |
| `--text-base` | 16 px / 400 | Body, inputs, buttons (600) |
| `--text-lg` | 18 px / 600 | Section labels ("Photo", "Where is it?") |
| `--text-xl` | 22 px / 700 | Panel titles on dispatcher screens (queue panel, replay dialog) |
| `--text-2xl` | 28 px / 700 | Screen titles at every width, and the confirmation headline |

## Spacing (4 px base)

| `--space-1` | `--space-2` | `--space-3` | `--space-4` | `--space-6` | `--space-8` | `--space-12` |
|---|---|---|---|---|---|---|
| 4 px | 8 px | 12 px | 16 px | 24 px | 32 px | 48 px |

- Gaps between form sections: `--space-8`.
- Gap between a label and its control: `--space-2`.
- Page side padding: `--space-4` on mobile, `--space-6` from 768 px.

## Radius

| Token | Value | Usage |
|---|---|---|
| `--radius-sm` | 4 px | Inputs, badges, the notice box |
| `--radius-md` | 6 px | Buttons, cards, the photo preview |
| `--radius-lg` | 10 px | The map container, dialogs |

Small, square-ish corners keep it feeling civic rather than playful.

## Shadows

- `--shadow-sm: 0 1px 2px rgba(27,31,35,.08)` for cards on the dispatcher screens only.
- `--shadow-md: 0 4px 12px rgba(27,31,35,.12)` for map popovers and dialogs.
- The resident form uses borders, not shadows.

## Sizing, breakpoints and borders

| Token | Value | Usage |
|---|---|---|
| `--tap-min` | 44 px | Minimum height and width of any interactive element |
| `--control-lg` | 52 px | The main action button (Send report, Continue, Call 911) |
| `--icon-sm` / `--icon-md` / `--icon-lg` | 16 / 20 / 32 px | Inline status icons / button icons / the confirmation check |
| `--media-thumb` | 64 px | The photo thumbnail in the confirmation summary |
| `--media-preview` | 160 px | The photo picker and preview height |
| `--map-sm` / `--map-md` | 240 / 280 px | Pin map height below / from `--bp-tablet` |
| `--content-max` | 560 px | Resident form column from `--bp-tablet` |
| `--aside-width` | 280 px | The desktop "In this demo" aside |
| `--panel-width` | 420 px | Dispatcher left column (filters and list) from `--bp-wide` |
| `--card-width` | 360 px | Incident preview card floating over the map |
| `--pin-size` / `--pin-size-lg` | 28 / 36 px | Map pin / selected pin |
| `--header-height` | 56 px | Dispatcher header bar |
| `--row-height` | 76 px | Minimum height of a dispatcher list row (three lines at line height 1.25) |
| `--outline-selected` | 3 px | Outline of the selected map pin |
| `--pin-stroke` | 1 px | `--color-text` outer stroke on every pin, to separate it from the map and from other pins |
| `--map-h-mobile` / `--map-h-tablet` | 45vh / 55vh | Map height below `--bp-tablet` / up to `--bp-wide` |
| `--bp-card-float` | 1280 px | From here the preview card floats over the map; below it, it docks |
| `--bp-tablet` | 768 px | Tablet layout |
| `--bp-wide` | 1100 px | Wide layout (shows the aside) |
| `--border-thin` | 1 px | Card, input and map borders |
| `--border-thick` | 2 px | Invalid-input border |
| `--rule-notice` | 4 px | The left rule on the emergency notice |
| `--opacity-locked` | 0.6 | Form controls while sending; the stale list shown under an error |
| `--media-report` | 240 px | Report photo width on dispatcher pages from `--bp-tablet` (4:3) |
| `--dialog-max` | 520 px | Dialog maximum width; dialogs are full screen below `--bp-tablet` |
| `--page-max` | 1280 px | Maximum content width of the dispatcher detail pages (incident, work order), left-aligned |

The minimum supported width is 320 px. Layouts are checked at 320, 375, 768 and 1440 px.

## Icons

- **Lucide** (`lucide-react`, ISC licence): stroke 2, sized with `--icon-*` and coloured with tokens through `currentColor`.
- **One custom drawing:** the map pin SVG (`frontend/src/assets/pin.svg`), in `--color-text` with a white outline.
- No emoji in the UI. Decorative icons are `aria-hidden="true"`; any icon that carries meaning sits beside visible text.

## Motion

- `--duration-fast: 120ms` and `--duration-base: 200ms`, with `ease-out`.
- `--motion-slide: 8px` (toasts, banners, toolbars and list items slide in this far) and `--motion-scale-from: 0.98` (dialogs scale up from this).
- `--duration-pan: 300ms` (map pan to a selected incident), `--duration-highlight: 1s` (updated-row fade), `--duration-pulse: 1.5s` (skeleton loop).
- Everything becomes instant under `prefers-reduced-motion: reduce`.
