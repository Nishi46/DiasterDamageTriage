# Screen design: live-map

**Date**: 2026-12-22 (revision 2, after Design Gate round 1)
**Status**: approved
**Designer**: Claude (main agent)
**Critic**: design-critic agent
**Verdict**: PASSED (Design Gate round 2, AI Generic Score 7/10; follow-ups A–F folded in)
**AI Assets**: no (real UI, Lucide icons, pin images drawn in code)

**Spec:** `.planning/specs/live-map.md` (Feature 4) · **Tokens:** `.planning/design/system/tokens.md` · **Config:** `.planning/design-config.md` · **Contracts:** `.planning/specs/_shared-contracts.md` (R7 extraction paused, R10 design system, D1 Pleasanton, D5 replay button, D7 people in danger)

**The user:** the dispatcher, on a laptop (often 1366 × 768, about 650 px of usable height) for a whole shift, scanning dozens to hundreds of incidents after a storm. They need to answer three questions at a glance:
1. What should a crew go to first?
2. How sure are we of where each one is?
3. Is anything stuck or lost?

The screen is dense but calm. Status is always shown by a number, a word and a shape, never colour alone. It shares the resident form's visual language, laid out as a working tool.

**Rule for this screen:** the model extracts and rules rank. The screen shows the rule-based priority and **all** its reasons, which add up to the number. It never re-ranks, and `people_in_danger` is a flag, never an order change (D7).

---

## Screen inventory

| # | Screen / view | States | Priority |
|---|---|---|---|
| A | Login `/dispatch/login` | default, signing in, wrong password, rate limited, session expired, server waking | must-have |
| B | Dispatch `/dispatch`: layout and header | live, reconnecting, offline, extraction paused, replay running, user menu | must-have |
| C | Filters | collapsed (default), expanded, active count | must-have |
| D | Ranked list | first load, populated, held, empty (none), empty (filtered), unranked hidden, error, end | must-have |
| E | Incident row | high/medium/low, not ranked, capped, location unknown, may be an emergency, selected, updated | must-have |
| F | Map | loading, pins, clusters, zoomed with circles, selected, truncated, tiles unavailable | must-have |
| G | Preview card | default, capped, merged away, closed; floating, docked, bottom sheet | must-have |
| H | Queue panel | recent failures, none | nice-to-have |
| R | Replay storm (Feature 9 owns the logic; the slot is here) | confirm, running, finished, cancelled, failed | must-have slot |

---

## Shared elements

### Priority badge (`PriorityBadge`)

The band word and the number always appear together, as a filled tint chip:

```
┌────────┐  ┌────────┐  ┌────────┐  ┌────────┐
│   82   │  │   55   │  │   18   │  │   …    │   ← number, --text-lg 600
│  High  │  │ Medium │  │  Low   │  │Not rank│   ← word, --text-sm 600
└────────┘  └────────┘  └────────┘  └────────┘
```
The badge has a **fixed width** (number over word), so every row's text column lines up. In the list it reads "Not ranked" over two lines if needed.

| Band | Text on tint | Icon |
|---|---|---|
| High | `--color-danger` on `--color-priority-high-bg` | `[ChevronsUp]` |
| Medium | `--color-priority-medium-text` on `--color-priority-medium-bg` | `[ChevronUp]` |
| Low | `--color-priority-low-text` on `--color-priority-low-bg` | `[Minus]` |
| Not ranked | `--color-text-secondary` on `--color-surface-sunken` | — |

- The number is `--text-lg` 600 with tabular numbers; the word is `--text-sm` 600. `--radius-sm`.
- "Medium" is always written in full. "(capped)" never goes in the badge: it appears on the row's line 3 and in the card's total line.

### Damage type label

A Lucide icon plus a text label, in `--color-text`:
- `[TreeDeciduous]` Fallen tree
- `[Waves]` Flooding
- `[Construction]` Road damage
- `[Zap]` Downed line or pole
- `[CircleHelp]` Unclassified

### Emergency flag

A **different form from the priority badge**, so it never reads as a rank: an outlined chip with a transparent fill, a `--border-thin` `--color-danger` border and `--radius-sm`, holding `[Siren]` plus "May be an emergency" in `--color-danger`, `--text-sm` 400.
- It's lighter in weight than the badge: no tint and a regular weight.
- It always sits **after** the type label, never before the badge.

### Location source

Shown wherever the accuracy is, because the same ±35 m means different things:
- "±12 m · GPS"
- "±50 m · from photo"
- "±30 m · pin placed"
- "±120 m · landmark"
- "Location unknown"

### Demo footer

At the end of the list column and on the login screen, in `--text-sm` secondary: "Demo dispatcher screen · made-up reports · not operated by Pleasanton".

---

## Screen A: Login (`/dispatch/login`)

```
┌───────────────────────────────────────────┐
│ Damage Triage · Pleasanton                 │  ← --text-sm 600 secondary
│                                           │
│ Dispatcher sign-in                        │  ← --text-2xl 700
│ For the demo dispatcher screen. All        │
│ reports here are made up.                 │
│                                           │
│ Your name                                 │  ← --text-lg 600
│ ┌───────────────────────────────────────┐ │
│ │ Sam                                   │ │  ← autocomplete="name", 1–40 chars
│ └───────────────────────────────────────┘ │
│ Shown on work orders you approve.         │
│                                           │
│ Password                                  │
│ ┌───────────────────────────────────────┐ │
│ │ ••••••••                    [Eye] Show│ │  ← Show/Hide text button
│ └───────────────────────────────────────┘ │
│ [              Sign in               ]    │  ← primary, --control-lg
│ ───────────────────────────────────────── │
│ Demo dispatcher screen · made-up reports… │
└───────────────────────────────────────────┘
```

Layout: a `--content-max` column, left-aligned at a `--space-6` gutter from `--bp-tablet`.

| State | UI |
|---|---|
| Signing in | The button reads "Signing in…" with `aria-busy`. |
| Wrong password (401) | `[CircleAlert]` "That password isn't right." under the password, with `aria-invalid`, a `--border-thick` danger border and `aria-describedby`. The name stays filled in, the password is cleared, and focus returns to it. |
| Rate limited (429) | "Too many attempts. Try again in 1 minute." The button is `aria-disabled` with an on-screen countdown; screen readers hear only the start and "You can try again now". |
| Session expired | A neutral line: "Your session ended. Sign in again to go back to the map." You return to `/dispatch` with the same filters (they're kept in the URL). |
| Server waking (> 5 s) | "The demo server is waking up. This can take up to a minute." |

---

## Screen B: Dispatch (`/dispatch`)

### Wireframe at 1440 px

```
┌──────────────────────────────────────────────────────────────────────────────────────────────┐
│ Damage Triage · Pleasanton   [Radio] Live   [Inbox] 3 waiting · [CircleAlert] 2 failed  Sam ▾ │ ← --header-height
├──────────────────────────────────────────────────────────────────────────────────────────────┤
│ [PauseCircle] Extraction is paused: daily model limit reached. Reports are saved and will    │ ← only when paused
│ be processed when it resumes (about 17:00).                                                  │
├─────────────────────────────────┬────────────────────────────────────────────────────────────┤
│ Filters: All types · Open ·  [SlidersHorizontal] Edit │                          [Plus]       │
│ All priorities                  │                                               [Minus]      │
│ 37 matching · 5 high ·          │       ╔══╗                                                 │
│ 3 not ranked · 1 may be an      │       ║82║        ◆55◆                                       │
│ emergency                       │       ╚══╝                   (12) High                     │
│ ┌─[ArrowUp] 4 updates · 1 new   │                ( 18 )                                      │
│ │  High — show ───────────────┐ │                                                            │
│ ▌┌──────┐ [Tree] Fallen tree [Siren] May be an emergency                                     │
│ ▌│82 Hi │ Large oak across both lanes of Main…   ┌──────────────────────────┐                │
│ ▌└──────┘ Road is blocked · +2 · ±35 m · GPS · 4m│ preview card             │  ┌──────────┐  │
│ ─────────────────────────────── │                │ (floating, ≥ 1280 px)    │  │ legend   │  │
│  ┌──────┐ [Waves] Flooding       │                └──────────────────────────┘  └──────────┘  │
│  │55 Med│ Water over the road at Hopyard and…   │                        © OpenFreeMap © OSM  │
│  └──────┘ Road flooded · ±50 m · from photo · 9m │                                            │
│ ...  (about 7 rows at 1366 × 768)              │                                            │
│ Demo dispatcher screen · made-…                 │                                            │
└─────────────────────────────────┴────────────────────────────────────────────────────────────┘
   --panel-width (420 px)                       the map fills the rest
```

- **Left column** (`--panel-width`, `--color-surface`, `--border-thin` right border): the collapsed filters line, the summary line and the held-updates pill (sticky), then the list scrolls.
- **Map:**
  - zoom buttons at the top right;
  - legend at the bottom right, above the attribution;
  - preview card at the bottom left;
  - map notices stacked at the top centre: "truncated" first, then "tiles unavailable".
- **One primary:** the default view has no primary button. **Open incident** in the preview card is the only primary, and only while a card is open.

### Header

| Element | UI |
|---|---|
| Title | "Damage Triage · Pleasanton" in `--text-base` 700. |
| Connection | **Live:** `[Radio]` "Live" in `--color-success`. **Reconnecting:** `[RefreshCw]` "Reconnecting…" in `--color-warning`. **Offline** after 3 failed tries: `[CloudOff]` "Offline · data from 14:32" in `--color-danger`, plus a **Reconnect** secondary button. Changes are announced politely (not the first "Live"). |
| Queue badge | A text button. "3 waiting · `[CircleAlert]` 2 failed"; "Nothing waiting · 2 failed"; "3 waiting"; "All reports processed". "N failed" is in `--color-danger` and appears only when failed > 0. It opens H. |
| Replay chip (only while a replay runs) | `[Play]` "Demo replay 120 / 500" with a **Cancel** text button. See R. |
| User | "Sam" `[ChevronDown]`. The menu holds **Demo: replay storm…** and **Sign out**. |

### Extraction-paused banner (R7)

- A warning line (`--color-warning-bg`, `[PauseCircle]`) under the header, shown while `queue.stats.extraction_paused` is true.
- It shows the server's `reason`. "Resumes about 17:00" is added only when `resumes_at` is provided (contracts R7 update); otherwise there's no time.
- It can't be dismissed.

---

## Screen C: Filters

**Collapsed (default, at every width):** one line, "Filters: All types · Open · All priorities", with an **Edit** text button (`[SlidersHorizontal]`). When a filter isn't at its default, it reads "Filters (2): Downed line · Open · High only", with **Edit** and **Clear**.

**Expanded:**
- On desktop it expands in place above the list, and collapses again when Done is pressed or focus leaves it.
- On tablet it's a popover anchored to Edit.
- On mobile it's a full-height drawer.

| Control | Design |
|---|---|
| Damage type | Five checkboxes with icons and labels: Fallen tree, Flooding, Road damage, Downed line or pole, **Unclassified**. All are checked by default. |
| Status | A `<select>`: "Open" (default), "Closed", "Open and closed". Merged incidents are never listed. |
| Priority | A three-option segmented control (a radio group): **All** · **Medium and up** (≥ 40) · **High only** (≥ 70). |
| Done | A secondary button that collapses the panel. |

- **Summary line** (always visible, under the filters line, `--text-sm`): "37 matching · 5 high · 3 not ranked · 1 may be an emergency". It uses the `counts` object from `/list` for the current filter, and it keeps updating even while the list order is held.
- Filters are saved in the URL query string.

---

## Screen D: Ranked list

### Row (`IncidentRow`, `--row-height`, three lines)

```
┌──────────────────────────────────────────────────┐
│▌┌──────┐ [TreeDeciduous] Fallen tree              │  ← line 1: type (--text-base 600)
│▌│  82  │ Large oak across both lanes of Main St…  │  ← line 2: summary, one line, ellipsis
│▌│ High │ [Siren] May be an emergency · Road is…   │  ← line 3: flag (if any), first reason,
│▌└──────┘                                         │    +N more, ±35 m · GPS, age
└──────────────────────────────────────────────────┘
```

- The badge spans all three lines. Rows use a **dense line height of 1.25** (lines 1–2 at 16 px, line 3 at 14 px), `--space-2` vertical and `--space-4` horizontal padding, and a `--border-thin` divider: about `--row-height` (76 px). The row grows if text wraps at large font sizes; it's a minimum, not a fixed height.
- **Line 3 order:** the emergency flag first (when present), then the first reason, "+N more", the location with its source, "(capped)" when capped, and the age. It truncates with an ellipsis; the full text is in the accessible name and the card. Putting the flag here keeps line 1 short enough for "Downed line or pole" at the 420 px panel.
- Line 3 is `--text-sm` secondary with tabular numbers. The full summary is in the row's accessible name and in the preview card.
- **Selected:** `--color-selected-bg`, a `--rule-notice` `--color-primary` left rule, and `aria-selected="true"`.
- **Not ranked:** the "… Not ranked" badge, and line 3 starts "Not ranked yet". These rows sort after ranked rows.
- **Location unknown:** line 3 shows `[MapPinOff]` "Location unknown". The incident has no pin.
- **Updated:** a "Updated" tag followed by the change in words, for example "Updated: now 82 High (was 55 Medium)" or "Updated: new". The background fades over `--duration-highlight` (instant under reduced motion). It shows for 5 s and only for meaningful changes (see *Live updates*). **On a frozen (held) row, the tag stays until the updates are applied,** so a stale badge is never left unflagged.

### List behaviour

| State | UI |
|---|---|
| First load | Eight skeleton rows with `aria-busy`. After 5 s: "The demo server is waking up. This can take up to a minute." |
| Populated | 50 rows, then **Show 50 more (87 left)**, a secondary button. |
| End | "That's all 137 incidents." |
| Held (see below) | The sticky pill. |
| Empty, none open | `[CircleCheck]` "No open incidents. New reports will appear here automatically." and the link "Open the resident form". |
| Empty, filtered out | "No incidents match these filters." with a **Clear filters** button. |
| Unranked hidden by the priority filter | A line above the rows: "3 not ranked are hidden by this filter. Show them", with a text button that sets `include_unranked`. These rows show at the end with the "Not ranked" badge. |
| Error | `[CircleAlert]` the API's `error.message` with **Retry**. The last rows stay visible at `--opacity-locked`, with "Showing data from 14:32". |

**Structure:** the pill, the unranked line, **Show more** and "That's all" sit **outside** the `role="listbox"` element, which contains only rows.

### Held updates (so rows don't jump under the dispatcher)

- **When it holds:** keyboard focus is inside the list; the pointer has moved over the list in the last 10 s (`LIST_HOLD_IDLE_MS = 10000`), so a pointer parked there all shift doesn't hold; or on touch, for 10 s after a scroll or tap in the list. Scroll position alone never holds.
- **While held, the whole row is frozen,** including its badge, so the visible list is always correctly sorted by the numbers it shows. Changes wait:
  - changed rows get the "Updated" tag with the new value in words ("Updated: now 82 High"), without changing their badge or position;
  - new incidents aren't inserted.
- **The pill** is sticky at the top of the list's scroll area: `[ArrowUp]` "4 updates · 1 new High — show". It names new High incidents. It's announced politely once when it first appears, then again only when a new High arrives.
  - Selecting it applies everything and keeps the selected row selected.
  - When the hold ends (focus leaves, or 10 s pass without the pointer moving), the updates apply automatically.
  - **Anchored apply:** whenever held updates are applied (by the pill or automatically), the selected row, or else the row under the pointer, keeps its position in the viewport: the list adjusts `scrollTop` so that row doesn't move on screen (FLIP-style, instant under reduced motion). The rows around it change; the one being read doesn't jump.
- **Never held:** the map, the summary line, the header counts and the paused banner. A new High incident always appears as a pin straight away.

**Keyboard:**
- ↑/↓ or `j`/`k` move. `Space` selects, highlighting the pin and panning to it if it's out of view. `Enter` opens the incident.
- `/` focuses the filters' Edit button, but only while focus is in the list or the map region (WCAG 2.1.4).
- Each option's accessible name reads, for example: "High priority 82, Fallen tree, may be an emergency, Large oak across both lanes of Main St, road is blocked and 2 more reasons, plus or minus 35 metres from GPS".

---

## Screen F: Map

### Pins (drawn as images with `map.addImage`)

Each band has its own **silhouette**, so High and Medium differ even in greyscale. Every pin has a `--pin-stroke` `--color-text` outer stroke, which separates it from the light map and from neighbouring pins.

```
   High           Medium          Low            Not ranked
  ┌──────┐          ◆            ╭──────╮        ╭┄┄┄┄┄┄╮
  │  82  │        ◆ 55 ◆         │  18  │        ┆  …   ┆
  └──────┘          ◆            ╰──────╯        ╰┄┄┄┄┄┄╯   (dotted border: --border-thick)
  square         diamond         circle         circle, white fill,
  --color-       (number         --color-       dotted --color-unclassified
  priority-high   upright)       priority-low   border, grey "…"
                 --color-priority-medium
```

- `--pin-size`. High stays a square because it's the only band that can reach 100 (three digits); Medium (40–69) always fits two digits in the diamond. The number is `--text-pin` in `--color-on-priority` (the "…" for not ranked is in `--color-unclassified`).
- **Selected:** `--pin-size-lg` with an `--outline-selected` `--color-text` outline, drawn on top.
- **Tap target:** clicks and taps query rendered features in a 44 × 44 px box (`--tap-min`) around the point, so a 28 px pin is easy to hit. The nearest pin wins.
- **Legend** (bottom right, above the attribution, a collapsible `--text-sm` card): the four silhouettes with their words, plus "Shaded circle: how far off the location may be". It starts open once per browser, then remembers.

### Clusters (below zoom 14)

- A neutral circle (`--color-surface`, `--border-thick` `--color-text`) with the count in `--text-sm` 700, plus a beside badge in the highest band's tint with its word: `(12) High`.
- The circle is `--pin-size` below 10 incidents and `--pin-size-lg` from 10.
- Clicking zooms in to the cluster.

### Uncertainty circles (zoom 14 and above)

- A band-coloured fill at `--opacity-uncertainty` with a `--border-thin` band-coloured outline, drawn under the pins.
- **What they're for:** they answer "how sure are we?" only for **rough** locations. At zoom 14 a pin covers roughly 100 m of radius, so precise locations are hidden under their own pin, which is correct: a hidden circle means "precise".
- The exact answer is always the text: "±35 m · GPS" in the row and the card.
- No minimum radius is drawn.

### States

| State | UI |
|---|---|
| Loading | An overlay card in the centre: `[LoaderCircle]` "Loading incidents…". |
| Truncated | Top centre, first: "Showing the top 2,000 incidents by priority. The list has all 2,314." |
| Tiles unavailable | Top centre, below any truncated notice: `[MapPinOff]` "Map tiles unavailable. Locations are still shown." The pins draw on `--color-surface-sunken`. |

**Accessibility:**
- The map container has the label "Incident map" and is focusable as a region. Every pin is reachable from the list.
- Clicking a pin selects its row and scrolls it into view without moving focus.
- Reduced motion uses `jumpTo` instead of `easeTo`.

---

## Screen G: Preview card

```
┌────────────────────────────────────┐
│ ┌────────┐ [Tree] Fallen tree  [X] │  ← [X] aria-label "Close preview"
│ │82 High │ [Siren] May be an       │
│ └────────┘ emergency               │
│ A report mentions people at risk.  │  ← --text-sm secondary, only when flagged
│ A model read this from the report  │
│ text; it doesn't change the rank.  │
│                                    │
│ Large oak across both lanes of     │
│ Main St near the school.           │
│                                    │
│ Why it ranks here                  │  ← --text-sm 600
│ Road is blocked            +30     │  ← ALL priority_reasons, tabular,
│ Fallen tree                +25     │    right-aligned points
│ 3 reports                  +15     │
│ School nearby              +12     │
│ ─────────────────────────────────  │
│ Priority                    82     │  ← total; "100 (capped from 112)" when capped
│                                    │
│ ±35 m · GPS · 3 reports · updated  │
│ 14:09                              │
│ [        Open incident         ]   │  ← primary
└────────────────────────────────────┘
```

**Placement:**

| Viewport | Card |
|---|---|
| ≥ `--bp-card-float` (1280 px) | Floats at the bottom left of the map, `--card-width`, `--radius-lg`, `--shadow-md`. |
| `--bp-wide` to 1279 px | Docked as a strip across the bottom of the map: the full map width, two columns (left: badge, type, flag and summary; right: reasons and **Open incident**), with a maximum height of 40% of the map. The reasons column scrolls inside the strip, and **Open incident** stays pinned at its bottom. |
| Below `--bp-wide` | A bottom sheet. |

**Map attribution stays visible:** whenever the card is docked or a bottom sheet is open, the map gets matching bottom `padding` (MapLibre `setPadding`), and the attribution and legend are lifted above the strip or sheet.

| State | UI |
|---|---|
| Default | As shown. Esc closes it. Focus returns to the list row, or to the map container when the card was opened from a pin. |
| Capped | The total line reads "Priority 100 (capped from 112)". |
| Merged away | "This incident was merged into another one." with a **View the merged incident** link. It uses `GET /api/v1/incident?id=` (Feature 7), which follows `merged_into_id`. The selection clears on the next refresh. |
| Closed | "Closed" appears after the badge. **Open incident** stays. |

---

## Screen H: Queue panel (nice-to-have)

A popover under the queue badge (`--card-width`, `--shadow-md`):
- The title "Report processing" (`--text-xl`).
- The counts: "3 waiting · 1 processing · 120 done · 2 failed".
- "Recent failures": up to 20, from `POST /api/v1/queue/failed/list`, each with a short report ID, the time, and `last_error` in plain words.
- With none: "No failed reports."

Esc closes it, and focus returns to the badge.

---

## Screen R: Replay storm (the slot; Feature 9 owns the logic)

1. **User menu → Demo: replay storm…** opens a dialog (`--color-surface`, `--radius-lg`, `--shadow-md`, over `--color-backdrop`).
   - Title: "Replay a storm (demo)" (`--text-xl`).
   - Body: "Adds 500 made-up reports from saved model results over about a minute. It doesn't call the model, and no real reports are affected."
   - **[Start replay]** (primary) and **[Cancel]** (secondary). Focus is trapped, and Esc cancels.
2. **Running:** the header chip reads `[Play]` "Demo replay 120 / 500" with a **Cancel** text button. The map and list update live, as described below.
3. **Finished:** for 10 s, the chip shows **measured** counts from the server, never a fixed claim: `[CircleCheck]` "Replay done: 500 sent, 498 processed, 2 failed" (or "…, 500 processed, 0 failed"). Announced politely.
4. **Cancelled:** "Replay cancelled at 212 / 500." **Failed:** `[CircleAlert]` "Replay stopped: {error.message}" in `--color-danger`.

---

## Responsive

| Width | Layout |
|---|---|
| 320–767 px | The header holds the title, the connection icon and word, and a `[Menu]` button. The queue, replay and sign-out are in the menu, and the menu button shows the failed count. A sticky bar holds **Filters (2)** on the first line and the summary line on a second line (it wraps; it's never truncated). The map is `--map-h-mobile`, with the list below it in the page scroll. The preview card is a bottom sheet. |
| 768–1099 px | The full header. The collapsed filters line, with a popover for Edit. The map is `--map-h-tablet` with the list below it, full width. The card is a bottom sheet. |
| 1100–1279 px | Two columns. The card docks across the bottom of the map. |
| ≥ 1280 px | Two columns. The card floats. 1440 px is the main target. |

There's no horizontal scrolling, and every tap target is at least `--tap-min`. At 1366 × 768 (about 650 px usable), with the filters collapsed, about 7 rows are visible.

---

## Live updates: what the dispatcher sees

1. The stream reports changed IDs, and the client refreshes **at most once a second**. The map uses `setData`.
2. **Map:** pins appear, change and disappear without animation. The selection is kept while the incident exists.
3. **List:** with no hold, the new order applies. While held, see *Held updates*.
4. **"Updated" tags appear only for meaningful changes:** a new incident, a change of band, or a move of 3 or more places. If more than 5 rows change in one refresh, no row tags or highlights are shown; the pill instead says "23 incidents updated — show", or for an unheld list a quiet line at the top for 5 s.
5. **New incidents are announced politely,** grouped, at most once every 5 s. A new High is always included in the announcement.
6. **After a reconnect,** both queries are refetched, and "Live" returns once the refetch finishes.

During a 500-report replay: about 60 refreshes a minute, no flashing wall of rows, at most one announcement every 5 s, and no jumping while the dispatcher reads.

---

## Motion plan

| Element | Animation | Trigger | Duration | Easing |
|---|---|---|---|---|
| Updated row | Background fade | A meaningful change | `--duration-highlight` | ease-out |
| Held-updates pill | Fade in | Hold with changes | `--duration-fast` | ease-out |
| Card (float, dock) / bottom sheet | Fade / slide up | Select | `--duration-base` | ease-out |
| Filters drawer / popover | Slide / fade | Edit | `--duration-base` | ease-out |
| Map pan to a selection | `easeTo` | `Space`, or a pin click | `--duration-pan` | MapLibre default |
| Pins, clusters, circles | **None** | Data change | 0 | — |
| Skeleton rows | Pulse | Loading | `--duration-pulse` | ease-in-out |

**Reduced motion:** everything is instant, the map uses `jumpTo`, and skeletons are static.

---

## Accessibility checklist

- [x] **Contrast:** checked in the tokens. Badge text is at least 6.2:1, pin numbers at least 4.7:1, and pins against the map at least 4.2:1. The outer stroke adds separation.
- [x] **Never colour alone:** band word, number and silhouette (square, diamond, circle, dotted circle), distinguishable in greyscale; icon plus word for connection, queue, type, emergency and location source; "Updated" tags with the change in words.
- [x] **The listbox contains only options.** The pill, the unranked line and Show more sit outside it. Names are descriptive.
- [x] **Keyboard:** tab order header → banner → filters → summary/pill → list → map → card. `/` is scoped to the list and map regions. Esc closes cards, popovers and dialogs, and focus returns to a defined place.
- [x] **Live regions:** polite and grouped, with no assertive announcements.
- [x] **Content doesn't move under focus or recent pointer movement** (held updates, with a 10 s idle release and anchored apply).
- [x] **Tap targets:** controls are at least `--tap-min`, and pins have a 44 px hit box.
- [x] **Login:** labels, `aria-invalid`, `aria-describedby`, Show/Hide.
- [x] **Reduced motion,** including map pans.

---

## Self-check

1. **Real tool or AI template?** A real tool: a ranked list beside a map, a one-line summary instead of KPI tiles, and every rule reason shown with its points.
2. **Hierarchy:** the badge, then the type, then the summary, then line 3. The emergency flag is deliberately lighter than the badge.
3. **Accent:** teal only on selection, links and **Open incident** / **Start replay**.
4. **Density:** dense three-line rows and collapsed filters give about 7 rows in a 1366 × 768 laptop's usable height.
5. **Honest copy:** the reasons add up to the priority (with "capped" shown), the flag has a provenance line, and the replay dialog says it uses saved results and made-up reports.
6. **Personality:** civic utility.
7. **All states:** see the inventory, including held, unranked-hidden, docked card and replay.

---

## Spec and contract changes this design needs

**In `specs/live-map.md`:**
- **Pins:** image pins with a silhouette per band (square, diamond, circle, dotted circle) plus a `--pin-stroke`, replacing the solid/dashed/none outlines.
- **Priority filter:** a three-option segment replaces the slider.
- **Unclassified:** `filter.damage_types` accepts `"unclassified"`, meaning `damage_type IS NULL`. The UI checkbox is on by default.
- **Unranked:** `filter.include_unranked` (bool). When `min_priority` is set and `include_unranked` is false, null-priority incidents are excluded, and `counts.not_ranked_hidden` reports how many.
- **`/list` response:** each item returns the full `priority_reasons` and `priority_capped`, plus a `location_source`. `top_reasons` is dropped, since the client shows the first. A `counts` object holds `total`, `high`, `medium`, `low`, `not_ranked`, `not_ranked_hidden` and `may_be_emergency`, for the current filter.
- **New `POST /api/v1/queue/failed/list`** (offset/limit, dispatcher only) for the queue panel.
- **The merged-away card** uses Feature 7's `GET /api/v1/incident?id=`.
- **Held updates** and the meaningful-change rule for tags.
- **Validation errors** are `422 VALIDATION_ERROR`.
- **The example coordinates** become Pleasanton's, and the stale "Which town?" question is removed.

**In `_shared-contracts.md` R7:** `queue.stats` can include `resumes_at` (ISO time, optional) alongside `extraction_paused` and `reason`.

---

## Follow-ups folded in after acceptance (round 2)

- **A:** the hold idle time is now 10 s; applying held updates anchors the selected (or hovered) row in the viewport; tags on frozen rows stay until applied.
- **B:** replay results show measured counts. A "Reset demo data" action (with a confirm, in the same menu) is a Feature 9 follow-up, because the replay adds reports to a shared hosted database.
- **C:** the emergency flag moves to line 3; dense 1.25 line height and a 76 px minimum row; the badge has a fixed width; "(capped)" lives on line 3 and in the card; the density claim is corrected to about 7 rows.
- **D:** the attribution stays visible above the docked card and bottom sheet; the docked card scrolls inside, with a pinned **Open incident**.
- **E:** the spec's stale lines are fixed, with tests added for the hold logic, `counts`, `include_unranked` and `unclassified`. Feature 6 provides `max_score` (`priority = min(max_score, sum(points))`).
- **F:** tokens list the dotted circle, and the dotted border uses `--border-thick`.

## Changes from revision 1 (Design Gate round 1)

- **HIGH 1:** pins now have a distinct silhouette per band (diamond for Medium) and a dark outer stroke. They're checked in greyscale.
- **HIGH 2:** held rows freeze entirely, and changes are named in words. The pill is sticky and names new High incidents. The hold depends on focus, recent pointer movement (5 s) or recent touch, never on scroll position. The map, summary and counts are never held.
- **HIGH 3:** the card shows all reasons, which add up to the priority (or show "capped"). A `counts` object is added to `/list` for the summary line.
- **MEDIUM:**
  - the emergency flag is an outlined chip, lighter than the badge, with a provenance line;
  - three-line rows and collapsed filters (8+ rows at 768 px tall);
  - the legend moves to the bottom right, the card docks below 1280 px, and the notice order is defined;
  - tablet filters use a popover;
  - an Unclassified checkbox, with null handling;
  - circles are explained, and the location source shows in the text;
  - a replay storm slot (screen R);
  - tags only for meaningful changes, collapsing above 5;
  - unranked incidents hidden by the filter are shown as a line.
- **LOW:**
  - new tokens: `--text-pin`, `--outline-selected`, `--pin-stroke`, `--row-height`, map heights, `--bp-card-float`, motion durations; the badge number now uses `--text-lg` 600;
  - a 44 px pin hit box;
  - the `/` shortcut scoped to the list and map;
  - only rows inside the listbox;
  - focus returns to a defined place;
  - Offline shows "data from 14:32"; queue badge wording; the paused-banner time only with `resumes_at`;
  - the mobile summary wraps;
  - the wireframe is redrawn;
  - the merged and failed-jobs APIs are named;
  - the spec's town is fixed.
