# Week-1 slice: Features 2, 3 and 4, end to end

**Decided**: 2026-12-22 (option A: thin end-to-end slice first)
**Plans**: [report-intake](report-intake.md) · [extraction-worker](extraction-worker.md) · [live-map](live-map.md)
**Contracts**: `_shared-contracts.md` R1–R12 still bind every task, including the deferred ones.

## Goal

A photo taken on a phone in Pleasanton, sent from `/report`, shows up as a pin and a list row on `/dispatch` after the dispatcher signs in. Every task outside that path waits.

This file decides **order only**. It removes nothing from the three plans: each deferred task keeps its number and is built from its plan when its tier comes up. Where this file and a plan disagree about *when* a task is built, this file wins. Where they disagree about *what* the task does, the plan and the contracts win.

## Tiers

| Tier | When | Rule |
|---|---|---|
| **W1** | Now | Needed for the photo-to-pin path, or for correctness that is costly to retrofit (idempotency, the unique extraction index, the auth guard). |
| **W2** | Week 2, alongside merging and ranking | Live behaviour and robustness the demo needs before the storm replay. |
| **Later** | With the feature named | Built when a later feature needs it (F9 evals and replay, F11 ship). |
| **Cut** | Only if time is left after F11 | Polish. The first things dropped. |

## Feature 2: report intake

| Tier | Tasks |
|---|---|
| **W1** backend | 1–9, 11–15, 17–21, 23 |
| **W1** frontend | 25–36, 38–41, 43–45, 48–53, 55–57, 59–61 |
| **W2** | 16, 22, 46 (status endpoint, `/intake/check`, confirmation polling) |
| **Later: F9** | 10 (simulator token; the replay needs it) |
| **Later: F11** | 10 (passcode half), 24 (Supabase storage), 37 (full start-up screen with the "server waking" state), 54 (passcode gate) |
| **Cut** | 42, 58 (save-on-phone and the resume banner), 47 (keyboard and online hooks) |

**W1 simplifications, replaced later:**
- **Confirmation screen (55):** a static "Report sent" with the summary card. The live status line waits for 16 and 46 in W2.
- **Start-up (57):** a plain loading line and a failed state with **Try again**, instead of task 37.
- **Failed send (56):** "Couldn't send" with **Try again**; the report isn't saved on the phone until 42, which is in the cut tier.

## Feature 3: extraction worker

| Tier | Tasks |
|---|---|
| **W1** | 1–4, 6–9, 13, 14, 17, 18, 20–24, 26–28, 30, 31, 33 |
| **W2** | 5, 15 (`system_flags` and the pause), 10 (Ollama), 11, 12 (budget guard and model router), 16, 25 (defer, heartbeat and lease keeper), 29 (LangSmith tracing) |
| **Later: F9** | 19 (JSONL replay cache; must land before the first eval run or storm replay) |
| **Cut** | 32 (real-model smoke script) |

**W1 simplifications, replaced later:**
- **One provider:** task 13 calls the Gemini adapter (9) directly. The router (12), Ollama (10) and the budget guard (11) come in W2, **before** the hosted demo or any replay.
- **No heartbeat:** the handler (26) runs without `LeaseKeeper`. A single Gemini call fits inside the 60 s lease; W2 adds 16 and 25 before anything slow runs.
- **Migrations:** W1 adds only **0005**. 0006 (`system_flags`) comes with task 5 in W2, and Feature 4's 0007 follows it, so the chain stays 0004 → 0005 → 0006 → 0007.

## Feature 4: live map

| Tier | Tasks |
|---|---|
| **W1** backend | 1, 2, 4–6, 8–10, 12–16 (task 3 is dropped: login reuses Feature 2's `RateLimiter`, per R12) |
| **W1** frontend | 27–29, 35–41, 45–49, 55, 56 |
| **W2** | 7, 11, 17–23, 18b, 30–34, 42–44, 51–54, 57, 59 (migration 0007, counts, the stream, held updates, filters, summary line, header, menu, announcer, mobile layout, `seed_load`) |
| **Later: F11** | 26 (serving the built frontend from FastAPI), 60 (docs) |
| **Cut** | in the plan's order: 61 (queue panel), 24, 25 (failed list), 62 (docked card), 50 (legend memory), 63 (`/` shortcut), 64 (animation polish) |
| **With F7** | 58 (merged-away card) |

**W1 simplifications, replaced later:**
- **No stream yet:** `useIncidentData` (45) refetches every 5 s with `refetchInterval`. W2 replaces this with the stream (17–23, 30, 31) and deletes the interval.
- **No held updates:** the list re-renders on each refetch. Held updates and the anchored apply (42) are **not** cuttable; they arrive in W2 before the storm replay.
- **List states (41):** first load, populated, empty and error only.
- **Preview card (55):** floating only, at every width, until the sheet (W2) and the docked card (cut tier).
- **Unranked everywhere:** priority is NULL until Feature 6 (R12), so W1 shows every incident as "Not ranked yet" with the dotted pin. That is the designed state, not a bug.

## Added to week 2 from the week-1 phone test (2026-12-23)

- **Low-confidence placement (D9):** below `EXTRACTION_MIN_CONFIDENCE` (default 0.4), place the report as unclassified. Tests: 0.1 is unclassified, 0.4 and up keep the type, the extraction row is unchanged.
- **Don't retry a rejected key:** a Gemini 401/403 can't succeed on retry, yet it is retried 5 times and spends free quota. Treat it like a settings error: fail the job at once and log loudly, or pause extraction with a reason the banner can show.
- **Re-record the Gemini fixtures** from real `gemini-3.5-flash-lite` responses; the current ones are hand-written and name `gemini-2.5-flash`.

## Build order inside W1

1. **In parallel:** F2 shared frontend foundations (25–38) · F2 backend (1–23) · F3 extraction core (1–4, 6–9, 13) · F4 auth and read API (1–16).
2. **Then:** F3 persistence and worker (14–31) once F2's `MediaStore` (task 8) exists · F2 form (39–57) · F4 frontend (27–56) once F2's router, tokens and client exist.
3. **Checkpoint:** F2 task 61, manual QA on a real phone through the Cloudflare tunnel: send a photo, sign in at `/dispatch`, see the pin within about 10 s.

## Rough size

Mapped against the plans' own task sizes, W1 is about **20–25 hours** of build work, more than the 15–20 hours first guessed. Expect it to spill a few hours into week 2. If week 1 runs long, move F4's preview card (55) and F2's location map (51) to W2 before touching anything else: GPS alone still gets a pin on the map.
