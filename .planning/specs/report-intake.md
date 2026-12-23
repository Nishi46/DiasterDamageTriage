# Spec: report-intake

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 2)

---

## Problem

After a storm, a resident who sees damage has a phone, a weak signal and very little patience. If reporting takes more than about 30 seconds, fails silently on a dropped connection, or arrives without a usable location, the report is either never sent or useless to the dispatcher. Everything downstream (extraction, merging, ranking) depends on intake capturing a photo or text plus the best location available, exactly once.

## Goal

On a 375 px phone screen, a resident can open `/report`, add a photo and/or text, attach a location and submit in **30 seconds or less**. The report and its `extract_report` queue job are stored together in one transaction. A retried upload never creates a second report. Every submission ends on a confirmation screen that always shows the 911 notice, plus a stronger warning if extraction later finds `people_in_danger`.

## User Stories

- As a **resident**, I can take or choose a photo, type a short description, tap "Use my location" and submit, so the city knows what's damaged and where.
- As a **resident with location turned off or a poor GPS fix**, I can move a small map under a fixed pin instead, so my report still has a usable location.
- As a **resident on a bad connection**, I can tap submit once and trust that the app retries without creating duplicates, and that it tells me plainly if it couldn't send.
- As a **resident reporting something dangerous**, I'm told to call 911, because this system isn't watched as an emergency line.
- As the **dispatcher** (downstream), I receive reports whose locations come with a known source and accuracy, so the map can draw honest uncertainty circles.

## Requirements

### Must have
1. **Report form at `/report`**, built for phones first:
   - photo (camera or library; optional);
   - text (optional, up to 2,000 characters);
   - a "Use my location" button;
   - a submit button.
   At least a photo or text is required.
2. **Shrink photos on the phone.** Decode the photo, apply its EXIF orientation, and resize so the longest side is at most 1,600 px. Re-encode as JPEG at quality 0.8 using a canvas (`createImageBitmap`), aiming for about 300–500 KB. If decoding fails (for example an unsupported HEIC file), send the original file and let the server decide.
3. **Read the phone's EXIF before shrinking.** Shrinking strips EXIF, so the client reads the photo's GPS position and capture time from the original file (using the `exifr` library) and sends them as form fields: `exif_latitude`, `exif_longitude` and `exif_taken_at`.
4. **One multipart upload:** `POST /api/v1/reports` with `multipart/form-data` (see API Changes).
5. **Server-side photo check:**
   - allowed types are JPEG, PNG, WebP and HEIC (HEIC decoded with `pillow-heif`);
   - at most 10 MB and 40 megapixels (protects against images designed to exhaust memory when decoded);
   - Pillow fully decodes the image (a full decode, not just a header check);
   - EXIF orientation is applied;
   - the image is re-encoded as JPEG with **all metadata removed**, then stored.
   If the client did not send EXIF GPS (for example its resize failed), the server reads EXIF GPS from the original before removing it.
6. **`MediaStore` interface** (`put(key, bytes, content_type)`, `get_url(key)`, `delete(key)`) with two versions: `LocalMediaStore` (a folder, served by FastAPI under `/media/` in development) and `SupabaseMediaStore` (a Supabase Storage bucket) for hosting. The setting `MEDIA_STORE=local|supabase` chooses between them. Photo key: `reports/{report_id}/photo.jpg`.
7. **Location capture and order of preference.** The client sends one chosen location; the server works out the stored location:
   1. **GPS** from `navigator.geolocation.getCurrentPosition` (high accuracy, 15 s timeout, no cached fixes older than 60 s). If `accuracy_m ≤ INTAKE_GOOD_ACCURACY_M` (default 100), it's used directly.
   2. **Map pin (centre-pin: the resident moves the map under a fixed pin; moving it sets the location).** Offered when GPS is denied, times out, is unavailable, or reports an accuracy worse than `INTAKE_GOOD_ACCURACY_M`. A small MapLibre map starts at the GPS fix if there is one, otherwise at `TOWN_CENTER`. The pin is kept inside `TOWN_BBOX`. Stored with `location_source = manual` and `location_accuracy_m = MANUAL_PIN_ACCURACY_M` (default 30).
   3. **EXIF.** Used by the server only when the client sends no GPS and no pin, the EXIF point is inside `TOWN_BBOX`, and `exif_taken_at` is within `EXIF_MAX_AGE_H` (default 48) of the server's receive time. Stored with `location_source = exif` and `location_accuracy_m = EXIF_ASSUMED_ACCURACY_M` (default 50).
   4. **Poor GPS.** If the resident skips the pin after a poor fix, the GPS point is kept with its real accuracy, and the map draws a large circle.
   5. **None.** Allowed when the report has text (a landmark description can locate it later, Feature 13) or a photo (its EXIF may locate it, and the dispatcher still sees it as unlocated). Stored with `location_source = none` and a null location.
8. **Service area check.** If the chosen GPS or pin location is outside `TOWN_BBOX`, the request is rejected with `422 OUTSIDE_SERVICE_AREA`. An EXIF point outside the area is **ignored, not rejected**: the photo may have been taken elsewhere.
9. **Upload once, even with retries.**
   - The client creates a UUIDv4 `client_submission_id` when the resident first taps submit, and saves the pending submission (fields plus the shrunk photo) in IndexedDB.
   - It retries automatically on network errors or 5xx responses: 3 attempts, waiting 2 s, 5 s, then 10 s.
   - It never retries a 4xx response, except 429 Too Many Requests: it waits the `Retry-After` delay and retries automatically when that is 60 s or less; a longer wait asks the resident to try again later.
   - The server returns the existing report with `200` (instead of `201`) when the `client_submission_id` already exists. This includes the race where two attempts arrive at the same time: the second hits the unique index, the server catches the error and returns the stored report.
10. **One transaction.** Store the photo first (key based on the new report ID). Then, in one database transaction, insert `reports` and enqueue `extract_report` (with `dedupe_key = report_id`) through the `Queue` interface. If the transaction fails, delete the photo on a best-effort basis and log it. A photo with no report is acceptable; a report with no job is not.
11. **Rate limiting.** Limit by client IP to `INTAKE_RATE_LIMIT_PER_MIN` (default 10), using slowapi. Exceeding it returns `429 RATE_LIMITED` with a `Retry-After` header. Retries that reuse an existing `client_submission_id` are **not counted**, so a retry storm can't lock a resident out.
12. **Confirmation screen and 911 notice:**
    - **Always**, on the form and on the confirmation screen: "If anyone is hurt or in danger, call 911 now. This form is not watched as an emergency line."
    - After submitting, the confirmation screen polls `GET /api/v1/report/status` every 3 s for up to 60 s.
    - If extraction reports `people_in_danger: true`, a full-width red banner appears: "This may be an emergency — call 911", with a `tel:911` link.
    - If extraction hasn't finished after 60 s, polling stops quietly. The static notice is still showing.
13. **Report source.** This endpoint always stores `source = resident`. The simulator and eval loaders insert reports through their own code path (Feature 9), never through HTTP.
14. **Schema change (this feature owns it):**
    - Add `exif` to the `reports.location_source` check (`gps | exif | manual | landmark | none`) and to the `LocationSource` enum.
    - Add `reports.photo_taken_at TIMESTAMPTZ` (nullable): the EXIF capture time, for display and for the staleness check.
    - Both go in a new Alembic migration.

### Nice to have
- **Resume after closing the app.** If the page is closed mid-retry, an unsent submission in IndexedDB is offered when `/report` next opens ("You have an unsent report — send now?").
- A small thumbnail preview of the shrunk photo with its final size.
- Remove photos with no report: a script that deletes media keys with no matching report.

### Out of scope
- Voice notes (Feature 12). The form leaves room for the voice button, but it's hidden.
- Turning a landmark description into a location (Feature 13). Intake only stores the text.
- The resident choosing a damage type. The model extracts it, and the eval measures that.
- Resident accounts, status pages beyond the 60 s confirmation polling, notifications and SMS.
- Multiple photos per report. Only one is allowed.
- Moderation or abuse filtering beyond rate limits and size and type checks.

---

## Data Model

Changes to `reports` (all other conventions as in the foundation spec):

| Column | Change | Notes |
|---|---|---|
| location_source | check widened | `gps \| exif \| manual \| landmark \| none` |
| photo_taken_at | **new**, TIMESTAMPTZ, nullable | EXIF `DateTimeOriginal`, converted to UTC (if the photo has no time zone, assume `TOWN_TZ`). Display only, plus the EXIF staleness rule. |

No new tables.

---

## API Changes

All JSON uses snake_case. The error format follows the shared contracts.

### `POST /api/v1/reports`: create a report
`multipart/form-data` fields:

| Field | Type | Required | Notes |
|---|---|---|---|
| client_submission_id | UUID string | yes | |
| text | string ≤ 2000 | either a photo or text is required | Leading and trailing spaces are trimmed. Empty counts as missing. |
| photo | file | | JPEG, PNG, WebP or HEIC, ≤ 10 MB |
| latitude, longitude | float | together or not at all | |
| accuracy_m | float | with latitude and longitude | |
| location_source | `gps \| manual \| none` | yes | The client never sends `exif` or `landmark`. |
| exif_latitude, exif_longitude | float | optional | |
| exif_taken_at | ISO 8601 | optional | |
| submitted_at | ISO 8601 UTC | yes | The phone's clock. |

`201 Created` (or `200 OK` for a repeat `client_submission_id`):
```json
{
  "report_id": "7b0c…",
  "client_submission_id": "c1d2…",
  "status": "received",
  "location_source": "gps",
  "created_at": "2026-12-22T18:04:11Z"
}
```

Errors:

| Status | Code | When |
|---|---|---|
| 422 | `VALIDATION_ERROR` | Missing fields, both photo and text missing, text too long, or GPS fields incomplete (`details` gives each field) |
| 413 | `PAYLOAD_TOO_LARGE` | Photo over 10 MB |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | The photo isn't an allowed type, or fails to decode |
| 422 | `OUTSIDE_SERVICE_AREA` | The GPS or pin location is outside `TOWN_BBOX` |
| 401 | `PASSCODE_INVALID` | `INTAKE_PASSCODE` is set and the `X-Intake-Passcode` header is missing or wrong (contracts R11) |
| 429 | `RATE_LIMITED` | Over the per-IP limit (with `Retry-After`) |

### `GET /api/v1/report/status?client_submission_id=…`: confirmation polling
No login is needed. The `client_submission_id` is a random UUID that only the submitting phone knows, which is good enough for a prototype. The response deliberately shows very little:

```json
{
  "status": "processed",
  "people_in_danger": false,
  "damage_type": "fallen_tree"
}
```

- `status` is `received` (job pending or processing), `processed` (a succeeded extraction exists) or `failed` (job `failed`).
- `people_in_danger` and `damage_type` are `null` until `processed`.
- An unknown ID returns `404 REPORT_NOT_FOUND`. This endpoint shares the intake rate limit.

---

## Frontend Changes

### Files
- `frontend/src/routes/report/ReportPage.tsx`: holds the form's state and switches between the form, submitting and confirmation views.
- `frontend/src/routes/report/components/PhotoPicker.tsx`: `<input type="file" accept="image/*">`, with the camera offered on phones, plus a preview and a remove button.
- `frontend/src/routes/report/components/LocationPicker.tsx`: the "Use my location" button, its status line and the pin fallback.
- `frontend/src/routes/report/components/PinDropMap.tsx`: a small MapLibre map (OpenFreeMap tiles) with a pin fixed at the centre; the resident moves the map under it, kept inside the town area (`maxBounds`), with `cooperativeGestures`.
- `frontend/src/routes/report/components/EmergencyNotice.tsx`: the static notice plus the red banner version.
- `frontend/src/routes/report/components/ReportConfirmation.tsx`
- `frontend/src/lib/image/prepareImage.ts`: EXIF read (`exifr`), orientation, resize and JPEG encode.
- `frontend/src/lib/offline/pendingSubmission.ts`: IndexedDB save, load and clear (using `idb-keyval`).
- `frontend/src/api/reports.ts`: `createReport(input): Promise<ReportReceipt>` and `getReportStatus(clientSubmissionId): Promise<ReportStatus>`. Builds the `FormData` with snake_case keys and converts responses to camelCase through the shared API client.
- `frontend/src/hooks/useSubmitReport.ts`: retry with backoff, repeat-safe ID, and error mapping.
- `frontend/src/hooks/useReportStatus.ts`: polling every 3 s, stopping at 60 s or a final status.

### TypeScript types
```ts
type LocationSource = 'gps' | 'exif' | 'manual' | 'landmark' | 'none'

interface ReportLocationInput {
  latitude: number
  longitude: number
  accuracyM: number
  source: 'gps' | 'manual'
}

interface CreateReportInput {
  clientSubmissionId: string
  text?: string
  photo?: Blob
  location?: ReportLocationInput
  exif?: { latitude?: number; longitude?: number; takenAt?: string }
  submittedAt: string
}

interface ReportReceipt {
  reportId: string
  clientSubmissionId: string
  status: 'received'
  locationSource: LocationSource
  createdAt: string
}

interface ReportStatus {
  status: 'received' | 'processed' | 'failed'
  peopleInDanger: boolean | null
  damageType: DamageType | null
}
```

### UI behavior (375 px first, single column, buttons at least 44 px tall)
- **Form layout, top to bottom:** emergency notice (static, gray) → photo picker → text area (visible label "What's damaged? (optional)"; the placeholder is only an example: "e.g. Big tree down across Maple St near the school") → location picker → submit button (the only primary button).
- **Location picker states:**
  - *Idle:* "Use my location" button.
  - *Locating:* spinner and "Finding you…".
  - *Good fix:* green check, "Location added (±12 m)".
  - *Poor fix:* amber, "Your location is rough (±240 m). Move the map so the pin sits on the damage." The pin map opens.
  - *Denied, unavailable or timed out:* "Location is off. Move the map so the pin sits on the damage." The pin map opens.
  - *Not set, with text present:* allowed. The hint reads "Describe where it is in your text."
- **Submit has `aria-disabled="true"` (it stays focusable)** until there is a photo or text, and while the photo is still being prepared.
- **Submitting:** the button shows "Sending…" and the form is locked. During retries it reads "Weak signal — retrying (2 of 3)…".
- **Error:**
  - Network failure after 3 attempts: "Couldn't send. Your report is saved on this phone." plus a "Try again" button that reuses the same `client_submission_id`.
  - 4xx: show `error.message` from the server next to the field it concerns, if any.
  - `OUTSIDE_SERVICE_AREA`: "That spot is outside {TOWN_NAME}. This prototype only covers {TOWN_NAME}."
- **Success (confirmation):** "We got your report" / "It's in the queue for review. It may not be read right away." with a summary (photo thumbnail, first line of text, location source and accuracy). Then a "Checking your report…" line that becomes "Logged as: Fallen tree" once processed, or disappears after 60 s. The red 911 banner appears above everything if `peopleInDanger` is true. A "Report something else" button resets the form and clears IndexedDB.
- **Empty:** there is no list on this screen. The empty form is the default state.
- **Accessibility:**
  - every input has a label;
  - the photo picker and location button have aria labels;
  - status changes are announced through an `aria-live="polite"` region (the red banner uses `assertive`);
  - colors are never the only signal (icon plus text);
  - nothing auto-advances, which respects reduced-motion settings.

---

## Edge Cases

1. **Location permission denied.** The pin map opens at `TOWN_CENTER` and the report still submits, with `manual`.
2. **GPS times out indoors after 15 s.** Treated like denied: the pin fallback appears.
3. **GPS reports ±800 m (cell tower or Wi-Fi fix).** Treated as poor: the pin is offered. If the resident skips it, the point is stored with `accuracy_m = 800` and the map shows a large circle.
4. **The photo was taken three days ago somewhere else.** EXIF is older than `EXIF_MAX_AGE_H`, so it isn't used as the location. `photo_taken_at` is still stored and shown.
5. **The photo's EXIF location is outside the town** (an internet image, a photo from a vacation). Ignored, not rejected.
6. **A HEIC photo the browser can't decode.** The original is sent, and the server decodes it with `pillow-heif`. If that also fails, the server returns `415`.
7. **A 40 MB or 100-megapixel image.** `413` or `415` before the image is fully decoded (Pillow's `MAX_IMAGE_PIXELS` limit).
8. **The connection drops after the server committed but before the phone got the response.** The retry sends the same `client_submission_id` and gets `200` with the original report. No duplicate.
9. **Two attempts with the same ID arrive at the same moment.** One insert wins. The other hits the unique index, and the server returns the stored report.
10. **Saving the photo succeeds but the database transaction fails.** The server deletes the photo on a best-effort basis and returns `500`. The phone retries with the same ID, so nothing is lost.
11. **A rotated phone photo.** Orientation is applied before EXIF is removed, so the stored image is upright.
12. **Text only, no location, no photo.** Accepted with `location_source = none`, and the report waits for Feature 13 or shows as unlocated.
   A photo with no text and no location is also accepted: the server tries the photo's EXIF first, otherwise it's stored with `location_source = none`.
13. **Only spaces in the text and no photo.** `422 VALIDATION_ERROR`.
14. **The phone's clock is wrong by hours.** `submitted_at` is stored for display. All logic uses the server's `created_at`.
15. **Someone scripts hundreds of submissions** against the public demo. The per-IP 429 limit applies. Repeats of an existing ID are free. (A determined attacker with many IPs is out of scope for a prototype.)
16. **The rate limit in a multi-instance deployment.** slowapi's limits are kept in memory per process. That's fine for one Render instance, and documented as a limitation.

---

## Testing Criteria

### Happy path
- A photo, text and good GPS → `201`; one `reports` row (`source = resident`, `location_source = gps`); one `queue_jobs` row (`extract_report`, `dedupe_key = report_id`); the photo is stored at `reports/{id}/photo.jpg`.
- The stored JPEG has no EXIF (checked with Pillow `getexif()` → empty) and is upright.
- Text only with a pin → `location_source = manual`, `location_accuracy_m = 30`.
- A photo with fresh in-town EXIF GPS and no client location → `location_source = exif`, and `photo_taken_at` is set.
- The status endpoint moves `received → processed`, and `people_in_danger` comes through from a stubbed extraction.
- Frontend (Vitest + Testing Library): submit has `aria-disabled="true"` until there's a photo or text; each location picker state renders; the confirmation screen shows the red banner when `peopleInDanger` is true.
- `prepareImage` produces at most 1,600 px on the longest side and keeps the EXIF GPS it read (unit test with a fixture image).

### Edge cases
- Repeat `client_submission_id` → `200` with the same `report_id`; the database still holds 1 report and 1 job.
- Concurrent repeat requests (two threads) → 1 report; both responses return the same `report_id`.
- GPS outside `TOWN_BBOX` → `422 OUTSIDE_SERVICE_AREA`. EXIF outside the area → accepted, EXIF ignored.
- Stale EXIF (more than 48 h old) → not used as the location.
- A forced database failure after saving the photo → no report, no job, the photo is deleted (or an orphan is logged), and the request returns `500`.
- Bad images (a text file renamed `.jpg`, a truncated JPEG, a pixel-count bomb) → `415`, with no report stored.
- Rate limit: the 11th new submission within a minute → `429` with `Retry-After`; a repeat of an existing ID within that minute → `200`.
- Frontend retry: a mocked network failure twice, then success → exactly 3 requests, all with the same `client_submission_id`, and the success view shows.

---

## Dependencies

- **Feature 1** (foundation and data model): `reports`, `queue_jobs`, the `Queue` interface, settings and the test setup.
- `TOWN_NAME`, `TOWN_BBOX`, `TOWN_CENTER` and `TOWN_TZ` settings (shared contracts). The town itself is still undecided.
- Libraries: `Pillow`, `pillow-heif`, `slowapi`, `python-multipart`, and `supabase` (storage client, hosted only). Frontend: `exifr`, `idb-keyval`, `maplibre-gl`.
- **Feature 3** fills in `people_in_danger` and `damage_type` for the status endpoint. Until then, the status endpoint returns `received` or `failed` only.
- HTTPS for geolocation: use a Cloudflare Quick Tunnel when testing on a phone.

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (≤ 30 s to submit, 1 report and 1 job per submission, 0 duplicates on retry)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] Data model changes listed. Standard columns unchanged, and `reports` stays never-changed.
- [x] Column types correct (TIMESTAMPTZ; TEXT check)
- [x] Soft delete unchanged (`reports.deleted_at`)
- [x] Endpoints follow the `/api/v1` RPC conventions (POST to create, GET with query parameters), with request and response examples, in snake_case JSON
- [x] 16 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **Photo handling uses option A** (shrink on the phone, one multipart POST, the server checks and removes EXIF). Alternative: pre-signed direct upload. Why: one request on a weak signal, and the server can check the image. *(The user accepted A as the default.)*
- **The storage interface is named `MediaStore`, not `PhotoStore`.** Alternative: `PhotoStore`. Why: Feature 12 stores audio through the same interface. The behavior agreed for photos is unchanged.
- **The client reads EXIF before shrinking and sends it as fields.** Alternative: the server reads EXIF from the uploaded file. Why: shrinking on the phone removes EXIF, so the server would never see it. The server only reads EXIF when it receives an original file.
- **Offer a centre-pin map when GPS is denied or poor (worse than 100 m).** Alternative: GPS or nothing. Why: without it, denied-location reports are useless until landmark location exists, which is a should-have.
- **EXIF location is a backup, used only when it's under 48 h old and inside the town.** Alternative: always trust EXIF. Why: old or downloaded photos would otherwise put pins in the wrong place.
- **An out-of-area EXIF point is ignored; an out-of-area GPS or pin location is rejected.** Alternative: reject both. Why: the photo may legitimately come from elsewhere, but the resident's chosen location is the report's claim.
- **The 911 notice is always shown, plus a red banner from polling.** Alternative: show the banner only after extraction. Why: extraction can be slow or fail, so the safety message can't depend on it.
- **Status polling every 3 s for 60 s, identified by `client_submission_id`.** Alternative: server-sent events, or a separate receipt token. Why: simplest, and the ID is already a random secret only the phone knows.
- **Retries reusing an existing ID don't count toward the rate limit.** Alternative: count every request. Why: weak-signal retries shouldn't lock out real residents.
- **Photo stored first, then report and job in one transaction.** Alternative: the reverse order. Why: a leftover photo is harmless; a report without a photo or job breaks the "0 lost" rule.
- **One photo per report.** Alternative: several. Why: simpler extraction and evaluation. Residents can submit a second report, and it will merge.
- **The simulator and eval loaders don't use HTTP.** Alternative: replay through this endpoint. Why: storm replay must not hit the rate limit, and must use cached outputs (Feature 9). Flagged for Feature 9.

## Open questions for the user

1. **Which town?** It sets `TOWN_BBOX`, `TOWN_CENTER` and `TOWN_TZ`, and the photos and landmark data used in tests. Choose one with good OpenStreetMap coverage. *(Shared with Features 4, 9 and 13.)*
2. **Should the hosted demo accept public submissions,** or should `/report` need a demo passcode to limit abuse? This spec assumes it's open with rate limits.

## Contract notes

- **Adds `LocationSource.exif`.** The shared contracts already list it, and this spec owns the migration.
- **Adds the `reports.photo_taken_at` column** (it isn't in the foundation spec). It's additive and doesn't break anything.
- **Adds the `TOWN_TZ`, `INTAKE_GOOD_ACCURACY_M`, `MANUAL_PIN_ACCURACY_M`, `EXIF_MAX_AGE_H`, `EXIF_ASSUMED_ACCURACY_M` and `MEDIA_STORE` settings.** None of them are in the shared contracts.

---

## Reconciliation (2026-12-22)

See `_shared-contracts.md` → *Cross-spec resolutions*. Where this spec says otherwise, these win:

- **R3, R6:** accept the `X-Simulator-Token` header. When it's valid: skip the rate limit, allow `source` = `simulator` or `eval`, and allow `simulated_received_at`. Otherwise `received_at = created_at` and `source = resident`.
- **R5:** calculate and store `content_hash` (SHA-256 of the normalized text plus the photo bytes plus the audio bytes) at intake, after shrinking the photo.
- **R8:** `photo_taken_at`, `exif` and `content_hash` are now in Feature 1's first migration; this feature only fills them in.
- **R9:** the storage interface is `MediaStore`.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D5: a hosted passcode for `/report` (`INTAKE_PASSCODE`, not needed when unset; the simulator token skips it).
- D1: the town name is still to be supplied.

## Design Gate alignment (2026-12-22)

The approved screen design is `.planning/design/screens/report-intake.md`; where its copy or states differ from this spec, the design wins. Changes made here to match it:
- A photo-only report with no location is allowed (Requirement 7.5).
- Validation errors are `422 VALIDATION_ERROR`, as the contracts say.
- The pin map is a centre-pin: the resident moves the map, and moving it sets the location. "Drag the pin" copy is replaced.
- A 429 retries automatically only when `Retry-After` is 60 s or less.
- The passcode API is defined in contracts R11 (`passcode_required` in config, `X-Intake-Passcode`, `GET /api/v1/intake/check`, `401 PASSCODE_INVALID`).
- The client checks a GPS fix against `TOWN_BBOX` before showing it as good, and checks a photo it couldn't shrink is under 10 MB before uploading.
- Upload progress uses XHR upload events, so `createReport` uses `XMLHttpRequest` rather than `fetch`.
- New frontend dependencies: `lucide-react`, `@fontsource/public-sans`.
- Opening the pin map sets no location. Only the resident's first move switches to `manual`; an unmoved map sends the earlier state (no location, or the poor GPS fix with its real accuracy, as in Edge Case 3). The town centre is never sent.
