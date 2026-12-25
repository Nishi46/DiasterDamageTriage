# Week 4: finish the story, then ship (D13)

**Created**: 2026-12-24 · **Decided by**: the user (option A)

Week 4 is the last week. It builds the two steps the scope's demo needs and doesn't have yet, then ships:

1. **Feature 7, incident detail** (`plans/incident-detail.md`): the detail page, split, undo, close and reopen, and the photo endpoint. The merge manager's `split` and `undo` already exist (Feature 5), so this is mostly the router, the detail read, close and reopen, and the page. Design: `design/screens/incident-detail.md` (approved).
2. **Feature 8, work orders** (`plans/work-order.md`): the table, the crew rules, the description (Gemini, falling back to the template; Ollama is cut), the six endpoints, the page and the incident page slot. Design: `design/screens/work-order.md` (approved).
3. **Feature 11, ship** (`plans/ship.md`): CI running lint, tests and the replay evals with no secrets; one Render service plus Supabase; the security items carried in `specs/ship.md`; the README results table from `baseline.json`; the demo video.

**Order:** 7, then 8 (it depends on 7's version checks and page slot), then 11. CI (part of 11) can start alongside 7, because it only needs what's on main.

**Cut (D13):** the rest of Features 2–4 (filters beyond the existing ones, the report status page, the mobile dispatcher layout, the map's remaining polish). The 5-second refresh plus the live stream, the desktop layout and the current filters are enough for the demo. Features 2–4 are then marked done at their current scope.

**Also cut inside Features 7 and 8**, already recorded in their designs: "Move to incident…", undoing an undo, removing merge blocks, the map snippet, the work order list page, the print view and the static map.

**Runs alongside, owned by the user:** labelling the eval dataset, two recording days, `make evals-run`, `make evals-tune`, the baseline, the D11 cap decision, and the real 500-report `make storm`. The README's numbers come from these; if they aren't ready, the README says so rather than showing targets as results.

**Honest size:** about 30 hours of build against a 15-hour week. If it runs long, the order of what goes is: the demo video's polish (a plain screen recording is fine), then Feature 8's refresh highlighting, then the hosted demo (the laptop demo plus CI still stand), never the evals or CI.

## Scope cut (D14, 2026-12-24)

The three plans came to about 58–61 hours. The user chose to **cut the hosted demo**: week 4 builds Features 7 and 8 in full (minus the small cuts at the top of each plan), and from Feature 11 only CI, the README generated from `baseline.json`, and the demo script. The security hardening, Render and Supabase, and the replay and reset buttons are deferred; `plans/ship.md` keeps them as written. Estimate: about 33–35 hours, so week 4 runs about two and a half weeks at 15 hours a week.

**Build order:** Feature 7 and CI in parallel, then Feature 8, then the README and the demo script.
