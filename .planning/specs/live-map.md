# Spec: live-map

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 4)

---

## Problem

After a storm, the dispatcher can't see what needs a crew first: reports arrive as a stream of separate messages with no shared picture. They need one screen that shows every open incident where it is, how sure we are of its location, and which ones matter most. The screen must update on its own as reports arrive, including during a 500-report storm.

## Goal

A dispatcher logs in with the shared password and opens `/dispatch`. They see:
- every open incident as a pin with an uncertainty circle;
- a ranked list next to the map;
- filters;
- a count of waiting and failed reports.

New or changed incidents appear within **3 seconds** of the worker committing them, without reloading the page. During a 500-report storm replay, the page stays responsive: the browser main thread never freezes for more than 200 ms, and the list refreshes at most once a second. Week-1 checkpoint: a phone photo submitted through `/report` shows up as a pin.

## User Stories

- As the **dispatcher**, I log in once with the shared password and my display name, so later approvals are recorded against my name.
- As the **dispatcher**, I see open incidents on a map with circles showing how uncertain each location is, so I know whether a pin is exact or roughly placed.
- As the **dispatcher**, I see incidents ranked by priority, with the top reasons shown, so I know which to send a crew to first.
- As the **dispatcher**, I filter by damage type, status and minimum priority, so I can focus, for example on only downed lines.
- As the **dispatcher**, I see how many reports are still waiting or have failed processing, so I know nothing has silently disappeared.
- As the **dispatcher** on a tablet or phone, I can still use the list and map in a stacked layout.

## Requirements

### Must have
1. **Dispatcher login.**
   - `POST /api/v1/auth/login` takes `password` and `display_name`. It sets a signed, HTTP-only session cookie that lasts 12 hours (setting `SESSION_TTL_H`).
   - `POST /api/v1/auth/logout` and `GET /api/v1/auth/me`.
   - The password check is constant-time. Login attempts are limited to 5 per minute per IP (`LOGIN_RATE_LIMIT_PER_MIN`).
   - Every dispatcher endpoint, including the stream, returns 401 without a valid session.
2. **Same-origin serving.** In development, Vite proxies `/api` to FastAPI. When hosted, FastAPI serves the built frontend. Because the page and the API share an origin, the cookie and `EventSource` work without CORS setup.
3. **`POST /api/v1/incidents/list`** returns the ranked, paginated incidents for the side panel.
4. **`POST /api/v1/incidents/map`** returns the matching incidents in a minimal form for the map, without pagination and capped at `MAP_MAX_INCIDENTS` (default 2000).
5. **`GET /api/v1/stream`** is the SSE stream. One shared background poller in the API process reads `incident_events` after a (`created_at`, `id`) cursor every `STREAM_POLL_INTERVAL_S` (default 1 s). It groups the IDs from each read so each incident is sent at most once per read, and sends one `incident.updated` per incident to every subscriber.
   - `queue.stats` is sent every 5 s when the counts have changed, and immediately when a client connects.
   - A heartbeat comment `: ping` goes out every 15 s, and `retry: 3000` is set.
6. **The `/dispatch` screen:**
   - A MapLibre map on OpenFreeMap tiles, centered on `TOWN_CENTER` and fitted to `TOWN_BBOX`.
   - Pins clustered when zoomed out. Uncertainty circles appear when zoomed in to level 14 or more.
   - Pins colored by priority band, but always also labelled with the priority number. Color is never the only signal.
   - The ranked list sits beside the map on wide screens and is stacked on narrow ones.
   - Filters, the queue status badge, and a "live" connection indicator.
7. **Priority bands** (shown in the frontend only; the stored value is the 0–100 integer): High ≥ 70, Medium 40–69, Low < 40. The band text ("High") always appears next to the color.
8. **Keeping up during a storm.**
   - The client collects `incident.updated` IDs and refreshes both queries **at most once per second** (`REFRESH_DEBOUNCE_MS = 1000`).
   - The map data source is updated with `setData` and is never rebuilt.
   - Uncertainty circles are computed on the client only for incidents in view at zoom ≥ 14.
9. **Reconnecting.** On every (re)connection the client refetches both queries, then applies events from that point on. The server doesn't replay missed events; refetching covers the gap.
10. **Selecting.** Clicking a pin or list row highlights both and shows a small preview card. "Open" goes to `/dispatch/incident?id=` (Feature 7).

### Nice to have
- Pressing `/` focuses the filters; `j`/`k` move through the list.
- The queue badge opens a small panel listing the 20 most recent failed jobs, with their `last_error`.
- The filters are saved in the URL query string, so a link reproduces the view.
- A separate layer showing individual report points under the incident circles.

### Out of scope
- The incident detail screen, split and undo (Feature 7).
- Work orders (Feature 8).
- Calculating priority (Feature 6). This feature only displays `priority` and `priority_reasons`.
- Individual dispatcher accounts, roles and password reset.
- Crew routing and the positions of crews.
- Offline mode for the dispatcher.

---

## Data Model

No new tables. This feature reads `incidents`, `incident_events`, `incident_reports`, `report_extractions` and `queue_jobs` as defined in `foundation-and-data-model.md`.

New index, in this feature's migration, for the stream poller's cursor:
- `idx_incident_events_created_at_id` on (`created_at`, `id`)

`people_in_danger` (shown as an icon in the list) is worked out at query time: it's true if any active report's current extraction has `raw_output->>'people_in_danger' = 'true'`. It's not cached on `incidents`.

Session data lives in the signed cookie (`display_name`, `issued_at`). It is not stored in the database.

---

## API Changes

All of these are under `/api/v1`, use snake_case JSON, and use the error format from `_shared-contracts.md`.

### `POST /api/v1/auth/login`
```json
// request
{ "password": "…", "display_name": "Sam" }
// 200 — sets cookie `dispatch_session` (HttpOnly; SameSite=Lax; Secure when hosted)
{ "display_name": "Sam", "expires_at": "2026-12-23T06:00:00Z" }
// 401
{ "error": { "code": "INVALID_PASSWORD", "message": "That password isn't right.", "status": 401, "details": [] } }
// 429
{ "error": { "code": "RATE_LIMITED", "message": "Too many attempts. Try again in a minute.", "status": 429, "details": [] } }
```
`display_name` is required, 1–40 characters after trimming. It identifies who approved a work order; it is not a security check.

### `POST /api/v1/auth/logout` → `204`. Clears the cookie.
### `GET /api/v1/auth/me` → `200 { "display_name": "Sam", "expires_at": "…" }` or `401`.

### `POST /api/v1/incidents/list`
```json
// request
{
  "filter": {
    "damage_types": ["fallen_tree", "downed_line"],   // optional; empty or missing means all
    "statuses": ["open"],                             // default ["open"]
    "min_priority": 40                                // optional, 0–100
  },
  "sort": { "priority": "desc" },                     // one of priority | updated_at | created_at; default priority desc, then updated_at desc
  "offset": 0,
  "limit": 50
}
// 200
{
  "items": [
    {
      "id": "6f1…",
      "status": "open",
      "damage_type": "fallen_tree",
      "priority": 82,
      "priority_band": "high",
      "priority_reasons": [
        { "code": "ROAD_BLOCKED", "label": "Road is blocked", "points": 30 },
        { "code": "MULTIPLE_REPORTS", "label": "3 reports", "points": 15 }
      ],
      "summary": "Large oak across both lanes of Maple St near the school.",
      "centroid": { "lat": 37.6624, "lon": -121.8747 },
      "radius_m": 35.0,
      "report_count": 3,
      "people_in_danger": false,
      "version": 4,
      "created_at": "2026-12-22T14:02:11Z",
      "updated_at": "2026-12-22T14:09:40Z"
    }
  ],
  "total": 37,
  "offset": 0,
  "limit": 50,
  "has_more": false
}
```
- `priority_reasons` is the full list (the row shows the first one; the preview card shows all with their points). See *Design Gate alignment* for `priority_capped`, `location_source` and `counts`.
- `summary` is the `summary` from the current extraction of the incident's most recent report.
- `version` is the incident's version number, which Feature 7 adds to the schema.
- Validation: `limit` must be 1–200, `offset` must be 0 or more, and unknown enum values return 422 `VALIDATION_ERROR`.

### `POST /api/v1/incidents/map`
```json
// request — same filter as /list, no paging
{ "filter": { "statuses": ["open"], "min_priority": 0 } }
// 200
{
  "items": [
    { "id": "6f1…", "lat": 37.6624, "lon": -121.8747, "radius_m": 35.0,
      "priority": 82, "priority_band": "high", "damage_type": "fallen_tree", "report_count": 3 }
  ],
  "truncated": false
}
```
Results are sorted by priority, highest first. If more incidents match than `MAP_MAX_INCIDENTS`, the highest-priority ones are returned and `truncated` is set to `true`. Incidents with no centroid (no location) are left off the map but still appear in `/list`.

### `GET /api/v1/stream` (SSE, `text/event-stream`)
```
retry: 3000

event: queue.stats
data: {"pending": 3, "processing": 1, "done": 120, "failed": 2}

event: incident.updated
id: 2026-12-22T14:09:40.123456Z|9b2…
data: {"incident_id": "6f1…"}

: ping
```
- It requires the session cookie, otherwise it returns 401 and the client shows the login screen.
- Response headers: `Cache-Control: no-cache` and `X-Accel-Buffering: no`, so proxies don't buffer the stream.
- **One poller per API process, shared by every connected dispatcher.** It starts the first time anyone subscribes and runs `SELECT incident_id, created_at, id FROM incident_events WHERE (created_at, id) > (:c, :i) ORDER BY created_at, id LIMIT 1000`. When it first starts, the cursor is set to "now", so it doesn't send the whole history.
- Each subscriber has its own buffer of up to 1000 messages. A subscriber that falls behind (a full buffer) is disconnected; it reconnects and refetches.

---

## Frontend Changes

### Files
| File | Change |
|---|---|
| `frontend/src/api/client.ts` | Shared fetch wrapper (contract): camelCase ↔ snake_case, `credentials: 'same-origin'`, extracts `error.message`. Created here if Feature 2 hasn't made it. |
| `frontend/src/api/auth.ts` | `login`, `logout`, `me` |
| `frontend/src/api/incidents.ts` | `listIncidents`, `mapIncidents` |
| `frontend/src/api/stream.ts` | `openStream(handlers)`: wraps `EventSource`, reports the connection state |
| `frontend/src/types/incident.ts` | Types below |
| `frontend/src/routes/dispatch/LoginPage.tsx` | Password and display-name form |
| `frontend/src/routes/dispatch/RequireSession.tsx` | Guards the `/dispatch/*` routes and sends you to login on a 401 |
| `frontend/src/routes/dispatch/DispatchPage.tsx` | Layout: header (connection indicator, queue badge, user, logout), filters, map, list |
| `frontend/src/components/map/IncidentMap.tsx` | MapLibre map, clustered GeoJSON source, layers |
| `frontend/src/components/map/uncertainty.ts` | Builds circle polygons (`@turf/circle`) for the incidents in view |
| `frontend/src/components/incidents/IncidentList.tsx` | Ranked list, keyboard navigation |
| `frontend/src/components/incidents/IncidentRow.tsx` | One row: band badge, priority number, type icon with label, summary, reasons, count, "may be an emergency" icon |
| `frontend/src/components/incidents/IncidentFilters.tsx` | Type checkboxes (including Unclassified), status select, priority segment (All / Medium and up / High only) |
| `frontend/src/components/incidents/IncidentPreview.tsx` | Preview card for the selected incident |
| `frontend/src/components/QueueBadge.tsx` | "2 failed · 3 waiting" |
| `frontend/src/components/ConnectionIndicator.tsx` | Live / Reconnecting / Offline |
| `frontend/src/hooks/useIncidentStream.ts` | Collects updates and refreshes TanStack Query at most once a second |
| `frontend/src/lib/priority.ts` | `priorityBand(n)`, band labels and colors |

Data fetching uses **TanStack Query**: `['incidents','list',filter,sort,offset]` and `['incidents','map',filter]`, with `placeholderData: prev` so refreshes don't make the screen flash.

### Types
```ts
export type DamageType = 'fallen_tree' | 'flooding' | 'road_damage' | 'downed_line'
export type IncidentStatus = 'open' | 'merged' | 'closed'
export type PriorityBand = 'high' | 'medium' | 'low'
export interface PriorityReason { code: string; label: string; points: number }
export interface IncidentListItem {
  id: string; status: IncidentStatus; damageType: DamageType | null
  priority: number | null; priorityBand: PriorityBand | null; priorityReasons: PriorityReason[]; priorityCapped: boolean; locationSource: LocationSource
  summary: string | null; centroid: { lat: number; lon: number } | null; radiusM: number | null
  reportCount: number; peopleInDanger: boolean; version: number; createdAt: string; updatedAt: string
}
export interface IncidentMapPoint { id: string; lat: number; lon: number; radiusM: number | null
  priority: number | null; priorityBand: PriorityBand | null; damageType: DamageType | null; reportCount: number }
export interface IncidentFilter { damageTypes?: DamageType[]; statuses?: IncidentStatus[]; minPriority?: number }
export interface QueueStats { pending: number; processing: number; done: number; failed: number }
export type StreamState = 'connecting' | 'live' | 'reconnecting' | 'offline'
export interface IncidentCounts { total: number; high: number; medium: number; low: number
  notRanked: number; notRankedHidden: number; mayBeEmergency: number }
export interface IncidentListResponse { items: IncidentListItem[]; counts: IncidentCounts
  total: number; offset: number; limit: number; hasMore: boolean }
// IncidentFilter also gains: damageTypes may include 'unclassified'; includeUnranked?: boolean
```

### Map behavior
- **Base map:** OpenFreeMap "positron", a light style, so the colored pins stand out.
- **Clustering:** one GeoJSON source with `cluster: true`, `clusterMaxZoom: 14` and `clusterRadius: 50`. Each cluster bubble shows its count and the highest priority band inside it, using a `clusterProperties` max.
- **Pins:** images added with `map.addImage`, one silhouette per band: a square for High, a diamond for Medium, a circle for Low, and a white circle with a dotted grey border for Not ranked ("…"). The fill follows the band, the number is drawn inside, and every pin has a 1 px dark outer stroke. MapLibre circle layers can't draw dashed outlines, which is why shapes replace the original outline styles.
- **Uncertainty circles:** at zoom ≥ 14, a fill layer at 15% opacity plus an outline layer. They are recalculated when the map stops moving (`moveend`) and when data changes.
- **Selection:** the selected pin gets a thick outline, and the matching list row scrolls into view.
- **Map failure:** if the tiles fail to load (OpenFreeMap has no uptime guarantee), the pins still draw on a blank background and a notice reads "Map tiles unavailable — locations still shown."

### Layout
| Width | Layout |
|---|---|
| 320–767 px | Compact header with a menu; a sticky bar with "Filters (n)" (opens a drawer) and the summary line; map 45vh on top; list below with "Show more". The preview card is a bottom sheet. |
| 768–1099 px | Full header; a collapsed filters line with a popover; map 55vh; list below. The card is a bottom sheet. |
| 1100–1279 px | Left column (420 px: collapsed filters, summary, list); the map fills the rest. The card docks across the bottom of the map. |
| ≥ 1280 px | Same two columns; the card floats over the map. |

### States
| State | What shows |
|---|---|
| Loading (first load) | Skeleton list rows, and the map with a "Loading incidents…" overlay. After 5 s, "Waking the server — this can take up to a minute" (Render free tier). |
| Empty (no incidents) | List: "No open incidents. New reports will appear here automatically." with a link to `/report` for the demo. Map: the town with no pins. |
| Empty (filters exclude everything) | "No incidents match these filters." plus a "Clear filters" button. |
| Error (list or map request) | Inline error with the API's `error.message` and a "Retry" button. The last data shown stays on screen. |
| Stream disconnected | The indicator shows "Reconnecting…" (amber dot with text). After 3 failed tries it shows "Offline — data may be stale" with a "Reconnect" button. |
| Success (an update arrives) | Only meaningful changes (new, band change, or a move of 3+ places) get a 1 s highlight and an "Updated" tag with the change in words; more than 5 at once collapse into one message. While the list is held, rows freeze and a sticky pill waits (see *Design Gate alignment*). New incidents are announced politely, at most once every 5 s. |
| Login error | Shows "That password isn't right." under the field and keeps the display name filled in. On a 429, the button is disabled for 60 s with a countdown. |

### Accessibility
- **The list** is a `role="listbox"` and each row is a `role="option"` with `aria-selected`. Arrow keys and `j`/`k` move, `Enter` opens the incident, and `Space` selects it and centers the map. The visual order matches the tab order: header → filters → list → map.
- **Every row's accessible name** includes the priority band and number, the damage type label, the summary and the report count. For example: "High priority 82, fallen tree, 3 reports, road is blocked".
- **Color is never the only signal:** band text plus the number, a pin silhouette per band (square, diamond, circle, dotted circle), and a type icon plus text label.
- **The map container** has `aria-label="Incident map"`. Every pin can also be reached from the list, so the map is never the only way to an incident.
- **Contrast** is at least 4.5:1 for text on band badges. Touch targets are at least 44×44 px at 375 px. Focus rings are visible.

---

## Edge Cases

1. **The storm replay pushes 500 reports in about a minute.** The server sends each incident at most once per poll. The client refreshes at most once a second, and the map uses `setData`, so there are about 60 refreshes rather than 500 or more.
2. **The stream drops** (Render restart, wifi change, Cloudflare idle timeout). `EventSource` reconnects after 3 s and the client refetches both queries. Heartbeats every 15 s stop idle proxies closing the connection.
3. **The Render server is asleep** when the dispatcher opens the page. The first request takes about a minute; the loading state explains the wait, and the stream connects once the server is awake.
4. **The session expires mid-shift.** The next request or stream reconnect gets a 401, and the client goes to login with a "Session expired" message. After logging in it returns to `/dispatch` with the same filters.
5. **An incident has no location yet** (a landmark-only report before Feature 13). It appears in the list with "Location unknown" and isn't drawn on the map.
6. **An incident has no priority yet** (Feature 6 not built, or not yet calculated). It's sorted after the ones that have a priority and shows a grey "…" pin and "Not ranked yet".
7. **An incident is merged away while selected.** The next refresh no longer includes it in the `open` filter. The preview card shows "Merged into another incident" with a link (from `merged_into_id`) and the selection clears.
8. **More than 2000 open incidents.** The map shows the top 2000 and a "Showing top 2000 by priority" notice. The list still pages through all of them.
9. **Two browser tabs are open.** Each has its own stream connection, and the shared poller serves both without extra database queries.
10. **The subscriber buffer overflows** because a slow client fell behind. The server disconnects it; it reconnects and refetches, so it's never left with partial data.
11. **The OpenFreeMap tiles are down.** Pins still draw on a blank background, with a notice.
12. **Someone guesses passwords.** After 5 attempts per minute per IP, further attempts get a 429. The password is compared in constant time.

---

## Testing Criteria

### Happy path
- Logging in with the correct password sets the cookie. `/auth/me` returns the display name, and `/incidents/list` returns 200.
- `/incidents/list` with no filter returns open incidents sorted by priority (highest first), then `updated_at` (newest first), with correct `total` and `has_more`.
- Each filter (types, statuses, minimum priority) narrows the results correctly. Pagination returns rows that don't overlap.
- `/incidents/map` returns the minimal fields and leaves out incidents with no centroid.
- Stream: inserting an `incident_events` row results in one `incident.updated` for that incident within 2 poll intervals. `queue.stats` is sent when a client connects.
- Frontend (Vitest + Testing Library):
  - The list renders bands with text, and the band boundaries are right (`priorityBand(69)` is medium, `priorityBand(70)` is high).
  - The filters update the query.
  - Several `incident.updated` events within one second cause exactly one refetch.
- End to end (Feature 11's Playwright, if added): submit a report on `/report`, run the worker, and a pin appears on `/dispatch` within 3 seconds.

### Edge cases
- Every dispatcher endpoint, including the stream, returns 401 without a cookie or with an expired one.
- A sixth login attempt within a minute returns 429.
- 100 events for the same incident in one poll produce exactly one message.
- With 2 subscribers there is still 1 poller (a query counter or spy confirms it).
- A subscriber with a full buffer is disconnected and the others keep working.
- When the stream reconnects, the client refetches both queries.
- Incidents with a null priority are sorted last; incidents with a null centroid are in the list but not on the map.
- `limit` set to 0 or 201 returns 422 `VALIDATION_ERROR`.
- `counts` matches the filter and ignores paging (`high` + `medium` + `low` + `not_ranked` = `total`).
- `include_unranked=false` with `min_priority=40` excludes null-priority incidents and reports them in `not_ranked_hidden`; `true` includes them, sorted last.
- `damage_types: ["unclassified"]` returns only incidents with a null `damage_type`; combined with a type, it returns both.
- `priority_capped` is true when the reasons' points add up to more than `max_score` (Feature 6).
- Hold logic, as a pure function (`shouldHoldList(state, now)`): holds with focus in the list; holds for 10 s after pointer movement or a touch; releases after 10 s idle; never holds on scroll position alone. Applying held updates keeps the anchored row's viewport offset.
- "Updated" tags: only new, band-changed or moved-by-3 rows get one; more than 5 changes in one refresh produce a single collapsed message.
- Map performance check: render 2000 points; the browser main thread never blocks for more than 200 ms (checked with a manual Performance trace and recorded in the PR).

---

## Dependencies

- Feature 1: schema, queue `stats()`, the `/health` pattern and settings.
- Feature 3: extractions (`summary`, `people_in_danger`). Until Feature 5, each report is its own incident.
- Feature 6 for real priorities. Without it the screen still works and shows "Not ranked yet".
- Feature 7 adds the `incidents.version` column. Until then this feature returns `version: 0`. If Feature 4 is built first, it may add the column itself, and Feature 7's migration must then skip it.
- Frontend libraries: `maplibre-gl`, `@turf/circle`, `@tanstack/react-query`, `react-router`.
- Backend libraries: `itsdangerous` (or Starlette `SessionMiddleware`), `sse-starlette` or a plain `StreamingResponse`.

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (3-second update delay, no freeze over 200 ms, refresh at most once a second, week-1 pin checkpoint)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] Data model: no new tables, one new index, session kept in the cookie
- [x] Column types: not applicable (no new columns; `version` comes from Feature 7)
- [x] Soft delete: lists exclude `deleted_at IS NOT NULL`
- [x] Endpoints follow `/api/v1`, use POST for lists with `offset`/`limit`, no path parameters, and snake_case JSON with examples
- [x] Frontend Changes section with files, types, components, API client, states, layouts and accessibility
- [x] 12 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **Map data endpoint:** a separate unpaginated `POST /incidents/map` (capped at 2000) alongside the paged `/list`. Alternative: page through `/list` for the map. Why: the map needs every pin at once, and the list contract caps pages at 200.
- **Stream poller:** one shared poller per API process sending to all subscribers. Alternative: one database poll per connection. Why: the database load stays the same however many tabs are open.
- **Missed events:** none are replayed; the client refetches on every reconnect. Alternative: resume from `Last-Event-ID` plus a new `resync` event. Why: simpler, and needs no change to the event names in the contracts.
- **Storm throttling:** server-side grouping per poll plus a client-side 1-second refresh limit, using the contract's per-incident `incident.updated` events. Alternative: a new bulk event. Why: keeps the contract as written.
- **Clustering:** MapLibre's built-in GeoJSON clustering up to zoom 14, with uncertainty circles only from zoom 14. Alternative: Supercluster or server-side clustering. Why: built in and fast enough for 2000 points.
- **Priority bands** High ≥ 70 / Medium 40–69 / Low < 40, shown only in the UI. Alternative: Feature 6 stores the band. Why: the contract defines only the 0–100 integer, and the band boundaries can be tuned without a migration.
- **Display name at login,** stored only in the cookie. Alternative: anonymous sessions. Why: Feature 8 needs an `approved_by`, and there are no accounts in scope.
- **Same-origin serving** (Vite proxy in development; FastAPI serves the built frontend when hosted). Alternative: separate hosting with CORS. Why: cookies and `EventSource` work without CORS or SameSite=None problems, and it fits Render's single free service.
- **TanStack Query** for server state. Alternative: hand-written fetch with `useState`. Why: avoids flashing during refreshes (`placeholderData`), handles cache keys, and matches the frontend rules.
- **`people_in_danger` worked out at query time** from extractions, not cached on `incidents`. Alternative: a cached column. Why: no schema change, and it's cheap at this scale.

## Open questions for the user

- ~~Which town?~~ Resolved: Pleasanton, CA (contracts D1).
- **Priority band boundaries** (70 and 40): fine for the demo, or should they line up with whatever thresholds Feature 6 uses?
- **Contract note, no conflict:** `/incidents/map` is a new kind of endpoint (an unpaginated read using POST). It doesn't break the list rule, but it's worth confirming the pattern is acceptable.

---

## Reconciliation (2026-12-22)

See `_shared-contracts.md` → *Cross-spec resolutions*. Where this spec says otherwise, these win:

- **R4:** incident and report locations come from `report_effective_locations` and the incidents' cached `centroid`.
- **R7:** show an 'Extraction paused' banner when `queue.stats` has `extraction_paused: true`.
- Unclassified incidents (no `damage_type`) appear with an 'Unclassified' marker and filter option.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D5: the 'Replay storm' button is on `/dispatch` (owned by Feature 9, shown here).

## Design Gate alignment (2026-12-22)

The approved screen design is `.planning/design/screens/live-map.md`; where its copy or states differ from this spec, the design wins. Changes made to match it:

**Filters (`/incidents/list` and `/incidents/map` share them):**
- `damage_types` accepts `"unclassified"`, meaning `damage_type IS NULL`. The UI's Unclassified checkbox is on by default.
- `include_unranked` (bool, default `false`). When `min_priority` is set and this is false, incidents with a null priority are excluded. With no `min_priority`, they're always included (sorted last).
- The UI's priority control is a three-option segment that sends `min_priority` 0, 40 or 70.

**`/incidents/list` response changes:**
- Each item returns the full `priority_reasons` (not just `top_reasons`, which is dropped), plus `priority_capped` (`sum(points) > max_score`, from Feature 6) and `location_source`.
- A `counts` object for the current filter, ignoring paging: `{ "total", "high", "medium", "low", "not_ranked", "not_ranked_hidden", "may_be_emergency" }`. `not_ranked_hidden` counts null-priority incidents excluded by `min_priority`.

**New endpoint (nice-to-have, for the queue panel):** `POST /api/v1/queue/failed/list` (dispatcher only) with `offset` and `limit`. It returns `items: [{ job_id, report_id, attempts, last_error, updated_at }]`, newest first, with the standard paging fields.

**Merged-away preview** uses Feature 7's `GET /api/v1/incident?id=`, which follows `merged_into_id`.

**List behaviour:**
- Held updates: while the dispatcher is interacting with the list (focus inside it, pointer movement in the last `LIST_HOLD_IDLE_MS` = 5000 ms, or a touch scroll or tap in the last 5 s), rows are frozen and new rows wait behind a sticky "N updates · M new High — show" pill. The map, the summary counts and the header are never held.
- "Updated" tags appear only for a new incident, a change of band, or a move of 3 or more places, and collapse into one message when more than 5 rows change in one refresh.

**Header:** a "Demo: replay storm" menu item and a running-replay chip (Feature 9 owns the endpoints). The paused banner shows `resumes_at` when present (contracts R7).

**Validation errors** are `422 VALIDATION_ERROR`, as the contracts say.
