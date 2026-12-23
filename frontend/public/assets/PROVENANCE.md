# Asset provenance

## margaret-portrait.svg

- **Status:** clearly marked placeholder.
- **Origin:** original vector work authored inside this repository (Phase 02).
  It is not a photograph, not a real person, and not derived from any third-party
  artwork or the Lumera reference.
- **Licence:** same repository licence; no external rights required.
- **Why it exists:** this development environment has no image-generation tool
  and no licensed photographic asset has been supplied. Rather than hotlink a
  fragile external image or commit an unlicensed stock photograph, the entry
  screens ship with a dignified abstract placeholder whose alt text and on-canvas
  caption state that it is a placeholder.
- **Replacement requirement (blocking asset need):** generate one original,
  licensed, cinematic documentary-style portrait of the fictional resident
  "Margaret" — approximately 82, expressive natural face, dignified,
  unretouched-looking, comfortable clothing, calm real-world setting — with a
  tool whose terms permit educational use (for example an Adobe Firefly or
  Midjourney subscription output). Save an optimised local copy as
  `frontend/public/assets/margaret-portrait.jpg`, keep this file updated with
  the generator, prompt, date and licence, and update
  `frontend/src/assets/portrait.ts` to point at the new file. The SVG can then
  be removed.

## Fonts

Self-hosted via npm packages `@fontsource/cormorant-garamond` and
`@fontsource/dm-sans`, which redistribute the fonts under their original
licences (SIL Open Font License 1.1). No external font CDN is contacted at
runtime. CSS font stacks fall back to `Georgia` / system sans when the
self-hosted files are unavailable, documented in `src/index.css`.
