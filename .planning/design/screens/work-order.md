# Screen design: work order (Feature 8)

**Date**: 2026-12-24
**Status**: approved
**Designer**: Claude (main agent)
**Critic**: design-critic agent
**Verdict**: PASSED (round 2, with the critic's two final fixes applied)
**AI assets**: none

**Sources:** `.planning/specs/work-order.md`, with D4, D8 and D12 from `_shared-contracts.md` (Ollama is cut, so the description is Gemini or the template). Tokens: `.planning/design/system/tokens.md`. Personality: `.planning/design-config.md`. Shared elements (priority badge, damage type label, emergency flag, location source, header, demo footer) come from `.planning/design/screens/live-map.md`; the 911 notice, banners, dialogs and toasts follow `.planning/design/screens/incident-detail.md`.

**The job of this page:** let a dispatcher check a drafted order against the incident and approve it only when it's true now. The page is built so that approving the wrong thing takes effort: a stale draft can't be approved, an AI-written description is labelled, and approval asks once more.

---

## Screen inventory

| # | Screen or part | States | Priority |
|---|---|---|---|
| 1 | Incident page work order slot | none yet, drafting, draft, draft and stale, approved, rejected, incident closed or merged | must |
| 2 | Work order page (`/dispatch/work-order?id=`) | loading, draft, unsaved changes, saving, stale (3 reasons), approved, rejected, not found, error, conflict | must |
| 3 | Facts panel (read-only, copied from the incident) | default, no location, people in danger | must |
| 4 | Editable form, including the list editor | default, edited, over limit, empty list | must |
| 5 | Decision bar | enabled, disabled with reason, sending | must |
| 6 | Approve dialog, reject dialog, leave-with-unsaved-changes dialog | confirm, sending, error | must |

---

## 1. Work order slot on the incident page

The slot sits at the top of the incident page's right column (one column on smaller screens). Its main button is the incident page's single primary action.

| Incident and order state | Slot shows | Button |
|---|---|---|
| Open, no order | "No work order yet." | `[Draft work order]` primary |
| Drafting | "Drafting… usually under 10 seconds" with a spinner, `aria-live="polite"` | Button disabled, reads "Drafting…" |
| Draft | "Draft · started 14:12 · AI-drafted" (or "· template") | `[Open draft]` primary |
| Draft, stale | `[RefreshCw]` "Draft out of date — the incident changed since 14:12" in `--color-warning` | `[Open draft]` primary |
| Approved | `[CircleCheck]` "Approved by Sam at 14:20" in `--color-success` | `[View work order]` secondary; `[Draft another]` is not offered (one order per incident until reopened) |
| Rejected | "Rejected by Sam at 14:18: "Duplicate of 9c3…"" | `[Draft work order]` primary (drafting again is allowed) |
| Incident closed or merged | "Reopen the incident to draft a work order." (closed) or nothing but the merged banner (merged) | none, or `[View work order]` if one exists |

Draft failure (network or 5xx): the slot shows the error message in `--color-danger` with `[Try again]`; the button returns to "Draft work order".

---

## 2. Work order page

### Wireframe at 1440 px

```
┌──────────────────────────────────────────────────────────────────────────────────────────────┐
│ Damage Triage · Pleasanton                      ● Live   3 waiting · 0 failed    Sam  Sign out│
├──────────────────────────────────────────────────────────────────────────────────────────────┤
│ ← Back to incident                                                                           │
│ ┌──────────────────────────────────────────────────────────────────────────────────────────┐ │
│ │ ▌[RefreshCw] This draft is out of date: 3 reports → 4 reports since 14:12.               │ │ ← stale banner (role=status)
│ │   Refresh it before approving. Fields you edited are kept.          [Refresh draft]      │ │
│ └──────────────────────────────────────────────────────────────────────────────────────────┘ │
│                                                                                               │
│ Work order · Draft                                                                            │ ← eyebrow, --text-sm 600 secondary
│ Fallen tree — Main St near the school (3 reports)                                            │ ← h1, --text-2xl, the order title
│                                                                                               │
│ ┌──── FORM (flexible) ─────────────────────────────────┐ ┌── FACTS (--panel-width, sticky) ┐ │
│ │ Title                                                 │ │ From the incident · at 14:12    │ │
│ │ [Fallen tree — Main St near the school (3 reports)]   │ │ ┌────────┐ [Tree] Fallen tree   │ │
│ │                                                       │ │ │82 High │                      │ │
│ │ Description            [Sparkles] AI-drafted —        │ │ └────────┘                      │ │
│ │                        check before approving         │ │ Hazards                          │ │
│ │ ┌───────────────────────────────────────────────────┐ │ │ Road blocked · Live wire         │ │
│ │ │ A large oak is down across both lanes of Main St  │ │ │ Why it ranks here                │ │
│ │ │ near the school, blocking traffic. Three residents│ │ │ Road is blocked            +30   │ │
│ │ │ reported it between 14:02 and 14:09. ...          │ │ │ Fallen tree                +25   │ │
│ │ └───────────────────────────────────────────────────┘ │ │ 3 reports                  +15   │ │
│ │ 312 / 2000                                            │ │ Location                         │ │
│ │                                                       │ │ 37.6624, -121.8747 · ±35 m · GPS │ │
│ │ Location note                                Edited   │ │ [Open in map]                    │ │
│ │ [In front of Pleasanton Middle School, east lane  ]   │ │                                  │ │
│ │                                                       │ │ Incident 6f1… · Open · 4 reports │ │ ← live summary (now)
│ │ Crew                                                  │ │ [Go to incident]                 │ │
│ │ [Tree crew                                  ▾]        │ │                                  │ │
│ │                                                       │ │ Description written by           │ │
│ │ Equipment                                             │ │ gemini-3.5-flash-lite            │ │ ← or "the fallback template"
│ │  1  Chainsaw                  [↑] [↓] [Remove]        │ │ (prompt wo-v1)                   │ │
│ │  2  Chipper                   [↑] [↓] [Remove]        │ └──────────────────────────────────┘ │
│ │  3  Cones                     [↑] [↓] [Remove]        │                                      │
│ │ [Add equipment    ] [Add]                             │                                      │
│ │                                                       │                                      │
│ │ Safety notes                                          │                                      │
│ │  1  Check for wires tangled in branches before cutting│                                      │
│ │  2  Treat line as live — keep everyone 10 m back.     │                                      │
│ │ [Add safety note  ] [Add]                             │                                      │
│ │                                                       │                                      │
│ │ Notes for the crew (optional)                         │                                      │
│ │ [                                                  ]  │                                      │
│ │ ┌───────────────────────────────────────────────────┐ │                                      │
│ │ │ Refresh the draft before approving.               │ │ ← reason line, only when disabled
│ │ │ [Save changes]   [Approve]               [Reject…] │ │ ← decision bar (sticky)
│ │ └───────────────────────────────────────────────────┘ │                                      │
│ └───────────────────────────────────────────────────────┘                                      │
│ Demo dispatcher screen · made-up reports · not operated by Pleasanton                          │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Width and columns:** content capped at `--page-max`, left-aligned. From `--bp-wide` the facts column is a fixed `--panel-width` and the form takes the rest (no percentage split), matching the incident page.

**DOM order (one order at every width):** banners, title, **facts panel**, form, decision bar. At wide widths CSS grid places the facts panel in the right column; on one column it sits above the form. So keyboard and screen-reader users meet the "what it was built from / what it is now" comparison before any field and before Approve, and the visual and DOM orders always agree.

**Why this layout:** the dispatcher edits on the left and checks against the facts on the right without scrolling. The facts panel shows both "what the draft was built from (at 14:12)" and "what the incident is now" (report count, status), which is the comparison that decides whether to approve. The decision bar is at the bottom of the form, so the dispatcher reaches Approve only after passing every field.

**The 911 notice** (when any report flags people in danger) sits above the stale banner, identical to the incident page's, with the same "Call 911" button. Drafting and approval are still allowed: this is a non-emergency follow-up.

### Facts panel
- At wide widths the panel is sticky with `max-height: calc(100vh - var(--header-height) - var(--space-8))` and scrolls inside itself (`tabindex="0"`, `role="region"`, `aria-label="Facts from the incident"`), so it never runs off a short screen.
- Heading "From the incident · at 14:12" (`--text-sm` 600 secondary, the drafting or last refresh time).
- Priority badge and damage type label (shared elements), then "Hazards" as words (or "No hazards reported"), then "Why it ranks here" (the same reasons block as the incident page, smaller: `--text-sm`), then "Location" with coordinates to 4 decimals, the location source line and `[Open in map]` (opens `/dispatch?incident=` with that incident selected).
- **No location:** "Location needs confirming" with `[MapPinOff]`, and the matching safety note appears in the form.
- The live line "Incident 6f1… · Open · 4 reports" uses tabular numbers; when it differs from the drafted copy, the changed part is bold ("**4 reports**") and the stale banner explains it.
- "Description written by": the model name and prompt version, or "the fallback template", in `--text-sm` secondary.
- The spec's small static map is **cut**: `[Open in map]` does the same job without a second map instance.

### Form fields
- Every field has a visible label above it (`--text-base` 600) and full-width inputs at 16 px text.
- **Edited:** fields in `edited_fields` show an outlined "Edited" chip (`--text-sm`, `--color-text-secondary`, `--border-thin`) after the label, with `aria-describedby` text "You changed this. Refreshing the draft keeps your version."
- **Kept after refresh:** after Refresh draft rebuilds the order, each field kept because it was edited shows a `--color-warning` "Kept your version — check it still matches" line under its input (with `[TriangleAlert]`), until the dispatcher changes the field and saves, or presses the line's `[It still matches]` text button. While any such line is open, Approve is disabled with that reason.
- **Unsaved:** a field changed since the last save shows a 4 px `--color-primary` left rule (`--rule-notice`) and "Not saved yet" in `--text-sm` under the input. Not colour alone: the words are there.
- **Limits match the API** (spec, update endpoint): title 1–120, description 1–2000, location note 300, crew notes 1000, equipment and safety notes up to 20 items of up to 120 characters. (800 is only the check on the model's output, not a limit on the dispatcher.)
- **Counters:** every text field shows "312 / 2000" under it (tabular, `--text-sm` secondary). Past the limit, or emptied when required (title, description), the counter turns `--color-danger`, an inline error appears ("Keep it to 2000 characters or fewer." / "Give the order a title."), the field gets `aria-invalid`, and Save is disabled with that reason.
- **Description:** a textarea (6 rows).
- **Source badge (`SourceBadge`)** beside the Description label:
  - LLM: `[Sparkles]` "AI-drafted — check before approving", outlined chip in `--color-warning` on `--color-warning-bg`.
  - Template: `[FileText]` "Template — AI drafting unavailable", outlined chip in `--color-text-secondary`. Informational, not an error.
  - After the dispatcher edits the description, the chip adds "· edited".
- **Crew:** a native `select` with the crew types from the rules file, shown as words ("Tree crew", "Road crew", "Flood response", "Utility liaison").
- **List editor (`ListEditor`)** for equipment and safety notes: an ordered list; each item shows its number, its text, and three buttons `[↑]` `[↓]` `[Remove]` (each a 44 px target with an accessible name, e.g. "Move 'Chipper' up", "Remove 'Chipper'"). Top item's ↑ and bottom item's ↓ are disabled. Below the list, a text input with a visible label ("Add equipment") and an `[Add]` button; Enter in the input also adds. Empty input: Add is disabled. Duplicate text: inline "Already in the list." Over 120 characters: the input's counter turns `--color-danger` with "Keep each item to 120 characters." and Add is disabled. At 20 items: the input and Add are replaced by "20 items is the most a list can hold. Remove one to add another." Empty list: "No equipment listed." in secondary.
- **Notes for the crew:** optional textarea, 1000 characters, same counter pattern.

### Decision bar (`DecisionBar`)
- Sticky at the bottom of the form column (bottom of the screen below 768 px), `--color-surface` with a top `--border-thin`.
- Buttons, in this order: `[Save changes]` secondary · `[Approve]` **primary** · `[Reject…]` ghost in `--color-danger` text.
- **When Approve is disabled**, a reason line sits above the buttons and is linked with `aria-describedby`:

| Why (checked in this order; the first that applies is shown) | Reason line |
|---|---|
| Stale: incident changed | "Refresh the draft before approving." |
| Stale: incident merged or closed | "This draft can't be approved. Reject it." (These two kinds have no `[Refresh draft]` button anywhere: a refresh would only return `INCIDENT_NOT_OPEN`.) |
| Over a limit or a required field empty | "Fix the highlighted field before approving." |
| Unsaved changes | "Save your changes before approving." |
| Kept fields not checked after a refresh | "Check the fields marked 'Kept your version' before approving." |
| Request running | (button shows a spinner and "Approving…"; no line) |

- Only one reason shows at a time, so the line never grows; fixing it reveals the next if any.
- Activating the `aria-disabled` Approve does nothing except move focus to the reason line (which is announced, `role="status"`).
- **Refresh draft** is likewise `aria-disabled` while there are unsaved changes, with the reason "Save your changes before refreshing." so typed text is never overwritten or silently kept.

- **Save** is enabled only when something changed and nothing is over its limit. While saving: "Saving…", and the inputs stay editable.
- Leaving the page (back link, header link, browser back) with unsaved changes opens "Leave without saving? Your changes to this draft will be lost." `[Stay]` (primary) `[Leave]`. Closing the tab uses the browser's own prompt.

### Dialogs
Same dialog pattern as the incident page (backdrop, `--radius-lg`, focus to the title, Esc closes, focus returns).

**Approve:**
```
Approve this work order?

Fallen tree — Main St near the school
Based on 4 reports, as of 14:31
Tree crew · 3 items of equipment · 2 safety notes
[Sparkles] The description is AI-drafted and you haven't edited it.   ← only when llm and unedited

Approving marks this order as approved for dispatch. This demo
doesn't contact any crew. The order can't be edited afterwards.
                                              [Cancel]  [Approve]
```
- **If the draft goes stale while the dialog is open** (the stream reports an incident change): a `--color-warning-bg` line appears inside the dialog: "The incident changed while this was open. Close this and refresh the draft." when it changed, or "The incident was merged or closed while this was open. This draft can't be approved — close this and reject it." when it was merged or closed; the `[Approve]` button becomes `aria-disabled`, and focus moves to that line. A 409 `WORK_ORDER_STALE` from the server (if the change lands between click and commit) shows the same line. Cancel then returns to the page, where the stale banner is already showing.

**Reject:**
```
Reject this work order?

Reason (required)
[Duplicate of incident 9c3…                        ]  27 / 500

The incident stays open, and you can draft a new order later. *(Build note: when the draft is stale because the incident was closed this line reads "The incident stays closed. Reopen it to draft a new order.", and when it was merged "The incident was merged into another. Draft a new order from that one.")*
                                   [Cancel]  [Reject work order]
```
Empty reason: GOV.UK error summary "Give a reason for rejecting" linked to the field. The confirming button uses `--color-emergency` background with `--color-on-emergency` text (6.6:1, already checked in the tokens file) — a destructive action, so it's not styled as the primary teal.

### Banners (above the title, in this order)

| Banner | Look | Text | Action |
|---|---|---|---|
| 911 notice | as on the incident page | | `[Call 911]` |
| Stale: incident changed | `--color-warning-bg`, `[RefreshCw]` | "This draft is out of date. Since 14:12: 3 reports → 4 reports." followed by each fact that differs, comma-separated: "priority 82 → 90", "hazards now include Live wire", "location moved 40 m". If nothing it can name differs (for example a split and a merge that cancel out), it reads "The incident changed since 14:12." Then "Refresh it before approving. Fields you edited are kept." | `[Refresh draft]` secondary |
| Stale: incident merged | `--color-warning-bg`, `[GitMerge]` | "This incident was merged into incident 77d…. Reject this draft and draft one from the merged incident." | `[Go to merged incident]` link, `[Reject…]` |
| Stale: incident closed | `--color-warning-bg`, `[CircleSlash]` | "The incident is closed. Reject this draft, or reopen the incident to keep it." | `[Go to incident]` link |
| Conflict | `--color-warning-bg`, `[RefreshCw]` | "Someone else changed this work order. Reloading replaces what you typed with their version." | `[Copy my changes]` (copies your changed fields as labelled plain text to the clipboard, toast "Copied") and `[Reload]` secondary |

- All are `role="status"`; the stale banner appears without a reload when the stream reports the incident changed.
- **After Refresh draft:** a toast "Draft refreshed — updated: description, hazards, priority. Kept your edits to: location note.", the banner goes away, and focus moves to the page `h1` (`tabindex="-1"`) so it isn't lost with the banner. The same happens after **Reload** on a conflict.

### Decided (read-only) view (`ApprovedSummary`)
```
┌──────────────────────────────────────────────────────────────┐
│ [CircleCheck] Approved by Sam at 14:20                       │ ← --color-success-bg, --color-success
│ This order is final. To change the job, reopen or split the  │
│ incident and draft again.                                    │
└──────────────────────────────────────────────────────────────┘
```
Rejected: `--color-surface-sunken`, `[CircleX]` "Rejected by Sam at 14:18: "Duplicate of incident 9c3…"". Every field shows as plain text (not disabled inputs, which are hard to read); lists show as numbered lists; the decision bar is gone. A `[Print]` button is **cut** for v1 (nice-to-have).

### Page states

| State | What the dispatcher sees |
|---|---|
| Loading | Skeleton title, skeleton facts panel (badge block and four text bars), five skeleton fields; `aria-busy`. |
| Draft | As drawn. |
| Unsaved changes | Rules and "Not saved yet" on changed fields; Save enabled; Approve disabled with the reason. |
| Stale (3 kinds) | The matching banner; Approve disabled with the reason. |
| Approved / rejected | The decided view. |
| Not found (404) | "This work order doesn't exist." with `[Back to map]` primary. |
| Error | The API's message in a `--color-danger-bg` box with `[Retry]`; typed edits are kept. |
| Action error | Approve or reject failing with 409 `WORK_ORDER_STALE` turns into the stale banner; `WORK_ORDER_NOT_DRAFT` refetches and shows the decided view with a toast "This order was already decided by Sam." |
| Template fallback | The template source badge; nothing else changes. |
| Session expired | The shared `RequireSession` flow; unsaved text is lost only after the leave dialog is answered. |

---

## Responsive

| Width | Layout |
|---|---|
| 1440 px | As drawn: form flexible, facts `--panel-width` and sticky; content capped at `--page-max`. |
| `--bp-wide` (1100)–1439 px | The same two columns. |
| 768–1099 px | One column: banners, title, facts panel (two-column grid inside it: badge/type/hazards | reasons/location), form, decision bar sticky at the bottom of the screen. |
| 375 px | One column: banners, title, facts as a collapsed accordion "From the incident (82 High · Fallen tree)" (still first in the DOM, so the summary line carries the live report count), form, decision bar fixed to the bottom with `[Save]` and `[Approve]` as equal-width buttons and `[Reject…]` as a full-width ghost row under them (kept visible, not in a menu; the extra row keeps it away from the thumb's Approve tap). The reason line is folded into the bar as one `--text-sm` line above the buttons. **While any text input has focus, the bar becomes static at the end of the form** (so it never covers the field or crowds the on-screen keyboard) and returns to fixed on blur. Page bottom padding matches the bar. |
| 320 px | As 375; the list editor's three buttons wrap under the item text. |

**Change from the spec:** the spec hides Reject in an overflow menu on mobile. A separate row does the same job (prevents mis-taps) without an icon-only menu, which the design config rules out.

---

## Motion plan

| Element | Animation | Trigger | Duration | Easing |
|---|---|---|---|---|
| Slot drafting spinner | Rotate | Drafting | 1 s loop | linear |
| Stale banner | Fade and slide `--motion-slide` down | Appears (stream or 409) | `--duration-base` | ease-out |
| Unsaved rule | Fade in | First change to a field | `--duration-fast` | ease-out |
| List item | Fade and slide `--motion-slide` | Add, remove, move | `--duration-fast` | ease-out |
| Dialog | Fade and scale `--motion-scale-from` → 1 | Open | `--duration-base` | ease-out |
| Decided view | Cross-fade from the form | Approve or reject succeeds | `--duration-base` | ease-out |
| Skeleton | Pulse | Loading | `--duration-pulse` loop | ease-in-out |

Under `prefers-reduced-motion: reduce` all are instant; the spinner is replaced by the static text "Drafting…".

---

## Accessibility checklist

- [x] Contrast from the tokens file: warning text 6.5:1 on warning-bg, success 5.8:1, white on `--color-emergency` (the reject button) 6.6:1, secondary 8.0:1 on surface.
- [x] Every input has a visible label; counters are announced politely only within 50 characters of a limit.
- [x] The list editor works fully by keyboard; every button names its item; focus stays on the moved item after ↑/↓, and moves to the next item (or the Add input) after Remove.
- [x] The reason Approve is disabled is linked with `aria-describedby`; the button is `aria-disabled` (focusable) rather than `disabled`, so keyboard and screen-reader users can reach it and hear the reason.
- [x] Dialogs trap focus, close on Esc, return focus, and use GOV.UK error summaries.
- [x] Banners `role="status"`, toasts in the shared `aria-live="polite"` region, the 911 notice `role="alert"` once.
- [x] Nothing by colour alone: source badge, edited and unsaved markers, stale and decided states all use words and icons.
- [x] Tab order: banners, title, facts panel, form fields top to bottom, decision bar, at every width. The facts panel is the first stop after the title; on one column it's above the form, and at wide widths it sits on the right. It is only one stop (its scroll region plus two links), so the jump from the right column back to the form is short and deliberate: the comparison comes before the fields.
- [x] Touch targets at least `--tap-min`; the mobile decision bar buttons are `--control-lg`.
- [x] Reduced motion respected.

---

## Self-check

1. **Real app?** A working approval screen: the facts beside the form, an honest source label, a stale banner that says exactly what changed ("3 reports → 4 reports"), and a decision bar that explains itself. No decoration.
2. **Hierarchy:** the order title, then the form; the facts panel is quieter; the one primary is Approve.
3. **Accent:** teal on Approve, links and focus; amber only for "AI-drafted" and stale; red only for Reject and the 911 notice.
4. **Whitespace:** `--space-8` between fields, `--space-6` panel padding.
5. **Copy:** "Approving marks this order as approved for dispatch. This demo doesn't contact any crew.", "Kept your version — check it still matches."
6. **Personality:** calm civic form, GOV.UK error summaries, plain words.
7. **States:** every slot state, loading, draft, unsaved, three stale kinds, conflict, decided (both), 404, error, action errors, template fallback, session expiry.

---

## Spec and contract changes this design needs

1. **Ollama is cut (D12):** the description comes from Gemini or the template only. Drafting should also fall back to the template at once when extraction is paused for the daily budget, so drafting never spends the last of the quota needed for reports.
2. **Approve is `aria-disabled`, not `disabled`**, so the reason can be reached (the spec says "disabled (with the reason shown)").
3. **Reject on mobile** is a separate full-width row, not an overflow menu (design config: no icon-only menus).
4. **The static map in the facts panel is cut** in favour of `[Open in map]`; the print view stays a nice-to-have.
5. **The draft endpoint's response needs `drafted_at`** (time of drafting or last refresh) for "From the incident · at 14:12" and the stale banner's "since 14:12". `updated_at` changes on every save, so it can't stand in.
6. **The read endpoint's incident summary needs `report_count` at drafting time and now**, to write "3 reports → 4 reports". Saving the drafted report count on the order (`incident_report_count`) is the simplest way.
7. **Incident page slot copy** depends on `work_order` in the incident detail payload carrying `status`, `is_stale`, `decided_by`, `decided_at`, `rejection_reason` and `description_source`, not only `id`, `status` and `is_stale`.

8. **The read endpoint needs the drafted copy of the facts** (`priority`, `hazards`, `location`, report count) and the current ones, so the stale banner can list what differs. The order already stores the drafted copy; the current values come from the incident summary.

---

## Changes from revision 1 (Design Gate round 1)

1. One DOM order at every width: facts panel before the form, placed right by grid at wide widths.
2. The approve dialog handles a draft going stale while open (in-dialog warning, `aria-disabled` confirm, focus to the warning); a server 409 shows the same.
3. Refresh draft is `aria-disabled` while there are unsaved changes ("Save your changes before refreshing.").
4. Fields kept after a refresh are marked "Kept your version — check it still matches" and block Approve until checked.
5. The approve dialog shows what the draft is based on and whether the description is AI-drafted and unedited.
6. The stale banner lists each changed fact, with a generic fallback.
7. Honest copy: "approved for dispatch; this demo doesn't contact any crew"; the button is just "Approve".
8. Limits match the API (120 / 2000 / 300 / 1000, 20 items of 120), with counters and list-editor states.
9. Disabled reasons have a fixed priority, one at a time; activating `aria-disabled` Approve moves focus to the reason.
10. Focus goes to the `h1` after Refresh and Reload.
11. The mobile decision bar turns static while an input has focus.
12. Reject uses the already-checked `--color-emergency` pair; slot copy drops "by the system"; the sticky facts panel has a max height and labelled scroll; the conflict banner offers "Copy my changes" and says honestly that Reload replaces typed text.
13. Uses the shared tokens added in the incident page's round 2 (`--page-max`, `--dialog-max`, `--motion-slide`, `--motion-scale-from`) and `--panel-width` for the facts column.
14. Round 2 fixes: the Approve reason and the dialog's stale line depend on the stale kind (merged or closed: "This draft can't be approved. Reject it.", and no Refresh button); the tab-order line is reworded honestly.
