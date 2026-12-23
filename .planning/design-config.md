# Design config: disaster-damage-triage

**Created**: 2026-12-22 · **Direction**: A, civic utility (chosen by the user)

## Design personality
Calm, plain and high-contrast, like a well-made city government service (references: GOV.UK, the U.S. Web Design System). It should read as trustworthy and quick, never as a marketing page. One strong accent, used sparingly. Red, amber and green are kept for status and priority only.

**Two audiences:**
- **Resident:** on a phone, outdoors, after a storm, often with weak signal. Big targets, short words, every state spelled out.
- **Dispatcher:** on a laptop, scanning many incidents. Dense but calm, with status shown by number, shape and text as well as color.

## Brand
- **Name in the UI:** "Storm Damage Reports" for residents, and "Damage Triage" for dispatchers. Both are followed by `{TOWN_NAME}`.
- **Tone:** plain, direct and kind. Write "We got your report", not "Submission successful". Never alarming, except the 911 banner.

## Fonts
- **Public Sans** (SIL OFL), self-hosted through `@fontsource/public-sans`, weights 400, 600 and 700. It makes no outside font requests.
- Numbers use `font-variant-numeric: tabular-nums` (accuracy, counts, priority scores).

## Colors, spacing, radius, shadows
The tokens, and the contrast ratio checked for each pair, are in `.planning/design/system/tokens.md`.

## Reference apps
GOV.UK service pages (form layout, error summaries), USWDS (alerts, focus rings), the Linear issue list (dispatcher list density, later).

## Things to avoid
Gradients; purple; glassmorphism; centered marketing heroes; icon-only buttons without labels; using color as the only signal; more than one primary button per view; placeholder text used as the only label.

## AI asset generation
Not configured (no design scripts or key). Screens use real UI only; there are no illustrations.
