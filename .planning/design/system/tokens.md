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

**Priority colors** (dispatcher screens, Feature 4). Each is always paired with the number and an outline style, never used alone.

| Token | Value | Band | On surface |
|---|---|---|---|
| `--color-priority-high` | `#B42318` | ≥ 70 | 6.6:1 |
| `--color-priority-medium` | `#B25E09` | 40–69 | 4.7:1 |
| `--color-priority-low` | `#3E6E8E` | < 40 | 5.5:1 |
| `--color-unclassified` | `#6B7178` | No damage type | 4.9:1 |

## Typography

- **Font:** `--font-family: "Public Sans", system-ui, sans-serif` (the system fonts are only a fallback while Public Sans loads).
- **Line height:** body 1.5, headings 1.25.
- **Font size minimum on inputs:** 16 px, so iOS doesn't zoom in on focus.

| Token | Size / weight | Usage |
|---|---|---|
| `--text-xs` | 12 px / 400 | Map attribution, legal fine print only |
| `--text-sm` | 14 px / 400 | Hints, metadata, status captions |
| `--text-base` | 16 px / 400 | Body, inputs, buttons (600) |
| `--text-lg` | 18 px / 600 | Section labels ("Photo", "Where is it?") |
| `--text-xl` | 22 px / 700 | Card and panel titles (dispatcher screens) |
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
| `--bp-tablet` | 768 px | Tablet layout |
| `--bp-wide` | 1100 px | Wide layout (shows the aside) |
| `--border-thin` | 1 px | Card, input and map borders |
| `--border-thick` | 2 px | Invalid-input border |
| `--rule-notice` | 4 px | The left rule on the emergency notice |
| `--opacity-locked` | 0.6 | Form controls while sending |

The minimum supported width is 320 px. Layouts are checked at 320, 375, 768 and 1440 px.

## Icons

- **Lucide** (`lucide-react`, ISC licence): stroke 2, sized with `--icon-*` and coloured with tokens through `currentColor`.
- **One custom drawing:** the map pin SVG (`frontend/src/assets/pin.svg`), in `--color-text` with a white outline.
- No emoji in the UI. Decorative icons are `aria-hidden="true"`; any icon that carries meaning sits beside visible text.

## Motion

- `--duration-fast: 120ms` and `--duration-base: 200ms`, with `ease-out`.
- Everything becomes instant under `prefers-reduced-motion: reduce`.
