# Hardware validation run kit

Ten short water-and-dye runs on an Opentrons Flex. They check that ProtocolLint's predicted volumes match what the robot actually dispenses, and they measure real dead volumes for the 12-well reservoir.

| Run | What it checks | Pipette | Time |
|---|---|---|---|
| R01 | Two-reagent single-channel layout | flex_1channel_1000 | 15 min |
| R02 | 5-step serial dilution with mixing | flex_1channel_1000 | 15 min |
| R03 | CSV hit-picking across two plates | flex_1channel_1000 | 15 min |
| R04 | 24-well distribution with one tip | flex_1channel_1000 | 10 min |
| R05 | 8-channel full-plate fill (8x draw from one trough) | flex_8channel_1000 | 10 min |
| R06 | Two reagents layered by 8-channel, with mixing | flex_8channel_1000 | 15 min |
| R07 | 8-channel column copy, plate to plate | flex_8channel_1000 | 15 min |
| R08 | Real dead volume of a trough, 8-channel | flex_8channel_1000 | 15 min |
| R09 | Real dead volume of a trough, single-channel | flex_1channel_1000 | 15 min |
| R10 | A real protocol from a student, if one is willing to share | any | 15 min |

- `protocols/`: the ProtocolLint inputs (plain-text SOPs and one CSV worklist).
- `compiled/`: the Opentrons Flex scripts to load in the Opentrons App.
- `run_sheets/`: one printable page per run, with deck layout, liquids, steps and a weighing table.

**Materials for all ten runs:** one box of Flex 200 µL tips (each run uses at most one rack), about 12 Corning 96-well 360 µL flat plates, two NEST 12-well 15 mL reservoirs, water and food dye. Use a balance that reads to 0.01 g.

**R08 and R09** set a low dead volume on purpose (`dead=` in the protocol), so the robot keeps drawing until the trough runs dry. The first visibly short column shows the real dead volume.

**R10:** run the student's protocol through ProtocolLint first (`protocollint their_protocol.py`, or paste it into the web studio). If it passes, run it with water and dye, and weigh the plates before and after as on the other sheets.

**Rebuild the kit** after changing a protocol: `python scripts/build_run_kit.py`.

**Results:** photograph or scan each completed run sheet and send it to Dhruv Akhilesh Sharma (dsharm37@jh.edu), along with the plate photos.
