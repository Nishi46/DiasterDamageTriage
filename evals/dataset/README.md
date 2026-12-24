# The eval dataset: labelling guide

This folder holds about 100 made-up damage reports, each labelled by hand. The evals replay them
through the real pipeline and score the results: merge precision and recall, damage type
accuracy, urgent incidents in the top 10, and location error.

**Every report is made up.** No real resident data, and no real people in the photos.

You fill in a three-tab spreadsheet. The tools turn it into `reports.jsonl`, prepare your photos
and check everything. You never edit the generated files by hand.

## What lives here

| Path | What it is | Who writes it |
|---|---|---|
| `sheet/incidents.csv`, `sheet/reports.csv`, `sheet/photos.csv` | your three sheet tabs, exported as CSV | you |
| `photos/*.jpg` | prepared copies of the photos: no metadata, at most 1280 px, at most 500 KB | `prepare-photos` |
| `reports.jsonl` | one line per report, with the incident's labels copied onto it | `import-sheet` |
| `LICENSES.md` | one row per photo, from `photos.csv` | `import-sheet` |
| `dataset_version` | a hash of `reports.jsonl`, `LICENSES.md` and `photos/` | `version` |

Your original photos stay **outside the repo**, for example in `~/triage-photos/`. Only the
prepared copies are committed.

## The steps, in order

Run these from `backend/`, or use the `make` target shown with each step from the repo root.
Every command takes `--dataset DIR` (default `EVALS_DIR/dataset`).

1. **Write the empty sheet tabs** (headers only; it never overwrites a tab that has rows):

   ```sh
   uv run python -m app.evals import-sheet --write-template ../evals/dataset/sheet
   # or, from the repo root: make evals-template
   ```

   Import the three CSV files into one spreadsheet as three tabs (Google Sheets, Numbers or
   Excel all work).

2. **Fill in the sheet.** Start with the incidents, then the reports, then the photos. The
   columns are below. Export each tab as CSV back into `sheet/`, keeping the file names.

3. **Prepare the photos.** Takes every photo in your originals folder, applies its rotation,
   strips all metadata (including GPS), shrinks it to 1280 px on the long side and saves a JPEG
   of at most 500 KB into `photos/`:

   ```sh
   uv run python -m app.evals prepare-photos ~/triage-photos
   # or: make evals-photos PHOTOS=~/triage-photos   (FORCE=1 for --force)
   ```

   It names each copy after the original: lowercase, with every run of other characters turned
   into `-`, and `.jpg` on the end. `IMG_0042.HEIC` becomes `img-0042.jpg`. In the sheet you can
   write either name; the importer converts it the same way.

   It refuses to replace a prepared photo whose bytes would change, because that changes the
   photo's content hash and so its recorded extraction. Pass `--force` (`force=True`) only when
   you mean to re-record that photo.

4. **Import the sheet** into `reports.jsonl` and `LICENSES.md`. It lists every problem at once,
   each naming its CSV row (the header is row 1), so fix them and run it again:

   ```sh
   uv run python -m app.evals import-sheet ../evals/dataset/sheet
   # or: make evals-import
   ```

5. **Stamp the version** (run it after every change to the reports, licences or photos):

   ```sh
   uv run python -m app.evals version
   # or: make evals-version
   ```

6. **Validate.** Repeat steps 4–6 until it passes:

   ```sh
   uv run python -m app.evals validate
   # or: make evals-validate
   ```

   Each problem prints as `level code where message`; when nothing is wrong the last line is
   `ok: N reports, M warnings, in <dir>`. Errors must be fixed; warnings (such as a photo no
   report uses) may stay.

Later, `record` fills the extraction cache from these reports (two days of free-tier quota).
Any change to a report's text or photo after recording needs that report recorded again.
A crash or Ctrl-C while recording is safe: the next `make evals-record` cuts an incomplete
last line from the cache (it prints a warning naming the file) and records that report again,
without a new model call when its answer is already in the recorder's database.
`--max-calls` (`MAX_CALLS=N`) is approximate: it is checked before each report, so one
report's repair calls can take a run a little past it.
Run one recording at a time, in one terminal.

## How to label: incidents first

1. **Write about 40 true incidents first,** in `incidents.csv`. One row per real-world problem:
   one fallen tree, one flooded underpass on one night. Give each a damage type, severity,
   urgency, true location and a short description.
2. **Then write 1–6 reports per incident** in `reports.csv`. Vary the wording ("tree down",
   "big oak blocking Maple"), the photo, how much detail is given, and where the resident is
   standing. A language model may draft the report wording, but **you set every label**.
3. **Spread the reports over about 18 hours** of storm time with the `offset` column.

### What "urgent" means

`urgent = yes` means "a crew should go here first": a road blocked by a tree, a live wire down,
deep water on a through road. It is a judgement about the incident, not about one report, so
every report of an incident shares it. The evals check how many urgent incidents land in the
top 10 of the ranking.

### No-damage reports

You may add 3–5 reports that show **no damage** (a deer by a fence, a tidy street). Write
`none` as the incident's `damage_type` and leave `severity` blank. They count as correct only
when the system leaves them unclassified, and they don't count towards the per-type minimums.

## Coverage the validator checks

| Rule | Minimum |
|---|---|
| Reports of each damage type | 20 each (`fallen_tree`, `flooding`, `road_damage`, `downed_line`) |
| Urgent incidents | 12 |
| Urgent incidents in each split | 5 in `dev` and 5 in `test` |
| Incidents with exactly one report | 15 |
| Incidents with 3 or more reports | 10 |
| Text-only reports (no photo) | 10 |
| Photo-only reports (no text) | 10 |
| Hard cases | at least one incident with each tag below |

About 100 reports over about 40 incidents meets these.

### Hard-case tags (the `hard_case` column)

| Tag | What to build |
|---|---|
| `near_but_separate` | two different fallen trees 60–120 m apart on the same street. They must **not** merge (two incidents, each tagged) |
| `both_sides` | one flooded underpass reported from both sides. The reports must merge (one incident) |
| `cross_type` | a downed line that a resident calls "a fallen tree". Label the incident `downed_line` |
| `vague_no_photo` | vague text with no photo ("something's wrong on my street") |
| `landmark_only` | a report with no location, only a landmark (`location_source = landmark`, with `landmark_text`) |
| `time_window` | the same underpass flooded on two nights, more than 12 hours apart: **two** incidents at one spot, with offsets more than 12 h apart |

Use `notes` to say why the case is hard.

## The columns

`yes` / `no` columns also accept `Yes`, `NO` and so on. Blank cells in optional columns are fine.

### `incidents.csv`

One row per true incident.

| Column | Required | Values |
|---|---|---|
| `incident_id` | yes | `inc-001`, `inc-002`, … (letters, digits, `-` and `_`) |
| `damage_type` | yes | `fallen_tree`, `flooding`, `road_damage`, `downed_line`, or `none` for no damage |
| `severity` | yes, unless `damage_type` is `none` | `low`, `medium`, `high` |
| `urgent` | yes | `yes` / `no`: "a crew should go here first" |
| `true_lat` | yes | where the damage is, as decimal degrees (for example `37.6624`) |
| `true_lon` | yes | for example `-121.8747`. The point must be inside the town's box (`TOWN_BBOX`, about lat 37.61–37.71, lon −121.95 to −121.80) |
| `road_blocked` | no | `yes` / `no` / blank (blank means not labelled) |
| `live_wire` | no | `yes` / `no` / blank |
| `structure_hit` | no | `yes` / `no` / blank |
| `vehicle_involved` | no | `yes` / `no` / blank |
| `water_depth` | no | `none`, `shallow`, `deep` or blank |
| `hard_case` | no | one tag from the hard-case table |
| `split` | no | `dev` / `test`. Leave it blank: the importer puts about 60% of each damage type in `dev`, spread over urgent and not, from a fixed seed |
| `description` | no | a short note to yourself, for example "oak across Maple at Main" |
| `notes` | no | why a hard case is hard |

### `reports.csv`

One row per report, as a resident would send it.

| Column | Required | Values |
|---|---|---|
| `eval_id` | yes | `r001`, `r002`, … |
| `incident_id` | yes | a row of `incidents.csv` |
| `text` | text or photo | what the resident types |
| `photo` | text or photo | a file named in `photos.csv` |
| `location_source` | yes | `gps`, `exif`, `manual`, `landmark`, `none` (see below) |
| `lat` | no | where the **resident** stood, not the damage. Leave blank with `gps`, `exif` or `manual`: the importer places the resident 5–80 m from the true location |
| `lon` | no | as `lat`; give both or neither |
| `accuracy_m` | no | GPS accuracy in metres. Leave blank with `gps`: the importer picks 5–50 m |
| `landmark_text` | with `landmark` | for example "near the school on Maple" |
| `offset` | yes | the time after the storm starts, as `h:mm` (`2:05`) or whole seconds (`7500`) |
| `notes` | no | anything about this one report |

What each `location_source` does when the evals submit the report:

| Value | Submitted as |
|---|---|
| `gps` | the phone's GPS fix: `lat`, `lon` and `accuracy_m` |
| `manual` | a pin the resident dropped at `lat`, `lon` |
| `exif` | no client location, but the photo's EXIF location at `lat`, `lon`. The committed photo itself has no EXIF; the evals send the facts as form fields |
| `landmark` | no location; only `landmark_text` (landmark lookup is not built, so these stay unplaced) |
| `none` | no location at all |

### `photos.csv`

One row per photo used by any report.

| Column | Required | Values |
|---|---|---|
| `file` | yes | the original or prepared file name (`IMG_0042.HEIC` or `img-0042.jpg`) |
| `source` | yes | `own photo`, or the `https://` page you took it from |
| `author` | unless own | the photographer's name as the page gives it |
| `licence` | yes | one of the allowed licences below |
| `attribution` | unless own | the credit line, for example "Photo by Jo Smith, CC BY 4.0, via Wikimedia Commons" |
| `no_faces_or_plates` | yes | `yes`, once you have checked the photo shows no identifiable face and no readable licence plate |

## Photo rules

- **Your own photos, taken from public places:** the street, the sidewalk, a park. Fallen
  branches, puddles or ponding, potholes and cracked roads, leaning poles and hanging lines.
  Don't step onto private property, and keep clear of real downed lines.
- **No identifiable faces and no readable licence plates.** Crop, or pick another photo. The
  validator can't see faces: `no_faces_or_plates = yes` is your own check.
- **Openly licensed photos fill the gaps** (usually flooding and downed lines), for example from
  Wikimedia Commons. Note the page URL, author, licence and attribution.
- **Allowed licences** (write exactly one of these): `own`, `CC0-1.0`, `PD` (public domain),
  `CC-BY-2.0`, `CC-BY-3.0`, `CC-BY-4.0`, `CC-BY-SA-2.0`, `CC-BY-SA-3.0`, `CC-BY-SA-4.0`.
- **Not allowed:** anything NC (non-commercial) or ND (no derivatives), "all rights reserved",
  photos with no clear licence, and AI-generated images of real places.
- `own` goes with `source = own photo`, and every other licence needs an `https://` source, an
  author and an attribution.
- **Limits** (the validator checks the prepared copies): JPEG only, names like `oak-maple-1.jpg`
  (lowercase letters, digits and `-`), at most 500 KB each, at most 40 MB for the folder, and no
  EXIF, XMP, IPTC (Photoshop), comment or ICC profile block. `prepare-photos` meets all of these for you.
- **Your location stays private.** `prepare-photos` strips GPS and every other metadata block,
  because these photos were taken around your home town.

## What the validator checks

Beyond the coverage table: every line matches the schema; every photo a report names exists and
has exactly one licence row; every licence row's file exists (a photo no report uses is only a
warning); every report of an incident carries the same labels and the same true point (within
1 m); every point is inside the town; and `dataset_version` matches the files. With the cache
check on, every report must have a recorded extraction or a recorded failure.
