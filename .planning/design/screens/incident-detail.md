# Screen design: incident detail (Feature 7)

**Date**: 2026-12-24
**Status**: approved
**Designer**: Claude (main agent)
**Critic**: design-critic agent
**Verdict**: PASSED (round 2)
**AI assets**: none (not configured; the page shows real report photos only)

**Sources:** `.planning/specs/incident-detail.md`, with R1, R2, R4 and R13 and D6 from `_shared-contracts.md` winning where they differ. Tokens: `.planning/design/system/tokens.md`. Personality: `.planning/design-config.md`. This page reuses the shared elements defined in `.planning/design/screens/live-map.md` (priority badge, damage type label, emergency flag, location source, demo footer) unchanged.

**The job of this page:** let a dispatcher decide, in under a minute, whether the reports in one incident really describe one thing, and fix it if they don't. Everything else (closing, the work order) is secondary to that judgement.

---

## Screen inventory

| # | Screen or part | States | Priority |
|---|---|---|---|
| 1 | Incident page (`/dispatch/incident?id=`) | loading, default, closed, merged-redirect, not found, error, stale (conflict), selection mode | must |
| 2 | Report card | default, selected, extraction pending, extraction failed, low confidence (unclassified), photo missing, no photo, flagged people in danger | must |
| 3 | History timeline | default, undoable merge, undone merge, absorbed merge, many events (40+) | must |
| 4 | Split dialog | confirm, sending, error | must |
| 5 | Undo dialog | confirm (lists what moves and what is skipped), sending, error | must |
| 6 | Close dialog and reopen | confirm with reason, sending, validation error; reopen confirm | must |
| 7 | Banners | 911 notice, conflict, redirected, closed | must |
| 8 | Work order slot | empty ("Draft work order"), draft, approved, rejected, stale | slot only; Feature 8 designs its contents |

---

## Wireframe at 1440 px

```
┌──────────────────────────────────────────────────────────────────────────────────────────────┐
│ Damage Triage · Pleasanton                      ● Live   3 waiting · 0 failed    Sam  Sign out│ ← same header as /dispatch
├──────────────────────────────────────────────────────────────────────────────────────────────┤
│ ← Back to map                                                                                 │ ← link, keeps list filters
│                                                                                               │
│ ┌──────────────────────────────────────────────────────────────────────────────────────────┐ │
│ │ ▌[Siren] A report says people may be in danger. Call 911 if anyone is at risk.  [Call 911]│ │ ← 911 notice, only when flagged
│ └──────────────────────────────────────────────────────────────────────────────────────────┘ │
│                                                                                               │
│ ┌────────┐  [Tree] Fallen tree                                   [Close incident]            │ ← title row
│ │82 High │  Open · 3 reports · ±35 m · GPS · updated 14:09                                    │
│ └────────┘                                                                                    │
│                                                                                               │
│ ┌──── LEFT (flexible) ────────────────────────────┐  ┌── RIGHT (--panel-width, sticky) ────┐ │
│ │ Why it ranks here                                │  │ Work order                           │ │
│ │ Road is blocked                            +30   │  │ No work order yet.                   │ │
│ │ Fallen tree                                +25   │  │ [      Draft work order       ]      │ │ ← primary (Feature 8)
│ │ 3 reports                                  +15   │  │                                      │ │
│ │ School nearby                              +12   │  │ History                              │ │
│ │ ───────────────────────────────────────────────  │  │ ┌─────────────────────────────────┐  │ │
│ │ Priority                                    82   │  │ │ 14:09  Merged 1 report           │  │ │
│ │                                                  │  │ │ 34 m apart · 91% similar ·       │  │ │
│ │ Reports (3)              Select reports to split │  │ │ 7 min apart · by the system      │  │ │
│ │ ┌──────────────────────────────────────────────┐ │  │ │ [Undo this merge]                │  │ │
│ │ │ [ ] Report 1 · 14:02 · first report          │ │  │ ├─────────────────────────────────┤  │ │
│ │ │ ┌──────────┐ "Huge tree down across Main,    │ │  │ │ 14:05  Merged 1 report           │  │ │
│ │ │ │  photo   │ can't get past"                 │ │  │ │ 61 m apart · 84% similar ·       │  │ │
│ │ │ │ --media- │                                 │ │  │ │ 3 min apart · by the system      │  │ │
│ │ │ └──────────┘ Read as: [Tree] Fallen tree ·   │ │  │ │ [Undo this merge]                │  │ │
│ │ │              High · Road blocked · 86% sure  │ │  │ ├─────────────────────────────────┤  │ │
│ │ │              "Large oak across both lanes…"  │ │  │ │ 14:02  Incident created          │  │ │
│ │ │              ±12 m · GPS                     │ │  │ │ from 1 report                    │  │ │
│ │ ├──────────────────────────────────────────────┤ │  │ └─────────────────────────────────┘  │ │
│ │ │ [ ] Report 2 · 14:05                         │ │  │                                      │ │
│ │ │ Joined because: 61 m apart · 84% similar ·   │ │  └──────────────────────────────────────┘ │
│ │ │ 3 min after the first                        │ │                                            │
│ │ │ ┌──────────┐ ...                             │ │                                            │
│ │ └──────────────────────────────────────────────┘ │                                            │
│ └──────────────────────────────────────────────────┘                                            │
│ Demo dispatcher screen · made-up reports · not operated by Pleasanton                          │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Why this layout:** the reports, the thing the dispatcher is judging, take the wide column and are read top to bottom in arrival order. History and the work order sit in a sticky right column, so "Undo this merge" stays in view beside the report it names. The priority reasons come first on the left because they answer "why am I looking at this" in one glance; they're short, so they don't push the reports far down.

**Width and columns:** the page content is capped at `--page-max` and left-aligned with the header's side padding (not centred), matching the GOV.UK-style left edge used on the report form. From `--bp-wide` the right column is a fixed `--panel-width` (the same width as the dispatch list column) and the left column takes the rest, so no percentage splits are needed.

**Why reports run oldest first and history newest first:** reports are read as a story (what was reported first, what joined), while history is checked for the latest change, which is what a dispatcher undoes.

---

## Parts

### Title row
- `PriorityBadge` (from the live-map design), then the damage type label as an `h1` at `--text-2xl` 700 ("Fallen tree", or "Unclassified" for an incident with no type).
- Line 2, `--text-sm` secondary, tabular numbers: status word ("Open", "Closed — resolved"), report count, location accuracy and source, "updated" time (local time, from the incident's last event).
- `[Close incident]` is a **secondary** button (outlined, `--color-primary` text and border) at the right of the title row. On a closed incident it becomes **Reopen** (same style).
- The emergency flag chip does **not** repeat here; the 911 notice above covers it.

### 911 notice (`EmergencyNotice`)
- Shown when any active report's current extraction has `people_in_danger: true`.
- **Same pattern as the report form's flagged banner, so the two parts of the app match:** full width, `--color-emergency` background, `--color-on-emergency` text, `[Siren]` icon, the text "A report says people may be in danger. Call 911 if anyone is at risk." and a `[Call 911]` button (white outline, `tel:911`, `--control-lg` height on mobile, `--tap-min` on desktop). Focus ring `--color-focus-on-dark`.
- Below it, inside the banner, `--text-sm`: "This was read from the report by a model. It doesn't change the priority."
- `role="alert"` on first render only (not re-announced on refetch). It can't be dismissed.
- The flagged report card also shows the emergency flag chip (outlined, from the live-map design) on its "Read as" line, so the dispatcher can see which report said it.

### Priority reasons (`PriorityReasons`)
Identical to the preview card's "Why it ranks here" block: every reason with right-aligned tabular points, a rule, and the total ("Priority 100 (capped from 112)" when capped). Informational reasons with 0 points (for example "Based on 1 report", D11) show "0" in `--color-text-secondary`, never "+0". An incident with no ranking shows "Not ranked yet — this incident has no damage type." and no total.

### Report card (`ReportCard`, an `article`)

```
┌────────────────────────────────────────────────────────────────┐
│ [ ] Report 2 · 14:05 · received 14:05                          │ ← card header = the checkbox's whole hit area
│ Joined because: 34 m apart · 91% similar · 7 min after the     │ ← merge evidence, only for joined reports
│ report it matched                                              │
│ ┌──────────────┐  "There's a tree blocking Main by the school" │ ← resident's words, --text-base, in quotes
│ │              │                                               │
│ │    photo     │  Read as  [Tree] Fallen tree · High severity  │ ← extraction line
│ │   240×180    │           Road blocked · Live wire            │ ← hazards that are true, as words
│ │              │           86% sure                            │
│ └──────────────┘  Model summary: "Large oak across both lanes  │ ← --text-sm secondary
│                   of Main St near the school."                 │
│                   ±12 m · GPS                                  │
└────────────────────────────────────────────────────────────────┘
```

- **Header:** a 20 px checkbox (`--color-border-strong`, checked fill `--color-primary`) followed by "Report N · {submitted time}". When the received time differs from the submitted time by more than a minute, it adds "· received {time}" (phones that queued a report offline). The whole header row, at least `--tap-min` tall, toggles the checkbox; its accessible label is "Select report 2: {model summary or first words of the text}".
- **"Report N"** numbers the active reports by arrival (oldest = 1) on this page only, for reading the cards. Anything that outlives the page view (history rows, toasts, dialogs after a move) names a report by its sent time instead ("the report sent at 14:05"), which never changes.
- **Distance from the centre:** each card's location line adds "· 22 m from the incident centre" (computed in the client from the report point and the centroid), so the spatial judgement doesn't rest on text alone now that the map snippet is cut. The first-report card shows it too.
- **Joined because:** built by `formatEvidence` from the merge evidence, which names the matched report (`matched_report_id`): "34 m from report 1 · 91% similar · 7 min after it". If the matched report is no longer in this incident, it reads "34 m from the report sent at 14:02 (no longer here)". Missing values are left out, never shown as "—". The first report reads "First report" instead. A report brought in by absorbing another incident reads "Joined when incident {short id} was merged in", followed by its evidence.
- **Undo from the card:** a joined report whose merge can still be undone shows a text link under its "Joined because" line: "Undo this merge (14:09)". It opens the same undo dialog as the history row. This is the main way to undo on a phone, where the history is collapsed.
- **Words:** the resident's text in quotes. No text shows "No words — photo only." in secondary. The transcript field is not shown (voice was cut in D12) unless present, in which case it's labelled "Voice note:".
- **Photo:** `--media-report` wide at 4:3 from `--bp-tablet`, full width (4:3) below; `object-fit: cover`, `--radius-md`, `loading="lazy"`. Clicking it opens the full photo in a new tab (the authenticated photo URL). Alt text: "Photo from report 2, sent at 14:05: {model summary}". No photo: the photo box is left out entirely and the text takes the full width.
- **Read as line:** the damage type label, the severity word, then each true hazard as a word ("Road blocked", "Live wire", "Structure hit", "Vehicle involved", "Water shallow/deep"), then "N% sure" (rounded). Nothing in colour alone.

| Report card state | What shows |
|---|---|
| Default | As drawn. |
| Selected | A 2 px `--color-primary` inset shadow (`box-shadow: inset 0 0 0 2px`, so the layout doesn't shift), background `--color-selected-bg`, checkbox checked. |
| Extraction pending | The Read as line becomes "Analysing… " with a 16 px spinner, `aria-busy="true"` on the line. |
| Extraction failed | "Couldn't analyse this report." in `--color-warning` with `[TriangleAlert]`; words and photo still show. |
| Low confidence (D9) | Read as line as usual, followed by "Too unsure to classify (below 40%) — treated as unclassified." in secondary. |
| Photo missing in storage (404) | A `--color-surface-sunken` box the same size with `[ImageOff]` and "Photo unavailable". |
| Photo failed to load (network or 5xx) | The same box with "Photo didn't load" and a `[Try again]` text link that reloads just that image. |
| People in danger | The emergency flag chip on the Read as line. |
| Closed incident | Checkbox and undo link hidden; header reads "Report 2 · 14:05". |
| Only report in the incident | Checkbox hidden (a split could never succeed); the section helper text reads "One report — nothing to split." |

### Selection toolbar
- Appears when one or more cards are checked. On desktop it's sticky at the bottom of the left column; on mobile it's fixed to the bottom of the screen above the safe area.
- Content: "2 of 3 reports selected" · `[Clear]` (ghost) · `[Split into new incident]` (**primary**).
- While the toolbar shows, the right column's "Draft work order" drops to secondary style, so there's still one primary button on screen.
- **All reports selected:** the split button is disabled and the line above it reads "Leave at least one report in this incident." (`aria-describedby` on the button).
- The section heading's helper text, "Select reports to split", sits beside "Reports (3)" and is hidden on a closed incident.

### History timeline (`IncidentHistory`, an `ol`, newest first)

```
14:20  Undone by Sam                           ← undo row
       Moved report 2 to incident 9c3…         ← link to that incident
       Kept apart from 2 reports here
14:09  Merged 1 report        Undone           ← "Undone" tag (outlined chip, secondary) replaces the button
       34 m apart · 91% similar · 7 min apart · by the system
14:05  Merged incident 77d… (2 reports)        ← absorbed merge
       61 m apart · 84% similar · by the system
       [Undo this merge]
14:02  Incident created from 1 report
```

- Each row: time (`--text-sm` 600, tabular), a plain sentence for what happened, the evidence line in secondary, and the actor ("by the system" or "by Sam").
- **Undo button:** `[Undo this merge]`, secondary, only where `can_undo` is true. Its accessible name is "Undo merge of 1 report from 14:09".
- **Split rows** read "Split 2 reports into incident 9c3…" (on the source) or "Created by splitting 2 reports from incident 6f1…" (on the new one), each with a link.
- **Status rows** read "Closed by Sam — resolved: "Crew cleared it"" or "Reopened by Sam".
- **Many events:** on mobile only the 20 newest show, then `[Show all 43 events]`. On desktop the right column is sticky with `max-height: calc(100vh - var(--header-height) - var(--space-8))` and scrolls inside itself; that scroll region is `tabindex="0"`, `role="region"`, `aria-label="Work order and history"`, so keyboard users can scroll it.
- **Incident IDs** everywhere on this page (history, dialogs, toasts, banners) show as the first 3 characters and an ellipsis, with the full ID in the link's accessible name. This is the one ID rule for the dispatcher screens.

### Work order slot
The top of the right column belongs to Feature 8, whose design (`work-order.md`, section 1) defines every state of it. This page only fixes its position and that its main button is the page's primary action. Feature 8 is built in the same week, so the slot never ships in a placeholder state; until it lands in the build, the slot is simply not rendered.

---

## Dialogs (`ConfirmDialog`)

All three are modal: `--color-backdrop`, `--radius-lg`, `--shadow-md`, max width `--dialog-max` (full screen below `--bp-tablet`). The dialog has `aria-labelledby` pointing at its title, and the title (`tabindex="-1"`) is where focus moves on open; Esc and `[Cancel]` close it, focus returns to the button that opened it. The confirming button is the only primary in the dialog; while sending it shows a spinner and "Splitting…", and both buttons are disabled.

### Split
```
Split 2 reports into a new incident?

  Report 2 · 14:05 · "There's a tree blocking Main by the school"
  Report 3 · 14:09 · photo only

These reports become their own incident with their own priority.
They won't be merged back into this one automatically.

                                  [Cancel]  [Split into new incident]
```
Success: the dialog closes, a toast says "Split 2 reports into a new incident" with an `[Open new incident]` link, and the page shows the new state from the response, then refetches. The same link is in the new history row, so the toast is never the only way there.

**Toasts** (all actions): toasts that hold a link stay until dismissed (`[Dismiss]` button, Esc when focused); others stay 6 s and pause while hovered or focused. Each toast's link also exists in the page (the history row).

### Undo
```
Undo the merge from 14:09?

Moves out:   Report 2 · 14:05 · "There's a tree blocking Main…"
Already gone: Report 4 (split off at 14:15) — nothing to do      ← only when some were skipped

Incident 77d… comes back with these reports.                     ← absorbed merge
— or —
They become a new incident.                                      ← plain merge

They won't be merged back into this one automatically.
                                         [Cancel]  [Undo merge]
```
Success toast: "Restored incident 77d…" or "Moved 1 report to a new incident", plus "1 report was already split off" when some were skipped. Each toast has an `[Open]` link.

### Close
```
Close this incident?

Reason (required)
( ) Resolved — the damage has been dealt with
( ) Duplicate — another incident covers it
( ) Not actionable — nothing for a crew to do
( ) Invalid — not real damage

Note (optional)
[                                              ]  0 / 500

Closed incidents can't be split or undone until you reopen them.
                                         [Cancel]  [Close incident]
```
- The reasons are radio buttons with visible labels (not a select), so every option and its meaning is visible.
- Submitting with no reason shows an error summary at the top of the dialog ("Choose a reason") linked to the radio group, GOV.UK style, and the group gets `aria-invalid`.
- The counter turns `--color-danger` past 500 and the button stays enabled; the server's 400 is shown the same way.
- **Reopen** uses a short confirm: "Reopen this incident? It can receive new reports again." `[Cancel]` `[Reopen]`.

---

## Banners (top of the content, under "Back to map", in this order)

| Banner | Look | Text | Action |
|---|---|---|---|
| 911 notice | emergency (above) | see above | `[Call 911]` |
| Conflict | `--color-warning-bg`, `[RefreshCw]`, `--color-warning` text | "This incident changed while you were looking. Reload to see the latest — your selection stays until you do." | `[Reload]` (secondary) |
| Redirected | `--color-surface-sunken`, `[Info]` | "The incident you opened was merged into this one." | none |
| Closed | `--color-surface-sunken`, `[CircleCheck]` | "Closed — resolved · by Sam at 15:02: "Crew cleared it"" | `[Reopen]` (secondary) |

- The conflict banner is `role="status"` and appears after a 409 from any action, or when the stream reports a change while reports are selected or a dialog is open. After a 409 the dialog closes and focus moves to `[Reload]`.
- **After Reload,** selected reports that are still in this incident stay selected; any that moved elsewhere are dropped from the selection, and a line above the toolbar says "1 selected report moved to another incident and was unselected."
- When the stream reports a change and nothing is selected, the page refetches quietly and sections whose content changed get the `--duration-highlight` background fade (`--color-selected-bg` to transparent).

---

## Page states

| State | What the dispatcher sees |
|---|---|
| Loading | Skeleton title row (badge block and two text bars), a skeleton reasons block, 2 skeleton cards (photo block and three text bars) and 3 skeleton history rows, all pulsing at `--duration-pulse`. `aria-busy` on the main region. |
| Default | As in the wireframe. |
| Selection mode | Toolbar shown, Draft work order secondary. |
| Closed | Closed banner, Reopen in the title row, no checkboxes, no undo buttons, helper text hidden. |
| Closed with 0 active reports | Reports section reads "No active reports — all were split or moved." with links to those incidents from the history. |
| Merged redirect | The URL is replaced (no new history entry) and the redirected banner shows. |
| Not found (404) | Title "This incident doesn't exist", text "It may have been removed, or the link is wrong.", `[Back to map]` primary. |
| Error | The API's `error.message` in a `--color-danger-bg` box with `[Retry]`. Data already shown stays visible at `--opacity-locked`. |
| Action error (400) | The dialog stays open with the message in its error summary (for example "Leave at least one report in this incident."). |
| Session expired (401) | The shared `RequireSession` flow: back to sign-in, then return to this incident. |

---

## Responsive

| Width | Layout |
|---|---|
| 1440 px | As drawn: left column fluid, right column `--panel-width` and sticky below the header; content capped at `--page-max`. |
| `--bp-wide` (1100)–1439 px | The same two columns; card photos stay `--media-report`. |
| 768–1099 px | One column: banners, title row, reasons, reports, work order slot, history (expanded). Photos `--media-report` beside the text. |
| 375 px | One column: banners, title row (Close incident moves under line 2 as a full-width secondary button), reasons, reports with full-width photos, work order slot, history as an accordion ("History (5 events)") collapsed by default. Undo is reachable from each joined card's link, so the collapsed history never hides it. The selection toolbar is fixed to the bottom; the page gets matching bottom padding so the last card isn't hidden. |
| 320 px | As 375; the toolbar wraps "2 of 3 selected" above the two buttons. |

---

## Motion plan

| Element | Animation | Trigger | Duration | Easing |
|---|---|---|---|---|
| Selection toolbar | Slide up `--motion-slide` and fade | First card checked | `--duration-base` | ease-out |
| Selected card | Border and background change | Check / uncheck | `--duration-fast` | ease-out |
| Dialog | Fade and scale `--motion-scale-from` → 1; backdrop fade | Open | `--duration-base` | ease-out |
| Toast | Fade and slide `--motion-slide` | Action success | `--duration-base` | ease-out |
| Changed section | Background fade from `--color-selected-bg` | Quiet refetch with changes | `--duration-highlight` | ease-out |
| Skeleton | Pulse | Loading | `--duration-pulse` loop | ease-in-out |

Under `prefers-reduced-motion: reduce` every animation is instant, and the changed-section fade becomes a 1 s static tint.

---

## Accessibility checklist

- [x] Contrast: every text and background pair comes from the tokens file, where each is checked (body 15.3:1, secondary 7.4:1, warning 6.5:1, white on emergency 6.6:1, primary text 5.6:1).
- [x] Landmarks: `header`, `main` (with the `h1`), the history as an `aside` with `h2` "History" on desktop.
- [x] Headings in order: `h1` type, `h2` "Why it ranks here", "Reports (3)", "Work order", "History"; each card's "Report N" is an `h3`.
- [x] Keyboard: tab order follows the visual order (banners, title row, reasons, cards top to bottom, toolbar, right column). Space toggles a card checkbox; Enter on a history row's link opens that incident.
- [x] Focus: 3 px `--color-focus` ring with a 2 px offset everywhere; `--color-focus-on-dark` on the 911 banner.
- [x] Dialogs trap focus, close on Esc and restore focus. Error summaries link to their fields.
- [x] Live regions: toasts in one `aria-live="polite"` region; the conflict banner `role="status"`; the 911 notice `role="alert"` once.
- [x] Images: every photo has alt text built from the report number, time and model summary; decorative icons are `aria-hidden`.
- [x] Nothing by colour alone: selection shows a checked box and a "selected" count; priority shows number, word and icon; undone merges show the word "Undone"; extraction states use words and icons.
- [x] Touch targets: card headers, buttons and the undo button are at least `--tap-min`; the 911 button is `--control-lg` on mobile.
- [x] Reduced motion respected (see the motion plan).
- [x] The checkbox labels and undo button names say which report or merge they act on, not just "Select" or "Undo".

---

## Self-check

1. **Real app or AI template?** A working screen built around one judgement: reports in arrival order with "Joined because" evidence beside each, and the undo button in the history next to the same evidence. No hero, no cards-for-decoration, no gradients.
2. **Hierarchy:** the type heading and priority badge first, then why it ranks, then the reports. The right column is quieter (smaller text, no tint).
3. **Accent:** `--color-primary` appears on the one primary button (Draft work order, or Split when selecting), links, the selected card border and focus rings. Red only on the 911 banner and the High badge.
4. **Whitespace:** `--space-8` between sections, `--space-6` inside cards, `--space-4` between history rows.
5. **Specific copy:** "34 m apart · 91% similar · 7 min after the report it matched", "Leave at least one report in this incident.", "Incident 77d… comes back with these reports."
6. **Personality:** calm, dense enough for a dispatcher, plain words, GOV.UK error summaries in dialogs.
7. **States:** loading, default, selection, closed, closed-and-empty, redirect, 404, error, action error, 401, conflict, and every report card state (pending, failed, low confidence, missing photo, no photo, flagged).

---

## Spec and contract changes this design needs

These follow R13 and D6, or come from the design; they go into the Feature 7 plan, and the spec gets a note when it's planned.

1. **Error codes (R13):** an emptying split returns `SPLIT_WOULD_EMPTY_INCIDENT` (the spec says `CANNOT_SPLIT_ALL`); undo with nothing left returns `NOTHING_TO_UNDO` instead of writing an empty undo event (spec edge case 5). The UI shows the server's message for both.
2. **`incidents.version` starts at 1 (R13)**, not 0. The column and `closed_reason` already exist from week 2, so Feature 7 needs no migration for them.
3. **No `report_number` in the API:** the client numbers reports by position.
4. **The detail response's report `merge_evidence` must include `matched_report_id`** (the merge engine already writes it), and each history row's `can_undo` is also shown on the matching card.
5. **The detail response adds `updated_at`** (the time of the incident's latest event), for the title row's "updated 14:09". If the list payload already carries it, reuse the same field.
6. **History rows need the target incident ID for split and undo events** (`new_incident_id`, `target_incident_id`), which the evidence shapes in the spec already carry.
7. **Close reasons** are radio buttons, not a select (the spec's UI behaviour says "select"); the values are unchanged.
8. **Cut for v1 (D6, R2):** "Move to incident…", undoing an undo, removing merge blocks, and the map snippet on this page. The full-screen photo viewer is replaced by opening the photo in a new tab.
9. **Transcript** shows only if present; voice notes were cut (D12), so in practice it never shows.

---

## Changes from revision 1 (Design Gate round 1)

1. New tokens instead of raw values: `--media-report`, `--dialog-max`, `--page-max`, `--motion-slide`, `--motion-scale-from`; the right column uses the existing `--panel-width`; dialogs go full screen below the existing `--bp-tablet`.
2. Undo on a phone: each joined card has "Undo this merge (14:09)".
3. Evidence names the matched report ("34 m from report 1 · 91% similar · 7 min after it"); history, toasts and dialogs name reports by sent time, which never changes.
4. Each card shows its distance from the incident centre.
5. On one-column layouts the work order slot follows the reports; the "later update" copy is gone.
6. Toasts with links stay until dismissed, and every link is also in the history.
7. Single-report incidents hide the checkboxes ("One report — nothing to split.").
8. The sticky right column's scroll region is focusable and labelled, with a stated max height.
9. The selected card uses an inset shadow (no layout shift); dialogs state `aria-labelledby` and the focus target; selection after a conflict reload is defined; a photo that fails to load gets "Try again". Checked: `people_in_danger` is a 0-point informational reason in `rules.yaml`, so "doesn't change the priority" is true.
