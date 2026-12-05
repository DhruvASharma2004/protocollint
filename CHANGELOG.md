# Changelog

## Unreleased
- Pre-flight reports and run sheets: column headers marked for screen readers, a main landmark,
  higher-contrast slot labels, and labware names escaped on run sheets.
- Hardware validation run kit for a physical Opentrons Flex (`validation/`): nine protocols plus a slot for a
  user-supplied one, compiled scripts and printable run sheets.
- Opt-in AI conversion of prose SOPs (`--convert`).
- PyPI trusted publishing on GitHub release.
- `CITATION.cff`, issue templates and this changelog.

## 0.2.0 — 2026-11-28
- First public release: plain-text SOP, CSV worklist, Opentrons Python and JSON inputs.
- Rules for pipette range, dead volume, well overflow, tip supply, tip-reuse contamination and deck clashes,
  each with the exact microlitre fix.
- Compiler to Opentrons Python Protocol API scripts, and an in-browser web studio (Pyodide).
- 20-assay benchmark, checked against Opentrons' official simulator in CI.
