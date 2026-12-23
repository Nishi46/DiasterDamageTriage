# Screen design: report-intake

**Date**: 2026-12-22 (revision 3, after Design Gate round 2)
**Status**: approved
**Designer**: Claude (main agent)
**Critic**: design-critic agent
**Verdict**: PASSED (Design Gate round 3, AI Generic Score 7/10)
**AI Assets**: no (not configured; the screens use real UI and Lucide icons)

**Spec:** `.planning/specs/report-intake.md` (Feature 2) · **Tokens:** `.planning/design/system/tokens.md` · **Config:** `.planning/design-config.md` · **Contracts:** `.planning/specs/_shared-contracts.md` (D5 passcode; R11 the passcode API)

**The user:** a resident standing near storm damage, one hand on a phone, possibly in rain, with weak signal and about 30 seconds of patience. Everything is designed for 375 px first, checked down to 320 px, in one column. The thumb reaches the bottom of the screen most easily, so the one primary action sits there.

**Honesty rule:** this is a portfolio prototype with made-up reports, possibly using a real town's name. Nothing may suggest that the town runs it or that anyone is watching. Every resident view carries the prototype footer (see *Shared elements*).

**Icons:** Lucide icons are named in `[brackets]` in the wireframes, for example `[TriangleAlert]`. The map pin is the custom `pin.svg`. No emoji appear anywhere in the UI.

---

## Screen inventory

| # | Screen / view | States | Priority |
|---|---|---|---|
| L | Start-up (loading settings) | loading, slow (server waking), failed + retry | must-have |
| 0 | Passcode gate (hosted only) | default, checking, wrong code, no code | must-have (hosted) |
| 1 | Report form `/report` | empty (default), photo preparing / ready / will process / rejected, text, ready to send, offline | must-have |
| 1a | Location section | 8 states, below | must-have |
| 2 | Sending | uploading with progress, retrying (n of 3), waiting after a rate limit | must-have |
| 3 | Send failed | saved on phone / can't save, try again, passcode expired | must-have |
| 3r | Unsent-report resume | offer, discard confirm | nice-to-have (matches the spec) |
| 4 | Field-level errors | outside area, photo type/size, rate limited, other | must-have |
| 5 | Confirmation | received, checking, logged as {type}, logged for review, check ended, **possible emergency** | must-have |

There's no list or history for residents, so the empty state is the fresh form. It's designed to look ready, not blank.

---

## Shared elements

**Header:** "Storm Damage Reports · {TOWN_NAME}" in `--text-sm`, weight 600, `--color-text-secondary`. There's no navigation.

**Prototype footer.** On every resident view (L, 0, 1, 3, 5), at the end of the page, not sticky:
> Portfolio prototype · not operated by {TOWN_NAME} · reports are not monitored

It uses `--text-sm` in `--color-text-secondary`, with a 1 px `--color-border` top rule.

**Emergency notice** (`EmergencyNotice`, static). It's the same component and the **same full text** on the form and the confirmation:

```
┌─────────────────────────────────────┐
│▌[Phone] If anyone is hurt, or a     │  ← --rule-notice left rule (--color-text),
│▌power line is down on a person, car │    --color-surface-sunken, --text-base,
│▌or building, call 911 now.          │    --radius-sm, padding --space-4
│▌This form is not watched as an      │
│▌emergency line.                     │
│▌[ Call 911 ]                        │  ← text button, --color-primary, underlined,
└─────────────────────────────────────┘    tel:911, hit area --tap-min
```

It's calm on purpose, never red, so people don't learn to ignore it. Red is kept for a real flag (screen 5). The notice is hidden while the emergency banner shows, so the message isn't duplicated.

---

## Screen L: Start-up (`GET /api/v1/config`)

The settings decide whether the passcode gate or the form shows, and they supply the town name, boundary and centre. Neither the form nor the gate renders until they arrive.

| State | Trigger | UI |
|---|---|---|
| Loading | Page opens | The header shows "Storm Damage Reports" with no town yet. The body shows `[LoaderCircle]` and "Getting things ready…" (`--text-base`), in an `aria-live="polite"` region. |
| Slow | Still loading after 8 s | Adds: "This is taking longer than usual. The demo server is waking up, which can take up to a minute." |
| Failed | Error, or no answer after 60 s | `[CloudOff]` "Couldn't reach the report service." plus a **[ Try again ]** primary button. If an unsent report is saved on the phone, it adds "Your saved report is safe on this phone." |

---

## Screen 0: Passcode gate (hosted demo only)

Shown when the settings return `passcode_required: true`. The code is checked with `GET /api/v1/intake/check` (header `X-Intake-Passcode`), which returns 204 or `401 PASSCODE_INVALID` (contracts R11). An accepted code is kept in `sessionStorage` and sent with every report.

```
┌─────────────────────────────────────┐
│ Storm Damage Reports · Pleasanton     │
│                                     │
│ Demo access                         │  ← --text-2xl 700
│ This is a portfolio prototype with  │
│ made-up reports. Enter the demo     │
│ code you were given.                │
│                                     │
│ Demo code                           │  ← label --text-lg 600
│ ┌─────────────────────────────────┐ │
│ │                                 │ │  ← input, autocomplete="off"
│ └─────────────────────────────────┘ │
│ [            Continue           ]   │  ← primary, --control-lg
│                                     │
│ No code? Ask the person who shared  │  ← --text-sm secondary
│ this demo with you, or watch the    │
│ demo video linked in the README.    │
│ ─────────────────────────────────── │
│ Portfolio prototype · not operated… │
└─────────────────────────────────────┘
```

| State | UI |
|---|---|
| Checking | The button reads "Checking…" and gets `aria-busy`. |
| Wrong code | The input gets a `--border-thick` `--color-danger` border and `aria-invalid`. The message "That code didn't work. Check it and try again." is linked with `aria-describedby`, and focus returns to the input. |

---

## Screen 1: Report form (`/report`)

**Layout:** one column with `--space-4` side padding. From `--bp-tablet`, it's a `--content-max` column, left-aligned at a `--space-6` gutter, so it reads like a form, not a landing page.

### Wireframe at 375 px (default, empty)

```
┌─────────────────────────────────────┐
│ Storm Damage Reports · Pleasanton     │
│                                     │
│ Report storm damage                 │  ← --text-2xl 700 (28px at every width)
│ Fallen trees, flooding, road damage │  ← --text-base secondary
│ or downed lines. Takes a minute.    │
│                                     │
│ [EmergencyNotice — full text]       │
│                                     │
│ Photo  (optional)                   │  ← --text-lg 600
│ ┌─────────────────────────────────┐ │  ← one <label> wrapping the file input;
│ │      [Camera] Add a photo       │ │    solid --border-thin --color-border-strong,
│ │                                 │ │    --color-surface, height --media-preview,
│ └─────────────────────────────────┘ │    the whole box is the control
│ If your photo has a location saved  │  ← --text-sm secondary
│ in it, we may use it.               │
│                                     │
│ What's damaged?  (optional)         │
│ ┌─────────────────────────────────┐ │
│ │ e.g. Big tree down across Maple │ │  ← example placeholder; the label is real
│ │ St near the school              │ │
│ └─────────────────────────────────┘ │
│                                     │
│ Where is it?                        │
│ ┌─────────────────────────────────┐ │
│ │ [LocateFixed] Use my location   │ │  ← secondary button, full width, --tap-min
│ └─────────────────────────────────┘ │
│ We only use it for this report.     │
│                                     │
│ ─────────────────────────────────── │
│ Portfolio prototype · not operated… │
│                                     │
│▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔│  ← sticky send bar (mobile)
│ Add a photo or a description to     │  ← one hint line, aria-describedby
│ send.                               │
│ [          Send report          ]   │  ← primary, --control-lg
└─────────────────────────────────────┘
```

### Sticky send bar (below `--bp-tablet`)

- It holds **only** the hint line and the button. Retry, progress and error lines appear in the scrolling area, just above the bar.
- Padding: `--space-3` plus `env(safe-area-inset-bottom)`. Background `--color-surface`, with a `--border-thin` top border.
- The form sets `scroll-padding-bottom` to the bar's height, so a focused field is never hidden behind it (WCAG 2.4.11).
- When the on-screen keyboard is open (detected through `visualViewport`), the bar stops being sticky and sits at the end of the form.
- From `--bp-tablet`, the button sits inline at the end of the form.

### Photo picker

| State | UI |
|---|---|
| Empty | `[Camera]` "Add a photo". Phones offer the camera or the library. |
| Preparing | A box at `--media-preview` height with `[LoaderCircle]` "Preparing photo…". The send hint reads "Wait for the photo to finish…". |
| Ready | The thumbnail (`object-fit: cover`, `--media-preview` tall, `--radius-md`, alt "Your photo"), captioned "Photo added · 412 KB" in tabular numbers. Two text buttons: **Change photo** and **Remove**, each at `--tap-min`. |
| Will process after sending | The browser couldn't read the file (for example HEIC) and the original is under 10 MB: `[ImageUp]` "Photo added · it will be processed after sending." |
| Too large to send | The original is over 10 MB and couldn't be shrunk: a danger line, "This photo is too large to send (over 10 MB). Choose a different photo." Checked on the phone before uploading. |

### Text

- A `<textarea>` labelled "What's damaged? (optional)", 16 px, with `maxlength="2000"`.
- From 1,800 characters, the counter "1,850 / 2,000" appears under the field in `--text-sm`. A polite announcement is made only at 1,800 and at 2,000.
- At 2,000 the counter reads "That's the limit." in `--color-danger`, with a `[CircleAlert]` icon.
- Because of `maxlength`, there's no "too long" server error to design.

### Send button

- **It's never truly `disabled`.** When it isn't ready it uses `aria-disabled="true"`, `--color-disabled-bg` and `--color-disabled-text`, so it stays focusable and screen readers can reach the hint that explains why.
- Tapping it while it's not ready: with no photo and no text, focus moves to the photo picker. While a photo is preparing, focus stays on the button and "Wait for the photo to finish" is announced politely.
- It's the only primary button in the view.

### Offline

When `navigator.onLine` turns false, a neutral line appears at the top of the form: `[WifiOff]` "You're offline. You can fill in the report now and send it when you have signal." It's in a polite live region. Sending still tries once, then goes to screen 3.

---

## Screen 1a: Location section ("Where is it?")

Each status line shows an icon and text on a coloured background, never colour alone, and sits in an `aria-live="polite"` region.

**Location rules for the map:**
1. **Opening the map sets nothing.** Until the resident moves it, the location stays in the state that opened the map: denied or timed out means no location; a poor fix means the GPS point with its real accuracy; an outside-town fix means no location.
2. **The first move the resident makes** switches the location to `manual` (accuracy `MANUAL_PIN_ACCURACY_M`) and shows "Pin placed". Later moves update that point. There's no confirm button.
3. **Sending with the map open but never moved** sends the earlier state, never the map centre. The town centre is never sent as a location.

| State | UI |
|---|---|
| Idle | A secondary button, `[LocateFixed]` "Use my location", plus the hint "We only use it for this report." |
| Locating | The button becomes the line `[LoaderCircle]` "Finding you…". After 5 s, a text button **"Place it on a map instead"** appears. It stops the location request and opens the map at the town centre. |
| Good fix inside town (≤ 100 m) | A success line: `[CircleCheck]` "Location added · ±12 m", plus a text button **"Adjust on map"** that opens the map at the fix. |
| Fix outside town (any accuracy) | The client checks the fix against the town boundary from the settings. A warning line: `[TriangleAlert]` "Your location looks outside Pleasanton. Move the map to where the damage is." The map opens at the town centre. |
| Poor fix (> 100 m, inside town) | A warning line: `[TriangleAlert]` "Your location is rough (±240 m). Move the map so the pin sits on the damage." The map opens at the fix. A text button, **"Keep rough location"**, closes the map and keeps the fix with its real accuracy. |
| Denied, unavailable or timed out | A neutral line: `[MapPinOff]` "Location is off. Move the map so the pin sits on the damage." The map opens at the town centre. A text link: "Can't place it? Describe where it is instead." It closes the map and focuses the text field. |
| Pin set (after the first move) | A success line: `[CircleCheck]` "Pin placed". The map stays open. Before the first move, the opening state's line stays as it was. |
| Skipped | A neutral line: "No location set." Then a hint that depends on what's filled in. **With text:** "Describe where it is, e.g. 'corner of Elm and 3rd'." **Photo only:** "If your photo saved a location, we may use it. Otherwise, add a description so it can be placed on the map." Both are allowed (spec updated). |

### Pin map (`PinDropMap`)

```
┌─────────────────────────────────────┐
│ ┌─────────────────────────────────┐ │
│ │            map tiles            │ │  ← --map-sm tall (mobile), --radius-lg,
│ │             [pin.svg]           │ │    --border-thin; the pin is fixed at the
│ │                                 │ │    centre and the map moves under it
│ │ [Plus]                          │ │  ← zoom buttons --tap-min, with aria-labels
│ │ [Minus]    © OpenFreeMap © OSM  │ │  ← attribution --text-xs
│ └─────────────────────────────────┘ │
│ Move the map so the pin sits on the │
│ damage. Use two fingers to move it. │
└─────────────────────────────────────┘
```

- **Gestures:** MapLibre `cooperativeGestures`, so one finger scrolls the page and two fingers move the map. This avoids trapping the page scroll.
- **Bounds:** `maxBounds` is the town boundary, so the pin can't leave the town (there's no "snap back" state to design). It starts at zoom 16.
- **Keyboard:** once the map has focus, the arrow keys move it and +/− zoom. `role="application"`, labelled "Map. Use arrow keys to move the map under the pin."
- **After the first move only:** a polite announcement, "Pin placed". Later pans announce nothing, so screen readers aren't flooded. There's no street-name lookup.
- **Reduced motion:** `animate: false`, no inertia, instant zoom.
- **Loading tiles:** `--color-surface-sunken` with "Loading map…".
- **Tiles fail:** `[MapPinOff]` "Map unavailable. Describe where it is in your text." Sending still works.

---

## Screen 2: Sending

The send bar only changes the button label. Status lines appear in the scrolling area, just above the bar.

| State | UI |
|---|---|
| Uploading | The button reads "Sending…" with `aria-busy="true"`. Its status line shows **"Sending photo… 60%"**, with progress from XHR upload events in tabular numbers and a progress bar `--space-1` tall in `--color-primary`. A text-only report shows just "Sending…". The form controls are set to `aria-disabled` (so they stay focusable) and dimmed to `--opacity-locked`. |
| Retrying | A warning line: `[RefreshCw]` "Weak signal. Retrying (2 of 3)…". Announced politely. |
| Waiting after a rate limit (Retry-After ≤ 60 s) | A neutral line: "Lots of reports from this connection. Sending automatically in 40 s." The countdown updates on screen, but screen readers only hear the start and "Sending now". |

Nothing jumps or scrolls. The resident's thumb stays where it was.

---

## Screen 3: Send failed

| Case | UI |
|---|---|
| Network, after 3 attempts, saved | A warning line: `[CloudOff]` "Couldn't send. Your report is saved on this phone. Try again when you have signal." The button is relabelled **Try again** (the same button, still the only primary; it reuses `client_submission_id`). |
| Network, after 3 attempts, can't save (private browsing, IndexedDB unavailable) | A warning line: "Couldn't send. Keep this page open and try again when you have signal. Your report can't be saved on this phone." Same **Try again** button. |
| Rate limited with Retry-After > 60 s | A neutral line: "Too many reports from this connection. Try again in a few minutes." Same **Try again** button, `aria-disabled` until the time passes. |
| Passcode expired or changed (401 on send) | The report is kept on the phone, and screen 0 opens with "The demo code has changed. Enter the new code to send your saved report." Once accepted, the resident returns to the form, filled in, with the button labelled **Send saved report**. Nothing sends on its own. |

The fields stay filled and editable.

### Screen 3r: Unsent-report resume (nice-to-have)

When `/report` opens with a saved report:
- A neutral banner at the top says "You have a report that didn't send (saved 14:32)."
- The form is pre-filled with it, and the send button is labelled **"Send saved report"**. That's still the single primary button; the banner has no button of its own.
- A text button, **"Discard saved report"**, opens a small confirm dialog: "Discard this report? It hasn't been sent." with **[Discard]** (danger text button) and **[Keep it]** (secondary). The dialog uses `--color-surface`, `--radius-lg` and `--shadow-md`, over a backdrop of `--color-backdrop`. Focus is trapped in the dialog, and Esc keeps the report.

---

## Screen 4: Field-level errors

An **error summary** appears at the top of the form (the GOV.UK pattern): it receives focus, and each item links to its field. It appears only after a send attempt.

| Error | Where | Copy |
|---|---|---|
| `422 OUTSIDE_SERVICE_AREA` | Location section; the map reopens at the town centre | "That spot is outside Pleasanton. This prototype only covers Pleasanton. Move the map to where the damage is." |
| `415` photo type | Photo section | "We couldn't read that photo. Choose a different one, or send without a photo." |
| `413` photo too large | Photo section | "That photo is too large (over 10 MB). Choose a different one." |
| `422 VALIDATION_ERROR` or any other 4xx | Summary, plus the field named in `details` | The server's `error.message`, or "Something went wrong. Try again." |

Invalid fields get `aria-invalid="true"`, a `--border-thick` `--color-danger` border and a `[CircleAlert]` message linked with `aria-describedby`.

---

## Screen 5: Confirmation

### Wireframe at 375 px

```
┌─────────────────────────────────────┐
│ Storm Damage Reports · Pleasanton     │
│                                     │
│ [CircleCheck --icon-lg success]     │
│ We got your report                  │  ← --text-2xl 700, receives focus
│ In this demo, it goes to a          │  ← --text-base
│ dispatcher screen. Nobody may read  │
│ it, so don't rely on it.            │
│                                     │
│ ┌─────────────────────────────────┐ │  ← summary card: surface, --border-thin,
│ │ [thumb]  Big tree down across   │ │    --radius-md; thumb --media-thumb
│ │          Maple St near the…     │ │
│ │          [MapPin] Your location │ │
│ │          ±12 m · Sent 14:32     │ │
│ └─────────────────────────────────┘ │
│                                     │
│ [LoaderCircle] Checking your        │  ← polite live region, --text-sm
│ report…                             │
│                                     │
│ [EmergencyNotice — full text]       │
│                                     │
│ [  Report something else  ]         │  ← secondary (no primary on this view)
│ ─────────────────────────────────── │
│ Portfolio prototype · not operated… │
└─────────────────────────────────────┘
```

| State | UI |
|---|---|
| Received | As shown. |
| Processed, with a type | "Logged as: Fallen tree". Informational only; residents never see a ranking. |
| Processed, no type | "Logged for review." |
| Check ended (60 s or failed) | The checking line quietly disappears. The report is safely stored. |
| **Possible emergency** (`peopleInDanger: true`) | Described below. |
| Location summary | "Your location ±12 m" / "Pin you placed" / "From your photo" / "No location: from your description" / "No location". |

### Possible-emergency banner

```
┌─────────────────────────────────────┐  ← position: sticky; top: 0 (stays
│ [TriangleAlert] This may be an      │    visible while scrolling);
│ emergency. Call 911 now. Don't wait │    --color-emergency bg, white text
│ for this report to be reviewed.     │    --text-lg 600
│ ┌─────────────────────────────────┐ │
│ │ [Phone]      Call 911           │ │  ← white button, --color-emergency
│ └─────────────────────────────────┘ │    text, --control-lg, tel:911,
└─────────────────────────────────────┘    focus ring --color-focus-on-dark
```

- **Announcement:** it renders with `role="alert"` only, so it's announced once. **Focus is not moved**, which avoids announcing it twice. The banner is first in the DOM, so its **Call 911** button is the first Tab stop.
- **Height:** when it appears, the page sets `scroll-padding-top` to the banner's height, so focused elements are never hidden under it (WCAG 2.4.11). After the resident scrolls down past `--space-12`, it collapses to one line: `[TriangleAlert]` "Possible emergency" plus the **Call 911** button (`--control-lg`). It expands again at the top of the page. Under reduced motion it switches without animation.
- It has no dismiss button and no animation: it appears instantly.
- The static notice is hidden while the banner shows.
- Only `people_in_danger` triggers it. A downed line on its own is a normal report, and the static notice covers lines on people, cars or buildings.

"Report something else" resets the form, clears IndexedDB, starts a new `client_submission_id` and moves focus to the page heading.

---

## Responsive

| Width | Changes |
|---|---|
| 320 px | Same as 375 px. The long header wraps onto two lines, and the buttons stay full width. Checked for no horizontal scrolling. |
| 375 px (mobile) | One column, `--space-4` padding, the sticky send bar, a `--map-sm` map, the photo preview full width. |
| 768 px (`--bp-tablet`) | A `--content-max` column left-aligned at `--space-6`. The send button sits inline at the end (not sticky). The map is `--map-md`. |
| 1440 px (≥ `--bp-wide`) | The same column, plus an `--aside-width` aside on the right titled **"In this demo"**, in `--text-sm` secondary. It says: "1. Reports like yours are grouped when they describe the same damage. 2. A dispatcher sees them ranked on a map. 3. They approve or reject a drafted work order. Reports here are made up, and no real crew is sent." It explains the portfolio demo to reviewers, and it's hidden below `--bp-wide`. |

There's no horizontal scrolling at any width. Every tap target is at least `--tap-min`.

---

## Motion plan

| Element | Animation | Trigger | Duration | Easing |
|---|---|---|---|---|
| Status lines | Fade in | State change | `--duration-fast` | ease-out |
| Pin map | Height expand plus fade | Opens | `--duration-base` | ease-out |
| Photo preview | Fade in | Ready | `--duration-fast` | ease-out |
| Upload progress bar | Width | Progress events | Linear, no easing | — |
| Confirmation view | Fade in | After sending | `--duration-base` | ease-out |
| Emergency banner | **None** | `peopleInDanger` | 0 | — |
| Spinners | Rotate | Loading | 1 s loop | linear |

**Reduced motion:** every fade and expand is instant, spinners become a static `[Ellipsis]` with the text unchanged, and the map runs with `animate: false` and no inertia.

---

## Accessibility checklist

- [x] **Contrast:** every pair is checked in the tokens file. Focus rings: `--color-focus` on light surfaces (5.6:1) and `--color-focus-on-dark` on the emergency banner (6.6:1).
- [x] **Visible labels** on every control; placeholders are examples only.
- [x] **Keyboard order** follows the visual order: notice "Call 911" → photo → text → location → map (when open) → send.
- [x] **A visible focus ring** on everything, 3 px with a 2 px offset.
- [x] **The send button is never `disabled`:** it uses `aria-disabled` and `aria-busy`, so focus isn't lost and the hint stays reachable.
- [x] **Errors** use `aria-invalid` and `aria-describedby`, plus a focusable error summary.
- [x] **Live regions:** status lines are polite. The emergency banner uses `role="alert"` and doesn't move focus. The counter and the rate-limit countdown announce only at thresholds.
- [x] **Tap targets** are at least `--tap-min`. The sticky bar respects the safe area and never hides a focused field (2.4.11).
- [x] **Never colour alone:** every status has a Lucide icon and text.
- [x] **Reduced motion**, including the map's animation.
- [x] **Images:** the photo's alt is "Your photo"; decorative icons are `aria-hidden`.
- [x] **Language:** plain words, `lang="en"`.

---

## Self-check

1. **Real app or AI template?** Real. There's no hero, gradient or feature cards, and no emoji. The desktop aside exists to explain the demo to reviewers, not for decoration.
2. **Clear hierarchy?** The title is 28/700 at every width, against 18/600 labels and 16 px body. One primary button per view.
3. **The accent draws the eye to the action?** Teal appears only on the primary button, links and upload progress.
4. **Enough white space?** `--space-8` between sections.
5. **Specific, honest copy?** "In this demo, it goes to a dispatcher screen. Nobody may read it, so don't rely on it." The prototype footer is on every view.
6. **Matches the civic-utility personality?** Yes, and red only appears for a real flag.
7. **Every state covered?** Start-up, passcode, photo, location (8 states), sending with progress, retry, rate limit, failed (saved, can't save, passcode expired), resume, errors, confirmation (6 states), offline, map tiles failing.

## Changes from revision 1 (Design Gate round 1)

- **HIGH 1:** a white focus ring on the emergency banner (`--color-focus-on-dark`).
- **HIGH 2:** start-up screen L, with slow and failed states.
- **HIGH 3:** one primary per view. Resume relabels the send button, and "Try again" is the same button.
- **HIGH 4:** the full emergency text on both screens.
- **HIGH 5:** honest confirmation copy, a demo-honest aside, and the prototype footer everywhere.
- **HIGH 6:** the client checks the fix against the town boundary, a "Fix outside town" state, "Adjust on map", the 422 reopens the map, and the unreachable snap-back state is removed.
- **HIGH 7:** every size now comes from tokens; new sizing, breakpoint, border and icon tokens.
- **MEDIUM:**
  - the notice at `--text-base` with power-line wording;
  - a sticky emergency banner with direct copy and `role="alert"` without moving focus;
  - an offline state, upload progress, `aria-disabled`, and a can't-save case;
  - the sticky bar slimmed down, with safe area, keyboard handling and `scroll-padding`;
  - the map: "move the map" wording, moving sets the location, `cooperativeGestures`, reduced motion, no street-name lookup;
  - photo-only reports allowed, plus a hint about the photo's location;
  - the passcode API defined (R11), plus the 401 state and "No code?";
  - Lucide icons and a custom pin;
  - 429 follows the spec, auto-retrying when the wait is ≤ 60 s.
- **LOW:**
  - the photo picker is one control with a solid border, "Change photo", and a 10 MB check on the phone;
  - one counter format and `maxlength`;
  - the title is 28 px at every width;
  - "Logged for review";
  - the discard dialog is defined, and "Cancel" while locating became "Place it on a map instead";
  - resume is nice-to-have, matching the spec;
  - 320 px is checked.

The town is Pleasanton, California (D1). Wireframes show it as the `{TOWN_NAME}` value.

## Changes from revision 2 (Design Gate round 2)

- **HIGH:** opening the map sets no location. The first move switches to `manual`, and an unmoved map sends the earlier state. The town centre is never sent.
- **MEDIUM:** the emergency banner sets `scroll-padding-top`, collapses to one line after scrolling, and its Call 911 button is the first Tab stop. The leftover "crew" and "we'll use it" copy is fixed, and the confirmation copy is demo-honest. An expired passcode returns to the form instead of sending automatically. The spec says `aria-disabled`, not `disabled`.
- **LOW:** token usage cleaned up (`--text-lg` 600, the progress bar at `--space-1`, `--tap-min`, a new `--color-backdrop`), the offline line is a live region, tapping Send while a photo prepares is defined, and the spec gained a `401 PASSCODE_INVALID` row and centre-pin wording.

## Build notes from the Design Gate (non-blocking)

- Announce "Pin placed" on the first move only.
- At 320 px, check that the collapsed banner's height matches `scroll-padding-top`.
