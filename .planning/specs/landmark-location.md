# Spec: landmark-location

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 13, should have, first to cut)

---

## Problem

Residents describe places the way people talk: "near the school on Maple", "corner of Oak and 3rd", "by the church parking lot". Some reports have no GPS (location denied, text only). Others have GPS showing **where the phone is**, which isn't **where the damage is** ("tree down on Maple", sent from home). Without turning these descriptions into map positions, such reports either have no pin or a misleading one, and they can't merge with other reports of the same damage.

## Goal

When a report's extraction contains a `location_hint`, the worker turns it into a point and an uncertainty radius using **offline OpenStreetMap data for the town** (no API key, no live network calls). Results are stored in a table whose rows never change. Every downstream feature then uses one **effective location** per report, chosen by a written rule. Measured in Feature 9, on labeled reports that have a hint:
- **Resolution rate ≥ 70%:** reports with a hint that get a resolved point.
- **Median error ≤ 150 m** on resolved reports with no GPS.
- **Wrong-place rate ≤ 10%:** resolved points more than 500 m from the true location.

These are starting targets, not results.

## User Stories

- As a **resident with location turned off**, I can type "big tree down near the school on Maple" and my report still lands in the right place on the map.
- As the **dispatcher**, I can see when a pin came from a description ("Located from: 'near the school on Maple' → Maple Elementary School"), with a wider circle, so I know how much to trust it.
- As the **dispatcher**, a text report sent from home about damage two streets away is placed at the damage, not at the person's house.
- As the **developer**, geocoding is repeatable and works offline, so the storm replay and evals give the same results every run.

## Requirements

### Must have
1. **Offline OSM extract of the town.**
   - A one-time script, `scripts/fetch_osm.py`, runs one Overpass API query for `TOWN_BBOX` and saves `data/osm/{town}.geojson`. The file is **committed to the repo**, with "© OpenStreetMap contributors, ODbL" credited in the README and on the map.
   - The extract contains:
     - named streets (`highway` = residential, tertiary, secondary, primary, unclassified or living_street, as lines);
     - named landmarks: `amenity` school, hospital, clinic, place_of_worship, library, fire_station, police, townhall, community_centre, parking, fuel and restaurant; `leisure` park and playground; `shop` supermarket; `building` with a name; plus `railway=station`.
   - Each feature keeps its OSM ID, name, kind and geometry (points, or polygons simplified to their outline).
2. **Load into PostGIS.** `scripts/load_osm.py` loads the GeoJSON into `osm_streets` and `osm_landmarks` (see Data Model). It can be run repeatedly safely: it replaces everything for the town inside a transaction.
3. **Parse the hint.** A new `locate` step in the LangGraph pipeline runs after `extract` and before merging (Feature 5). It turns `location_hint` into structured parts with one small LLM call. The output is cached in the geocode row's `parsed` field, so replays reuse it.
   ```json
   { "relation": "near", "landmark_name": null, "landmark_kind": "school",
     "street": "Maple", "cross_street": null, "address_number": null }
   ```
   `relation` is one of `at`, `near`, `corner_of`, `between` or `on`.
4. **Resolve the parts to a place.** This step is deterministic: no LLM, just SQL. Names are matched with `pg_trgm` similarity (≥ `GEOCODE_MIN_NAME_SIMILARITY`, default 0.4) after normalizing them (lowercase; St/Street, Ave/Avenue and similar treated as equal; "the" removed). The strategies are tried in order, and the first unique match wins:

   | # | Method | Input | Point | Radius |
   |---|---|---|---|---|
   | 1 | `intersection` | `street` + `cross_street` | where the two street lines cross (`ST_Intersection`, the nearest one if there are several) | 40 m |
   | 2 | `landmark_on_street` | landmark name or kind + `street` | the landmark's centroid, if it is within 150 m of the street | max(60 m, landmark's half-width) |
   | 3 | `landmark` | landmark name or kind, unique in town | the landmark's centroid | max(100 m, landmark's half-width) |
   | 4 | `street` | street only | middle of the street within the town | half the street's length, capped at `GEOCODE_MAX_RADIUS_M` (default 600) |

   If more than one candidate qualifies at a step (for example two schools and no street), the result is `ambiguous` with up to 5 candidates stored, and **no point**. If no step matches, the result is `unresolved`. A step-4 result with a radius above `GEOCODE_MAX_RADIUS_M` counts as `unresolved` because it's too vague to be useful.
5. **Store results** in `report_geocodes` (never changed): one row per resolution attempt. The current geocode is the newest row.
6. **Effective location rule.** A single repository function, `effective_location(report_id)`, used by Features 4, 5, 6, 7 and 9, applies these rules in order:
   1. **GPS or manual pin with accuracy ≤ `INTAKE_GOOD_ACCURACY_M`,** unless the conflict rule below applies.
   2. **Resolved geocode** (`intersection`, `landmark_on_street` or `landmark`).
   3. **EXIF location.**
   4. **Poor GPS** (accuracy worse than the threshold) **or a `street`-level geocode,** whichever has the smaller radius.
   5. **None:** the report is shown as unlocated.

   **Conflict rule:** if the report has **no photo**, has good GPS, *and* has a resolved geocode whose point is farther than (GPS accuracy + geocode radius + `GEOCODE_CONFLICT_MARGIN_M`, default 200) from the GPS point, use the **geocode**. A text-only report describes a place; its GPS shows where the phone is. With a photo, GPS wins, because the phone was at the damage.

   The function returns `{point, radius_m, source, conflict: bool}`, where `source` is a `LocationSource` value (`landmark` for geocodes). `conflict` is shown in the incident detail.
7. **Built-in placeholder until this feature ships.** Feature 1/2 code should already read locations through `effective_location`, implemented first as "`reports.location` or none". This feature then extends the function with no changes to callers. *(Flagged for Features 4 and 5.)*
8. **Re-check incidents after a location change.** When a geocode changes a report's effective location, the `locate` step finishes before merging runs, so the first merge already uses the better location. No incident is ever placed and then moved.
9. **Eval support (Feature 9).** Labeled reports gain `true_point` (and an optional `true_landmark`). The eval script reports resolution rate, median error, the wrong-place rate and a breakdown by method. This spec defines those three targets for Feature 9.

### Nice to have
- A dispatcher "Pick location" action on unlocated or ambiguous incidents. This would be a manual override written as an event; it's a candidate for Feature 7.
- Using `address_number` against OSM `addr:housenumber` points, if the town's OSM data has addresses.
- A cache of hint text → parsed parts, so identical hints skip the LLM call.

### Out of scope
- Live calls to OSM Nominatim or any online geocoder.
- Address-level geocoding when OSM has no address data for the town.
- More than one town.
- Asking the resident to clarify which place they meant.
- Turning coordinates back into place names ("reverse geocoding"), for example to label GPS pins with street names.

---

## Data Model

The **`pg_trgm` extension is required** and is added in this feature's migration with `CREATE EXTENSION IF NOT EXISTS`. *(Flagged: the foundation's migration enables only uuid-ossp, postgis and vector.)*

### `osm_streets`: reference data, fully replaced on reload
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| osm_id | BIGINT NOT NULL | |
| name | TEXT NOT NULL | |
| name_norm | TEXT NOT NULL | Normalized name. |
| kind | TEXT NOT NULL | OSM `highway` value |
| geom | geography(LineString, 4326) NOT NULL | Lines with the same name are stored separately; they're not joined. |
| created_at, updated_at, deleted_at | TIMESTAMPTZ | Reload soft-deletes the old rows and inserts new ones. |

Indexes:
- GIN `idx_osm_streets_name_norm_trgm` (`gin_trgm_ops`) WHERE `deleted_at IS NULL`
- GIST `idx_osm_streets_geom` WHERE `deleted_at IS NULL`

### `osm_landmarks`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| osm_id | BIGINT NOT NULL | |
| osm_type | TEXT NOT NULL | `node` \| `way` \| `relation` |
| name | TEXT | Nullable: unnamed schools can still match by kind. |
| name_norm | TEXT | |
| kind | TEXT NOT NULL | Simplified: `school`, `hospital`, `church`, `park`, `library`, `fire_station`, `police`, `town_hall`, `community_centre`, `parking`, `fuel`, `restaurant`, `supermarket`, `playground`, `station`, `building` |
| centroid | geography(Point, 4326) NOT NULL | |
| half_width_m | DOUBLE PRECISION NOT NULL | Half the diagonal of the bounding box; 0 for points. |
| created_at, updated_at, deleted_at | TIMESTAMPTZ | |

Indexes: GIN on `name_norm` (trigram), a btree on `kind`, and GIST on `centroid`, all WHERE `deleted_at IS NULL`.

### `report_geocodes`: one row per resolution attempt, never changed
Same pattern as `report_extractions`: no `updated_at` and no `deleted_at`.

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| report_id | UUID NOT NULL | |
| extraction_id | UUID NOT NULL | The `report_extractions` row whose `location_hint` was used. |
| status | TEXT NOT NULL | `resolved` \| `ambiguous` \| `unresolved` \| `failed` |
| hint | TEXT NOT NULL | |
| parsed | JSONB NOT NULL DEFAULT '{}' | Output of the parse step (requirement 3). |
| parse_model | TEXT | |
| method | TEXT | `intersection` \| `landmark_on_street` \| `landmark` \| `street`. Null unless resolved. |
| point | geography(Point, 4326) | |
| radius_m | DOUBLE PRECISION | |
| matched | JSONB NOT NULL DEFAULT '{}' | The OSM IDs and names used, for example `{"landmark": {"osm_id": 123, "name": "Maple Elementary School"}, "street": {...}}` |
| candidates | JSONB NOT NULL DEFAULT '[]' | Up to 5 candidates when `ambiguous`. |
| resolver_version | TEXT NOT NULL | Increased whenever matching rules change, so evals can compare versions. |
| error | TEXT | |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

Index: `idx_report_geocodes_report_id` on (`report_id`, `created_at` DESC).

No change to `reports`: a geocode never overwrites a report's stored location, and the `landmark` value already exists in `location_source`.

---

## API Changes

No new endpoints. Existing dispatcher responses (Features 4 and 7) gain a location explanation for each report and each incident:

```json
"location": {
  "latitude": 40.0123,
  "longitude": -75.1234,
  "radius_m": 60,
  "source": "landmark",
  "conflict": false,
  "explanation": {
    "hint": "near the school on Maple",
    "method": "landmark_on_street",
    "matched": "Maple Elementary School · Maple Street"
  }
}
```
`explanation` is `null` for `gps`, `manual` and `exif`. Unlocated reports have `"location": null`. Features 4 and 7 own those endpoints and include this object.

---

## Frontend Changes

This feature only adds rendering to screens owned by Features 2, 4 and 7.

### Files
- `frontend/src/types/location.ts`: the `EffectiveLocation` and `LocationExplanation` types (shared).
- `frontend/src/components/location/LocationSourceBadge.tsx`: a badge reading "GPS ±12 m", "Pinned", "From photo" or "From description ±60 m".
- `frontend/src/components/location/LocationExplanation.tsx`: "Located from: 'near the school on Maple' → Maple Elementary School · Maple Street". If `conflict` is true, it adds "Reporter's phone was 600 m away — using the description."
- **Map (Feature 4):** landmark-sourced circles use a **dashed** outline; GPS circles are solid. A legend explains the difference.
- **Incident detail (Feature 7):** `LocationExplanation` appears under each report.
- **Report form (Feature 2):** when no location is set, the text placeholder becomes "Say where it is, e.g. 'corner of Oak and 3rd' or 'near the school on Maple'."
- **OSM attribution** stays visible on every map ("© OpenStreetMap contributors"; OpenFreeMap already shows this).

### TypeScript types
```ts
interface LocationExplanation {
  hint: string
  method: 'intersection' | 'landmark_on_street' | 'landmark' | 'street'
  matched: string
}

interface EffectiveLocation {
  latitude: number
  longitude: number
  radiusM: number
  source: LocationSource
  conflict: boolean
  explanation: LocationExplanation | null
}
```

### UI behavior
- **Loading:** there's no separate loading state; the location arrives with the incident data.
- **Empty or unlocated:** Feature 4's list shows an "Unlocated (n)" filter chip. These incidents appear in the list without a pin, labeled "No location — check the description".
- **Ambiguous:** incident detail shows "Couldn't tell which school: Maple Elementary, Oak Hill Middle".
- **Accessibility:** the dashed outline is always paired with the "From description" badge text (pattern plus text, not color alone).

---

## Edge Cases

1. **"Near the school" with two schools in town and no street.** `ambiguous`, no point, candidates stored, shown as unlocated with the candidates listed.
2. **Misspelled names ("Mapel St").** Trigram similarity still matches above 0.4. A completely wrong name ends up `unresolved`.
3. **"Corner of Oak and 3rd" where the streets never actually cross in OSM** (one name split into pieces, or a near miss). The intersection step also accepts the nearest points on the two lines if they're within 25 m.
4. **Two streets cross twice** (a loop road). Take the crossing nearest the town center, and use a 150 m radius instead of 40 m.
5. **A hint naming a place outside the town** ("tree down near the mall in Springfield"). Nothing matches inside the bounding box, so `unresolved`.
6. **A text report sent from home with good GPS, describing damage 800 m away.** The conflict rule uses the geocode, `conflict = true`, and it's shown to the dispatcher.
7. **A photo report whose GPS disagrees with its hint.** GPS wins, because a photo means the phone was there. The geocode is still stored for evaluation.
8. **A vague hint ("on Main St" along a 3 km street).** The `street` radius goes over 600 m, so `unresolved`. An honest "no location" beats a misleading pin.
9. **The parse LLM call fails or times out.** A `failed` geocode row is written, the report goes on to merging without a geocode, and the queue does **not** retry (geocoding isn't worth blocking the pipeline for).
10. **The OSM data is reloaded after geocodes exist.** Old geocodes keep their `matched` snapshot (names and OSM IDs) and stay valid. Re-geocoding is a manual script that adds new rows.
11. **No `location_hint` in the extraction.** The `locate` step is skipped and no row is written.
12. **The storm replay.** Parsed parts come from saved geocode rows, so no LLM calls are made. Resolution runs again in SQL so it's repeatable, and `resolver_version` is checked.
13. **The town's OSM data has gaps** (unnamed streets, missing landmarks). The resolution rate will drop. The eval breakdown makes this visible, and it matters when choosing the town.

---

## Testing Criteria

### Happy path (against a small fixture extract: 6 streets and 5 landmarks, loaded in test setup)
- "corner of Oak and 3rd" → `intersection`, within 15 m of the fixture crossing, radius 40.
- "near the school on Maple" → `landmark_on_street`, matched to the fixture school, radius ≥ 60.
- "by the library" (unique) → `landmark`.
- `effective_location` follows the order of preference for each combination: good GPS only; pin only; geocode only; EXIF only; poor GPS plus a street-level geocode (smaller radius wins); none.
- The conflict rule: a report with text, no photo and good GPS 800 m from a resolved geocode → the geocode is used and `conflict = true`. The same with a photo → GPS is used.
- `load_osm.py` run twice → the same active row counts; old rows are soft-deleted.

### Edge cases
- Two fixture schools plus "near the school" → `ambiguous` with 2 candidates and a null point.
- "Mapel" → matches Maple. "Zzyzx Rd" → `unresolved`.
- A loop road with two crossings → the crossing nearest the center, radius 150.
- A long-street hint → `unresolved` (radius over the cap).
- The parse step raises an error → a `failed` row is written; the pipeline goes on to merging; the job is not retried.
- Storm replay → 0 LLM parse calls (the client is patched to raise).
- The Feature 9 eval script computes resolution rate, median error and the wrong-place rate on a labeled fixture of 10 reports.

---

## Dependencies

- **Feature 1:** schema, queue and settings (plus the `pg_trgm` extension added here).
- **Feature 2:** reports with `location_source = none` and no GPS; EXIF location; `INTAKE_GOOD_ACCURACY_M`.
- **Feature 3:** `location_hint` in the extraction output; the LangGraph pipeline the `locate` step joins.
- **Feature 5:** merging runs after `locate` and reads `effective_location`.
- **Features 4 and 7:** display the location object.
- **Feature 9:** labeled `true_point` values and the three targets.
- **A chosen town** with reasonable OSM coverage (open question).
- The Overpass API, used **once** to create the extract (not at runtime).

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (≥ 70% resolved, median ≤ 150 m, ≤ 10% more than 500 m off)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] Reference tables have standard columns; `report_geocodes` follows the never-changed pattern, with the exception explained
- [x] Column types correct (geography, JSONB, TEXT, BIGINT for OSM IDs)
- [x] Soft delete: reference tables are soft-deleted on reload; geocodes are never changed
- [x] API: no new endpoints; the response addition is specified, in snake_case JSON
- [x] 13 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **An offline Overpass extract committed to the repo.** Alternative: live OSM Nominatim. Why: Nominatim's usage policy allows only 1 request per second, forbids bulk use, and needs the network; a 500-report replay would break the policy and the results wouldn't be repeatable.
- **An LLM parses the hint; deterministic SQL resolves it.** Alternative: the LLM outputs coordinates directly. Why: an LLM will invent believable coordinates; SQL against OSM can be explained, tested, and gives an honest radius.
- **A separate small parse call, not added to Feature 3's extraction output.** Alternative: extend the extraction contract with structured location parts. Why: keeps Feature 3's contract stable and lets this feature be cut cleanly. The cost is one extra call, cached for replay.
- **Ambiguous matches give no point.** Alternative: pick the nearest or most likely candidate. Why: a confidently wrong pin causes bad merges, which hurts merge precision.
- **The conflict rule: for a text-only report with a far-off resolved geocode, use the geocode.** Alternative: GPS always wins. Why: GPS measures where the phone is, not where the damage is; a photo is the evidence that they're the same place.
- **One `effective_location` function, used by every consumer from day one.** Alternative: each feature reads `reports.location`. Why: lets this feature ship or be cut without touching Features 4–9.
- **`pg_trgm` for fuzzy names.** Alternative: matching in Python with `rapidfuzz`. Why: stays in SQL next to the spatial queries, with an index.
- **A failed geocode doesn't retry or block the pipeline.** Alternative: normal queue retries. Why: it's an improvement step; the report is still useful without it.

## Open questions for the user

1. **Which town?** Its OSM coverage (named streets, schools, churches, parks) directly limits the resolution rate. Check it on openstreetmap.org before committing.
2. **Are the targets acceptable** (≥ 70% resolved, median ≤ 150 m, ≤ 10% more than 500 m off)? They're guesses until the labeled set exists.

## Contract notes

- **Requires the `pg_trgm` extension.** It isn't in the foundation spec; this feature's migration adds it.
- **Adds the `effective_location(report_id)` repository function** as the single source of report location. **Features 4, 5, 6, 7 and 9 should call it rather than reading `reports.location`.** It isn't in the shared contracts; recommend adding it.
- **Adds a `locate` step to Feature 3's LangGraph pipeline,** between extraction and merging.
- **Adds the `location` and `explanation` objects** to the dispatcher responses owned by Features 4 and 7.
- **Adds the `GEOCODE_MIN_NAME_SIMILARITY`, `GEOCODE_MAX_RADIUS_M` and `GEOCODE_CONFLICT_MARGIN_M` settings.**
- **Adds the targets for Feature 9:** resolution rate ≥ 70%, median error ≤ 150 m, wrong-place rate ≤ 10%.

---

## Reconciliation (2026-12-22)

See `_shared-contracts.md` → *Cross-spec resolutions*. Where this spec says otherwise, these win:

- **R4:** `effective_location` is the `report_effective_locations` view, not a function. This feature replaces the view definition; nothing else changes.

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D7: the landmark targets are accepted.
- D1: the town name is still to be supplied; it's needed to build the offline Overpass extract.
