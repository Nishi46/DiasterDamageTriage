# Disaster damage triage: project scope

Dec 22, 2026 · @Nishi

## End goal

By the end of week 4, a visitor can submit a damage report from a phone and watch it become a ranked incident on a map. It costs $0 to build and demo, and it gives you measured results for your resume.

**User:** a city public works dispatcher. **Problem:** after a storm, duplicate and vague reports hide what needs a crew first.

**In scope:** one town, non-emergency damage, four types: fallen tree, flooding, road damage, downed line or pole. It is a prototype with made-up reports, not a 911 system.

## What it looks like

| Screen | Who uses it | What’s on it |
| --- | --- | --- |
| Report | Resident, on a phone | Photo, voice note or text, location button, confirmation |
| Live map | Dispatcher | Pins with uncertainty circles, ranked incident list, filters |
| Incident detail | Dispatcher | Merged reports, photos, transcript, priority reasons, split button |
| Work order | Dispatcher | Drafted order to edit, approve or reject |

**Two-minute demo**

1. Submit a photo of a fallen tree from your phone.
2. Watch a pin appear on the map.
3. Send a voice note about the same tree from another spot nearby.
4. See the two merge, and the priority rise because the road is blocked.
5. Approve the drafted work order.
6. Replay a simulated storm of hundreds of reports.

## Features

| Feature | Priority |
| --- | --- |
| Photo, text and GPS intake | Must have |
| Structured extraction of damage type and severity | Must have |
| Duplicate merging, with undo | Must have |
| Rule-based priority with stated reasons | Must have |
| Live map and ranked list | Must have |
| Work order draft with human approval | Must have |
| Evaluation script and storm simulator | Must have |
| Voice notes | Should have |
| Landmark-based location (“near the school on Maple”) | Should have |
| Crew routing, text message intake, multiple towns | Later |
| Emergency dispatch, real resident data | Out of scope |

## Tech stack at $0

Build and run the full system on your laptop, then host a lighter demo on free tiers.

| Layer | Free choice | Catch |
| --- | --- | --- |
| Frontend | React, TypeScript, MapLibre | None, open source |
| Map tiles | [OpenFreeMap](https://openfreemap.org) | No key needed, but no uptime promise |
| Backend | Python, FastAPI, LangChain, LangGraph | None, open source |
| Models | [Gemini API free tier](https://aistudio.google.com/rate-limit), Ollama as local fallback | Low daily limits; free-tier data may train Google’s models |
| Speech to text | faster-whisper, run locally | Slower without a GPU |
| Database | Postgres with PostGIS and pgvector: Docker locally, Supabase hosted | Free projects [pause after a quiet week](https://supabase.com/docs/guides/platform/free-project-pausing) |
| Queue | Apache Kafka in Docker | Local only; the hosted demo uses a Postgres queue |
| Tracing and evals | LangSmith free plan, pytest, GitHub Actions | Check the plan’s trace limit |
| Hosting | [Render free web service](https://render.com/docs/free) | Sleeps after 15 idle minutes, about 1 minute to wake |
| Live demo from laptop | [Cloudflare Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) | Temporary address, for testing only |

The storm replay uses saved model outputs, so it doesn’t burn through the daily limit. Skip AWS, Mapbox and paid model APIs, and don’t turn on billing anywhere.

*Diagram: Every report becomes an incident a person can approve (system architecture)*

+ Report form · photo, voice, text, GPS
+ FastAPI intake · validates and stores
+ Queue · Kafka, or Postgres hosted
+ LangGraph agent · extract and locate
+ Merge and rank · PostGIS, pgvector, rules
+ Live map · React and MapLibre
+ Work order · dispatcher approves
+ Report form → FastAPI intake
+ FastAPI intake → Queue
+ Queue → LangGraph agent
+ LangGraph agent → Merge and rank
+ Merge and rank → Live map
+ Merge and rank → Work order

## Milestones and success measures

Plan on four weeks at about 15 hours a week. This is an estimate, so cut voice and landmark location first if it slips.

1. **Week 1:** report form, extraction, database and map. Done when a phone photo shows up as a pin.
2. **Week 2:** location, merging with undo, priority rules. Done when two reports of one tree merge.
3. **Week 3:** work order approval, Kafka, storm simulator. Done when a replayed storm runs without lost reports.
4. **Week 4:** evals in CI, hosting, voice notes, README and demo video.

The targets below are starting goals, not results. Put only measured numbers on your resume.

| Measure | Starting target |
| --- | --- |
| Merge precision | 90% or more |
| Merge recall | 80% or more |
| Damage type accuracy | 85% or more |
| Urgent incidents in the top 10 | 9 of 10 |
| Median location error with GPS | Under 50 m |
| Lost reports in a 500-report replay | 0 |

Test with about 100 hand-labeled, made-up reports, using your own photos or openly licensed ones.
