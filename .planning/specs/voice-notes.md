# Spec: voice-notes

**Created**: 2026-12-22
**Status**: draft
**Author**: Nishi
**Epic**: disaster-damage-triage (Feature 12, should have, second to cut)

---

## Problem

A resident standing in the rain beside a fallen tree may find typing slow, while saying "big oak down across Maple, both lanes blocked, near the school" takes 5 seconds. Spoken details like "both lanes blocked" are exactly what raises priority, and demo step 3 ("send a voice note about the same tree") depends on them. Without voice, those details either go unreported or the resident gives up.

## Goal

A resident can record (or upload) a voice note of up to 60 s in the report form. The worker transcribes it locally with faster-whisper; the transcript is stored in a table whose rows never change; and extraction receives the transcript together with any text. On the development laptop, a 60 s clip is transcribed in **under 30 s** (measured and recorded in the README; this target is to be confirmed). A report with only a voice note goes through the full pipeline and can merge with a photo report of the same tree.

## User Stories

- As a **resident**, I can hold my phone, tap record, describe the damage and stop, instead of typing.
- As a **resident on a phone that can't record in the browser**, I can attach an audio file from my voice memos instead.
- As the **dispatcher**, I can read the transcript, and play the audio if I need to, in the incident detail.
- As the **developer**, I can replay a storm containing voice reports without running Whisper, because transcripts are cached.

## Requirements

### Must have
1. **Recorder in the report form,** shown only when `VOICE_NOTES_ENABLED=true` (sent to the client through `GET /api/v1/config`):
   - tap to record, live timer, tap to stop;
   - automatic stop at 60 s;
   - play back, delete, re-record.
   It uses `MediaRecorder`. Chrome and Android produce `audio/webm;codecs=opus`, and Safari produces `audio/mp4` (AAC). Whichever the browser supports is accepted.
2. **Upload fallback:** if `MediaRecorder` or microphone permission is unavailable, show `<input type="file" accept="audio/*">`.
3. **Intake accepts audio.** The `POST /api/v1/reports` multipart request gets an optional `audio` field:
   - allowed types: `audio/webm`, `audio/ogg`, `audio/mp4`, `audio/mpeg`, `audio/wav` and `audio/x-m4a`;
   - at most 5 MB;
   - must decode with PyAV, and the decoded length must be **at most 90 s** (60 s from the recorder plus room for uploads).
   It's stored through `MediaStore` at `reports/{report_id}/audio.{ext}`, and `reports.audio_key` is set. A report may now contain **only audio** (the foundation's check already allows this).
4. **Queue routing at intake.** When a report has audio, intake enqueues `transcribe_report` (`dedupe_key = report_id`) **instead of** `extract_report`. Reports without audio are unchanged.
5. **Transcription worker for the `transcribe_report` topic:**
   - Loads faster-whisper once per process (model from the `WHISPER_MODEL` setting, default `base.en`; `WHISPER_COMPUTE_TYPE` default `int8`; runs on the CPU).
   - Concurrency: `WHISPER_CONCURRENCY`, default 1 per worker process.
   - Voice activity detection (`vad_filter=True`) is on, so silence isn't transcribed.
   - Language is fixed to English to match the `.en` models.
   - **On success:** insert a `report_transcripts` row (`succeeded`) **and** enqueue `extract_report` in the same transaction, then mark the job complete.
   - **On error:** the queue retries as normal. After the last failed attempt, insert a `failed` transcript row and **still enqueue `extract_report`**, so the report continues with its text or photo. An audio-only report then reaches extraction with no content, extraction records a failed run, and the report is counted as failed rather than lost.
6. **Extraction uses the transcript.** Feature 3's input is built from: `text` (if any), plus `transcript` (the newest succeeded `report_transcripts.text`, if any), plus the photo. In the prompt they are labeled separately ("Resident typed:", "Resident said (auto-transcribed, may contain errors):"). Changing the prompt increases `prompt_version`.
7. **Storm replay and evals never run Whisper live** (Feature 9). The replay reads saved `report_transcripts` rows the same way it reads saved extractions. A script `scripts/transcribe_fixtures.py` transcribes the eval and simulator audio once and saves the results.
8. **Feature flag and cut plan.**
   - With `VOICE_NOTES_ENABLED=false`, the recorder is hidden and the API rejects `audio` with `400 FEATURE_DISABLED`.
   - The whole feature can be dropped without touching any other feature. Demo step 3 then becomes "send a **text** report about the same tree from nearby", which still shows merging and the priority rise ("both lanes blocked").

### Nice to have
- Per-word timestamps in `segments`, so the incident detail can highlight the words that set hazard flags.
- A transcription quality check: about 10 recorded clips, compared with hand-written transcripts using word error rate (WER). Reported, but not a CI gate.
- Hosted demo: run `tiny.en` if Render's 512 MB memory allows; otherwise transcription is disabled there (see Decisions).

### Out of scope
- Languages other than English, and translation.
- Streaming or live transcription while recording.
- Cloud speech-to-text APIs (the $0 rule; faster-whisper only).
- Audio in the storm simulator beyond replaying saved transcripts.
- Speaker detection, noise reduction or audio editing.

---

## Data Model

### `report_transcripts`: one row per transcription run, never changed
Follows the same pattern as `report_extractions`: no `updated_at` and no `deleted_at`.

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | `uuid_generate_v4()` |
| report_id | UUID NOT NULL | |
| status | TEXT NOT NULL | `succeeded` \| `failed` |
| model | TEXT NOT NULL | For example `faster-whisper/base.en` |
| compute_type | TEXT NOT NULL | For example `int8` |
| language | TEXT | `en` |
| text | TEXT | Null when the run failed. |
| segments | JSONB NOT NULL DEFAULT '[]' | `[{ "start": 0.0, "end": 3.2, "text": "...", "avg_logprob": -0.31 }]` |
| avg_logprob | DOUBLE PRECISION | Overall confidence. Low values are shown as "transcript may be inaccurate". |
| audio_duration_s | DOUBLE PRECISION | |
| latency_ms | INTEGER | Measured transcription time, the source for the speed target. |
| error | TEXT | |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

Index: `idx_report_transcripts_report_id` on (`report_id`, `created_at` DESC). The current transcript is the newest row with `status = 'succeeded'`.

### `queue_jobs`
A new topic, `transcribe_report`. No schema change.

---

## API Changes

### `POST /api/v1/reports` (extends Feature 2)
A new optional multipart field: `audio` (file). Validation: at least one of `photo`, `text` or `audio` is required.

New errors:

| Status | Code | When |
|---|---|---|
| 400 | `FEATURE_DISABLED` | `audio` sent while `VOICE_NOTES_ENABLED=false` |
| 413 | `PAYLOAD_TOO_LARGE` | Audio over 5 MB |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Audio type not allowed, or it won't decode |
| 422 | `AUDIO_TOO_LONG` | Decoded length over 90 s |

The response is unchanged, with one added field: `"has_audio": true`.

### `GET /api/v1/report/status` (extends Feature 2)
Adds `"transcribing"` as a possible `status` value while the `transcribe_report` job is pending or processing.

### `GET /api/v1/config`: public client settings (new, no login)
```json
{ "voice_notes_enabled": true, "max_voice_seconds": 60, "town_name": "…" }
```

### Dispatcher incident detail (consumed by Feature 7)
Each report in the incident detail includes:
```json
"transcript": {
  "text": "big oak down across Maple both lanes blocked",
  "status": "succeeded",
  "low_confidence": false,
  "audio_url": "/media/reports/…/audio.webm"
}
```
or `null` when the report has no audio. `low_confidence` is true when `avg_logprob < WHISPER_LOW_CONFIDENCE_LOGPROB` (default -1.0). Feature 7 owns the endpoint and renders this.

---

## Frontend Changes

### Files
- `frontend/src/routes/report/components/VoiceRecorder.tsx`: record, stop, play back, delete, and the file-upload fallback.
- `frontend/src/hooks/useVoiceRecorder.ts`: wraps `MediaRecorder` (picks a supported type with `MediaRecorder.isTypeSupported`), handles permission, the timer and the 60 s automatic stop.
- `frontend/src/api/config.ts`: `getClientConfig(): Promise<ClientConfig>`.
- `frontend/src/api/reports.ts`: `createReport` adds `audio?: Blob` to `FormData` as `audio`.
- `frontend/src/routes/report/ReportPage.tsx`: shows `VoiceRecorder` between the photo picker and the text area when `voiceNotesEnabled` is true. "Photo or text" validation becomes "photo, text or voice".

### TypeScript types
```ts
interface ClientConfig {
  voiceNotesEnabled: boolean
  maxVoiceSeconds: number
  townName: string
}

interface CreateReportInput {
  // ...Feature 2 fields
  audio?: Blob
}

type ReportStatusValue = 'received' | 'transcribing' | 'processed' | 'failed'

interface ReportTranscript {
  text: string | null
  status: 'succeeded' | 'failed'
  lowConfidence: boolean
  audioUrl: string
}
```

### UI behavior (375 px, the record button is at least 56 px tall for one-handed use)
- **Idle:** a secondary button, "🎙 Record a voice note (up to 60 s)", with the text "or upload audio" under it.
- **Asking for permission:** "Allow the microphone to record."
- **Recording:** a red pulsing dot (still when reduced motion is preferred), "Recording 0:12 / 1:00" and a large "Stop" button. At 0:50 a "10 seconds left" notice is announced through `aria-live`.
- **Recorded:** a play/pause button, the length, a "Delete" link and "Record again".
- **Error:**
  - *Microphone denied:* "Microphone is off. You can upload an audio file or type instead." The file input is shown.
  - *Server error:* `error.message` (for example "Voice note is longer than 90 seconds").
- **Confirmation screen:** while `status = transcribing`, show "Listening to your voice note…". Afterwards it behaves like Feature 2.
- **Accessibility:** the record and stop button has `aria-pressed` and a label that changes ("Start recording" or "Stop recording"); the timer is in an `aria-live="off"` region with milestones announced politely; the red dot is never the only signal ("Recording" text is always shown).

---

## Edge Cases

1. **Safari records `audio/mp4` and Chrome records `audio/webm`.** Both are accepted. PyAV decodes both, and the file extension follows the type.
2. **The resident records 3 s of silence.** VAD finds no speech, the transcript text is `""` and the run is `succeeded`. Extraction falls back to the text and photo. An audio-only, silent report ends up as a failed extraction, which is counted rather than lost.
3. **A 2-minute file is uploaded.** `422 AUDIO_TOO_LONG` before it's stored.
4. **A file named `.webm` is actually a PDF.** Decoding fails, so `415`. Nothing is stored.
5. **The worker crashes mid-transcription.** The lease expires, another worker reclaims the job, and transcription runs again. Rows never change, so a partial run leaves nothing behind. Transcript and `extract_report` job are written in one transaction, so a crash between them is impossible.
6. **Transcription succeeds twice** (a slow worker after its lease expired). The second `complete` is ignored by the lease check, but its transcript insert may already have happened. Two succeeded rows are harmless: the newest is current. The `extract_report` enqueue is deduplicated by `dedupe_key`.
7. **Transcription fails 5 times** (for example an audio file that crashes the decoder). A failed transcript row is stored, and extraction still runs on the text and photo.
8. **The transcript disagrees with the text** ("tree" typed, "flooding" spoken). Both go to extraction with labels, and the extraction decides. Transcripts can be wrong, so the label warns the model.
9. **Accented or noisy speech gives a low-confidence transcript.** It's still used. The dispatcher sees the "may be inaccurate" flag and can play the audio.
10. **The phone locks mid-recording.** The browser stops `MediaRecorder`. The partial recording is kept if it's longer than 1 s, otherwise the recorder resets with "Recording stopped — try again".
11. **The hosted demo can't fit Whisper in 512 MB.** `VOICE_NOTES_ENABLED=false` there. The demo video is recorded locally with voice on.
12. **A slow CPU (no GPU).** `base.en` int8 is the default. If the measured time for a 60 s clip goes over 30 s, switch to `tiny.en` with a setting change, not a code change.

---

## Testing Criteria

### Happy path
- Audio-only report → `transcribe_report` job → `report_transcripts` row (`succeeded`) → `extract_report` job enqueued in the same transaction → extraction input contains the labeled transcript (checked with a stubbed LLM).
- A report with text and audio → both appear in the extraction input with their labels.
- The fixture clip "Big oak down across Maple Street, both lanes are blocked" → the transcript contains "Maple" and "blocked" (`base.en`, in an integration test marked `slow`).
- The `latency_ms` of a 60 s fixture is recorded. A benchmark script prints the median of 5 runs.
- Frontend: the recorder moves idle → recording → recorded; it stops automatically at 60 s (fake timers); the delete button clears the blob; `createReport` includes `audio` in `FormData`.

### Edge cases
- Audio over 90 s → `422`. A fake audio file → `415`. Over 5 MB → `413`. With the feature disabled → `400 FEATURE_DISABLED`.
- A transcription that always throws → after `max_attempts`, a `failed` transcript row exists and `extract_report` is still enqueued.
- Duplicate `transcribe_report` processing → at most one `extract_report` job (dedupe).
- A silent clip → `succeeded` with empty text.
- Storm replay with voice reports makes **0** faster-whisper calls (the model loader is patched to raise if called).
- Frontend: microphone permission denied → the upload input shows. No `MediaRecorder` support → the upload input shows.

---

## Dependencies

- **Feature 1:** schema, queue and settings.
- **Feature 2:** intake endpoint, `MediaStore`, status endpoint and report form.
- **Feature 3:** extraction input building and `prompt_version`.
- **Feature 7:** shows the transcript and audio player in the incident detail.
- **Feature 9:** replays saved transcripts.
- Libraries: `faster-whisper` (brings in CTranslate2 and PyAV). The model is downloaded the first time it's used (`base.en` is about 145 MB), cached in a Docker volume.

---

## Gate 1

- [x] Problem clearly stated
- [x] Goal specific and measurable (60 s clip in under 30 s on the laptop, measured; an audio-only report goes through the whole pipeline)
- [x] User stories
- [x] Must-have, nice-to-have and out-of-scope requirements
- [x] The new table follows the never-changed extraction pattern, with the standard-column exceptions explained
- [x] Column types correct (UUID, TEXT, JSONB, DOUBLE PRECISION, TIMESTAMPTZ)
- [x] Soft delete: none, since the table is never changed or deleted (same as `report_extractions`)
- [x] Endpoints follow `/api/v1` RPC conventions, with examples, in snake_case JSON
- [x] 12 edge cases
- [x] Happy-path and edge-case tests
- [x] Dependencies listed

---

## Decisions made without asking

- **A separate, never-changed `report_transcripts` table.** Alternative: a `transcript` column on `reports`, or inside `report_extractions`. Why: `reports` never changes, and transcription is its own model run with its own model, latency and retries.
- **A separate `transcribe_report` topic chained to `extract_report`.** Alternative: transcribe inside the extraction job. Why: Whisper's slow CPU work and the Gemini rate limit retry on their own, and the replay can skip transcription cleanly.
- **Extraction still runs after a failed transcription.** Alternative: stop the report. Why: the text or photo may still be enough, and stopping would make the report effectively lost.
- **`base.en` int8 on the CPU by default, switchable to `tiny.en` with a setting.** Alternative: `small.en`. Why: the 30 s target on a laptop without a GPU. The setting allows trading accuracy for speed.
- **A 60 s recorder limit, 90 s for uploads, 5 MB maximum.** Alternative: no limit. Why: keeps transcription time bounded and matches how short real reports are.
- **English only.** Alternative: multilingual models. Why: one town, a prototype, and `.en` models are faster and more accurate for English.
- **Transcription is disabled in the hosted demo by default.** Alternative: always run `tiny.en` on Render. Why: 512 MB of memory is tight; the demo video shows voice running locally.
- **Feature flag exposed through a public `GET /api/v1/config`.** Alternative: a build-time environment variable. Why: one frontend build works locally and hosted.
- **The transcript is labeled "auto-transcribed, may contain errors" in the prompt.** Alternative: merge it into the text. Why: tells the model to weigh it less when it conflicts with the typed text.

## Open questions for the user

1. **Is the 30 s target for a 60 s clip acceptable?** Measure it on your laptop first, since it depends on your CPU.
2. **Hosted demo: is voice off acceptable,** or do you want to try `tiny.en` on Render and accept slower, rougher transcripts?

## Contract notes

- **Adds the `transcribe_report` queue topic** and changes intake's routing (Feature 2 enqueues `transcribe_report` instead of `extract_report` when audio is present).
- **Adds a `transcript` input to Feature 3's extraction prompt.** The extraction **output** contract is unchanged.
- **Adds the public endpoint `GET /api/v1/config`.** It isn't in the shared contracts.
- **Adds `transcribing` to the report status values** (Feature 2's status endpoint).
- **Adds the `VOICE_NOTES_ENABLED`, `WHISPER_MODEL`, `WHISPER_COMPUTE_TYPE`, `WHISPER_CONCURRENCY` and `WHISPER_LOW_CONFIDENCE_LOGPROB` settings.**

---

## Open questions resolved (2026-12-22)

The user accepted the defaults. See `_shared-contracts.md` → *User decisions*.

- D5: off in the hosted demo.
- D7: the 30 s transcription target is accepted.
