# Demo video script

About 2 minutes. Recorded on the laptop stack, with a real phone reaching the Vite dev server through a Cloudflare quick tunnel. There is no hosted demo (D14), and voice notes are cut (D12), so the second report is typed.

Every quoted label below is the exact text on screen. Narration lines are in **bold**. Say them as written.

## Running order

| Time | Screen | What happens |
|---|---|---|
| 0:00–0:10 | Title, then the dispatcher map | The problem, in one sentence |
| 0:10–0:30 | Phone, `/report` | Photo of a fallen tree, location, send, confirmation |
| 0:30–0:40 | Laptop map | The pin appears live, with its uncertainty circle and a priority score |
| 0:40–1:00 | Phone, about 40 m away | A typed report about the same tree |
| 1:00–1:20 | Incident page | Two reports, why they merged, the higher priority and its reasons, then undo and split |
| 1:20–1:35 | Work order | Draft, edit one field, save, approve |
| 1:35–1:55 | Terminal | `make storm` with a worker killed mid-run, ending on "0 lost" |
| 1:55–2:00 | README | The results table as it stands |

## Setup checklist

Do this about 30 minutes before recording.

### Before the day

- [ ] **The photo.** Take a photo of a fallen tree (or a large fallen branch) somewhere inside Pleasanton. You'll send it from the same spot, so the GPS matches. Pick a spot at least 300 m from downtown Main Street: `make seed` puts three incidents there, and a fallen tree within 150 m of the seeded tree would merge into it.
- [ ] **The second spot.** Note a place about 40 m from the first, in sight of the same tree. Stay within 150 m (`MERGE_MAX_DISTANCE_M`).
- [ ] **For the storm segment.** It needs the labelled dataset and the recorded replay cache. Check with `make evals-validate CACHE=1`. If that fails, the storm can't run: skip the segment and cut the video to 1:40.
- [ ] **For the README shot.** Pull the latest README. Its results table is generated from `evals/results/baseline.json`.

### `.env`

Check these values with the file closed on camera. Never open `.env`, `docker compose config` or a terminal that prints the environment while recording, because the key is in there.

- [ ] `GEMINI_API_KEY` is set (a free key from Google AI Studio).
- [ ] `EXTRACTION_MODE=live`
- [ ] `DISPATCHER_PASSWORD` and `SESSION_SECRET` are set. The dev values in `.env.example` are `dispatch-dev` and a 44-character secret.
- [ ] `COOKIE_SECURE=false`. The dispatcher screen is opened on the laptop over plain `http://localhost`, and a secure cookie would not be sent there. The phone only uses `/report`, which needs no login.
- [ ] `WORK_ORDER_USE_LLM=true`, so the work order description is written by Gemini when there is budget, and by the template otherwise.
- [ ] `INTAKE_PASSCODE` and `SIMULATOR_TOKEN` are empty. Leave them alone.

### A fresh, quiet map

From the repo root:

```sh
make reset          # deletes the database and media volumes; type "yes"
make up             # db, api and the extraction worker (the api also migrates on start)
make migrate        # harmless if the api already did it
make seed           # 3 sample incidents downtown, so the map isn't empty
```

Then, in two more terminals:

```sh
cd frontend && npm run dev                        # http://localhost:5174
cloudflared tunnel --url http://localhost:5174    # prints an https://….trycloudflare.com address
```

- [ ] On the laptop, open `http://localhost:5174/dispatch`. The sign-in page is "Dispatcher sign-in". Fill "Your name" with `Demo dispatcher` (it is shown on approved work orders), fill "Password", and choose "Sign in". Do this before recording so no password is typed on camera.
- [ ] Zoom the map to your photo spot, to street level. Uncertainty circles only show from zoom 14.
- [ ] On the phone, open the tunnel address plus `/report`. Allow location when asked. Close other tabs.
- [ ] Phone: Do Not Disturb on, brightness up. Laptop: notifications off, one browser window, bookmarks bar hidden.

### Gemini allowance for one take

Each report costs 2 or 3 Gemini calls (one extraction, a second only if the first answer fails the schema, and one embedding). The work order description costs 1. **One take uses 5 to 7 calls.** A rehearsal plus two takes uses about 21, well inside `GEMINI_DAILY_REQUEST_BUDGET=200`. The storm and the README use none.

The app's count lives in the database, so `make reset` sets it back to 0, but Google's own count does not reset. Check the usage page in AI Studio before recording, especially on a day you ran `make evals-record`. To see what a take used, after a fresh reset:

```sh
docker compose exec db psql -U triage -d triage -c "select (select coalesce(sum(gemini_calls), 0) from report_extractions) + (select coalesce(sum(gemini_calls), 0) from work_order_llm_calls) as calls"
```

### Rehearse once

Run steps 2 to 6 once without recording. Two things can go wrong, and you want to find them now:

- The model may not mark the road as blocked. The narration below has a line for each case.
- The two reports may not merge (the similarity of their summaries is below `MERGE_MIN_SIMILARITY`). If so, send the second report with a photo of the same tree too.

Then reset the map again (the four commands above). The dev server and the tunnel can stay up.

## The script

### 1. Title and map (0:00–0:10)

**Screen:** a title card ("Disaster damage triage: a prototype, made-up reports"), then the laptop on the dispatcher map.

**Narration:** **"After a storm, duplicate and vague reports hide what needs a crew first. This prototype sorts them."**

### 2. A phone report (0:10–0:30)

**Screen:** the phone, standing at the first spot, on "Report storm damage".

1. Tap "Add a photo" and pick the fallen-tree photo. The caption reads "Photo added".
2. Leave "What's damaged? (optional)" empty.
3. Under "Where is it?", tap "Use my location". Wait for "Location added · ±… m".
4. Tap "Send report".
5. The phone shows "We got your report", then "Checking your report…", then "Logged as: Fallen tree".

**Narration:** **"A resident sends a photo and their location. No typing needed."** Then, as "Logged as" appears: **"A model reads the photo and says what the damage is."**

### 3. The pin appears (0:30–0:40)

**Screen:** the laptop map. The new pin appears on its own, with its uncertainty circle and a priority badge (a number and "High", "Medium" or "Low"). Click its row in the list to open the preview, and hold on "Why it ranks here".

**Narration:** **"It lands on the dispatcher's map live, with a circle for how sure the location is, and a score with its reasons."**

### 4. A second report, 40 m away (0:40–1:00)

**Screen:** the phone, now at the second spot. Tap "Report something else".

1. In "What's damaged? (optional)", type: `Same tree, it's blocking the whole road`
2. Tap "Use my location". Wait for "Location added".
3. Tap "Send report". Wait for "Logged as: Fallen tree".
4. Cut to the laptop. The list still shows one tree incident, now with 2 reports, and its score is higher.

**Narration:** **"A neighbour reports the same tree from forty metres away. It isn't a new pin. It joins the first report, and the score goes up."**

### 5. The incident page: why merged, undo and split (1:00–1:20)

**Screen:** in the preview, click "Open incident".

1. Show "Reports (2)". Report 2's card reads "Joined because: … m from report 1 · …% similar · … min after it". Hold on that line.
2. Show "Why it ranks here".
3. Click "Undo this merge (…)" on report 2. The dialog reads "Undo the merge from …?". Click "Cancel".
4. Tick report 2's checkbox. The bar reads "1 of 2 reports selected". Click "Split into new incident". The dialog reads "Split 1 report into a new incident?". Click "Cancel".

Cancel both dialogs. Confirming either one splits the reports apart for good: the merger is then blocked from joining them again, and the work order step needs the merged incident.

**Narration:** **"Here's why they merged: the distance, how similar the reports are, and the time between them."** Then:

- If "Road is blocked" is in the reasons: **"The second report said the road is blocked, and that's a rule, not a guess."**
- If it isn't: **"Two reports of the same thing count for more. Each reason is a rule, not a guess."**

Then, over the two dialogs: **"If the merge is wrong, one click undoes it, or splits reports out. Nothing is lost."**

### 6. The work order (1:20–1:35)

**Screen:** the incident page.

1. Click "Draft work order". The work order page opens. Note the badge by "Description": either "AI-drafted — check before approving" or "Template — AI drafting unavailable".
2. In "Notes for the crew (optional)", type: `Cones at both ends of the block.`
3. Click "Save changes". The toast reads "Changes saved".
4. Click "Approve". The dialog reads "Approve this work order?". Click "Approve". The toast reads "Work order approved".

**Narration:** **"The system drafts a work order. The dispatcher checks it, edits it, and approves it. Nothing goes to a crew until a person says so."**

### 7. The storm (1:35–1:55)

**Screen:** a terminal, large font, in the repo root. Record at normal speed and speed it up in the editor; it takes a few minutes in real time.

```sh
make storm REPORTS=300 DURATION=2m
```

This is the Makefile's storm with a smaller run: replay mode with saved model answers and no API key, so it makes no Gemini calls, and it kills worker 1 at 40% of the sends and restarts it 10 s later. It starts its own api and workers on a separate database (`triage_storm_eval`), so the dispatcher map doesn't change; film the terminal. End on the summary:

```
Storm …: PASSED
  [ok] accepted = stored
  [ok] 0 lost
  [ok] 0 duplicates
  [ok] 0 failed
  [ok] cap never fired
  [ok] chaos kill-worker: …
```

Hold on the "[ok] 0 lost" line.

**Narration:** **"Now a replayed storm: three hundred reports, using saved model answers. Partway through, we kill a worker."** Then, on the summary: **"Every report is accepted and stored. Zero lost, zero duplicates."**

Say the second line only if the run printed "PASSED" and "[ok] 0 lost". If any line says "FAIL", don't use the take: that's a bug to fix, not a scene to narrate.

The run writes a results file under `evals/results/`. Delete it after recording unless you mean to commit it.

### 8. README results (1:55–2:00)

**Screen:** the README on GitHub, scrolled to the results table.

**Narration**, depending on what the table shows:

- If the rows have numbers: **"These are the measured results, on made-up reports, with their date."** Don't read out any number that isn't in the table.
- If rows read "not measured": **"Where a number isn't measured yet, the README says so."**

Never read a target as a result.

## Fallbacks

- **The tunnel fails** (no address, or the phone can't load it). Record the laptop browser in a phone-sized window instead: open `http://localhost:5174/report` in a second window, open DevTools, turn on the device toolbar and choose a phone such as 390 × 844. Geolocation works on `localhost` without HTTPS. Set the position in DevTools (More tools, Sensors, Location) to the photo spot's latitude and longitude. For the second report, add `0.00036` to the latitude, which is about 40 m north. Narrate the same lines.
- **Gemini hits its limit.** Extraction pauses rather than fails: the phone stays on "Checking your report…" and the incident page shows "Analysing…". Recording in a browser window doesn't help, because it's the same worker and the same key. Stop recording the live part (steps 2 to 6) and retake it after the limit resets. The app's daily budget resets at 00:00 UTC (4 pm in Pleasanton in winter). Check AI Studio for Google's own limit. Steps 7 and 8 use no model calls and can be recorded meanwhile.
- **The reports don't merge.** Reset the map (the four commands under "A fresh, quiet map"), and send the second report with a photo of the same tree as well as the text.
- **The phone's location is rough** ("Your location is rough"). Move the map so the pin sits on the tree; the location line then reads "Pin placed". Say nothing different.

## After recording

- [ ] `make down`, and stop the dev server and the tunnel.
- [ ] Upload the video unlisted and send the link for the README.
