/**
 * Single source of truth for Margaret's portrait asset.
 *
 * The current value points at the clearly marked placeholder SVG shipped in
 * `public/assets/`. When the licensed original portrait is produced, update
 * this module only — every consumer keeps working. See
 * `frontend/public/assets/PROVENANCE.md`.
 */
export const PORTRAIT_SRC = "/assets/margaret-portrait.svg";

export const PORTRAIT_ALT =
  "Placeholder portrait graphic standing in for Margaret, a fictional " +
  "82-year-old care-home resident, until licensed original artwork replaces it.";
