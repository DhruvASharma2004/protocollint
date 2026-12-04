# ProtocolLint

[![PyPI](https://img.shields.io/pypi/v/protocollint)](https://pypi.org/project/protocollint/) [![CI](https://github.com/DhruvASharma2004/protocollint/actions/workflows/ci.yml/badge.svg)](https://github.com/DhruvASharma2004/protocollint/actions/workflows/ci.yml) [![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

**Pre-flight checks for Opentrons Flex protocols.** ProtocolLint replays your protocol step by step,
tracking the volume in every well and every tip in every rack. It reports the mistakes that ruin runs
(a reservoir drawn below its dead volume, an overflowing well, too few tips, a deck clash) with the exact
microlitre fix, before any reagent touches the robot. A protocol that passes is compiled to a runnable
Opentrons Python Protocol API script.

- **Try it in your browser:** https://dhruvasharma2004.github.io/protocollint/
  (it runs locally in the tab, so your protocol is never uploaded)
- **Command line:** `pip install protocollint`

```
$ protocollint examples/sample_assay_buggy.txt
ProtocolLint 0.2.0  |  Bradford assay (buggy)  (SOP)
  x ERROR   PIPETTE_MIN_VOL         [STEP_1, line 9] 2 uL is below the 5 uL minimum of flex_1channel_1000.
      fix: Raise the volume to at least 5 uL or switch to flex_1channel_50 (1-50 uL).
  x ERROR   DEAD_VOLUME_UNDERFLOW   [STEP_2, line 10] B1:A1 drops to 850 uL, below its 1000 uL dead volume (this step draws 2400 uL).
      fix: Add at least 900 uL more to B1:A1 (declared start 2500 uL).
  ! WARNING TIP_REUSE_CONTAMINATION [STEP_3, line 11] With tip=once, the tip dispenses into C1:A1 (already 300 uL) and then returns to source B1:A2.
  x ERROR   WELL_OVERFLOW           [STEP_3, line 11] C1:A1 would hold 400 uL but its capacity is 360 uL.
FAILED: 3 errors, 1 warnings  |  tips used (left: 17/96)
```

## Inputs

ProtocolLint detects the format automatically:

| Format | Example | Notes |
|---|---|---|
| Plain-text SOP (`.txt`) | `examples/sample_assay_clean.txt` | Written for bench scientists; see the format below |
| CSV worklist (`.csv`) | `examples/sample_hitpicking.csv` | Hit-picking / normalization; deck setup in `#!` lines or `--base deck.txt` |
| Existing Opentrons script (`.py`) | `examples/existing_opentrons_script.py` | Read statically, never executed; loops and computed arguments are flagged as not simulated |
| ProtocolLint JSON (`.json`) | `examples/sample_assay_clean.json` | `--emit-spec` writes this from any input |

### SOP format

```
NAME: Bradford assay
TRASH: A3
DECK: A2 opentrons_flex_96_tiprack_200ul tips
DECK: B1 nest_12_reservoir_15ml reagents [A1=12000 (Bradford dye), A2=3000 (BSA standard)] dead=1000
DECK: C1 corning_96_wellplate_360ul_flat assay plate
PIPETTE: left flex_1channel_1000 tips=A2
MODULE: D1 heaterShakerModuleV1
DECK: D1 nest_96_wellplate_200ul_flat incubation plate
TRANSFER: 10 uL from B1:A2 to C1:A1-H1 using left
TRANSFER: 200 uL from B1:A1 to C1:A1-H1 using left tip=once class=aqueous mix=3x100
TEMP: D1 37C
SHAKE: D1 500rpm 60s
DELAY: 5min
```

- Well ranges: `A1-A12` (row), `A1-H1` (column), `A1-H6` (block). Volumes accept `uL` or `mL`.
- `TRANSFER` options: `tip=always|once`, `class=aqueous|volatile|viscous|serum` (aliases such as `ethanol`,
  `dmso`, `glycerol`, `plasma`), `mix=<reps>x<uL>`, `airgap=<uL>`.
- Multi-channel pipettes target the row-A well of a column (`C1:A3` = column 3). From a 12-well
  reservoir, all 8 tips draw from the same trough, and ProtocolLint counts 8× the volume.

Run `protocollint --sop-help`, `--list-labware` and `--list-rules` for the full reference.

### AI conversion of prose SOPs (opt-in)

Most lab SOPs are prose in Word or PDF. `--convert` drafts the ProtocolLint version with Claude:

```
export ANTHROPIC_API_KEY=...          # your own key
protocollint --convert bradford_sop.docx -o bradford.txt
```

The model is told never to guess. Anything the SOP leaves out (a volume, a labware type, a slot) becomes a
`# QUESTION:` line for you to answer, and steps a robot cannot do become `# MANUAL STEP:` lines. The draft is
linted straight away. **This is the one feature that sends text off your computer** (to the Anthropic API),
so it never runs unless you ask for it. Reads `.txt`, `.md` and `.docx`; `.pdf` needs `pip install pypdf`.

## What it checks

| Rule | Severity |
|---|---|
| `DEAD_VOLUME_UNDERFLOW`: source drawn below its dead volume (cumulative across steps) | error |
| `WELL_OVERFLOW`: destination over its capacity (capacities from Opentrons labware definitions) | error |
| `PIPETTE_MIN_VOL`: volume below the pipette's minimum | error |
| `TIP_RACK_EXHAUSTED`: not enough tips (1-, 8- and 96-channel pickup rules) | error |
| `DECK_CONFLICT`, `INVALID_SLOT`, `STAGING_SLOT_UNREACHABLE`, `MISSING_TRASH` | error |
| `MULTICHANNEL_ROW_MISALIGNMENT`, `MULTICHANNEL_INCOMPATIBLE_LABWARE` | error |
| `TIPRACK_INCOMPATIBLE`, `UNKNOWN_LABWARE`, `UNKNOWN_WELL`, `UNKNOWN_LIQUID_CLASS` | error |
| `MODULE_TEMP_OUT_OF_RANGE`, `SHAKE_SPEED_OUT_OF_RANGE` (Heater-Shaker, Temperature Module, Thermocycler, Magnetic Block) | error |
| `TIP_REUSE_CONTAMINATION`: a reused tip touches liquid, then returns to the source | warning |
| `VOLATILE_NO_AIR_GAP`, `MIX_VOLUME_EXCEEDS_WELL`, `UNDECLARED_SOURCE_VOLUME`, `IMPORT_NOT_MODELLED` | warning |
| `PIPETTE_MAX_VOL_SPLIT`: transfer split across several aspirations | info |

## Command line

```
protocollint protocol.txt -o protocol_flex.py          # lint, then compile if clean
protocollint worklist.csv --base deck.txt -o run.py    # CSV worklist on a deck from an SOP
protocollint old_script.py                             # reverse-lint an existing Opentrons script
protocollint protocol.txt --emit-audit-html report.html  # printable pre-flight report
protocollint protocol.txt --json                       # machine-readable result
protocollint --benchmark --simulate                    # 20-assay validation (see below)
```

Exit codes: `0` passed, `1` lint errors, `2` input could not be read.

The **pre-flight report** (`--emit-audit-html`) lists the deck, tip use, simulated start and end volumes,
every finding, and SHA-256 digests of the protocol and the compiled script. Print it to PDF and attach it
to an ELN entry. It records which protocol was checked; it is not a validated 21 CFR Part 11 record.

## How it is validated

`protocollint --benchmark` runs 20 common assays: Bradford, BCA, serial dilution, qPCR set-up, ELISA,
lipid extraction, ceramide internal-standard spiking, NGS bead clean-up and normalization, PCR on the
Thermocycler, cell seeding, DMSO compound plates, serum aliquoting, hit-picking, 96-channel stamping,
384-well fills, Heater-Shaker resuspension, and an imported Python script. For each one:

1. the clean protocol must lint with zero errors and zero warnings, and compile;
2. a one-line mutation plants a known bug, and the expected rule must fire; and
3. with `--simulate` (`pip install "protocollint[simulate]"`, Python 3.12+), the compiled script must run in
   **Opentrons' official simulator** (`opentrons` 8.x), and ProtocolLint's tip-pickup count must match the
   simulator's exactly.

All 20 pass, and CI re-runs them on every push.

### On real hardware (in progress)

The simulator checks tips and liquid tracking, but not what the robot actually dispenses. The
[`validation/`](validation/) folder holds a ten-run water-and-dye kit for a physical Flex: ready-to-load
scripts, one printable run sheet per run, and a weighing table. The runs compare ProtocolLint's predicted
volumes with gravimetric measurements and measure the real dead volume of a 12-well reservoir. Results will
be published here when the runs are done. If you have a Flex and can run a few, please get in touch.

## Limits (read before trusting a run)

- ProtocolLint models `transfer`-style steps. In imported Python scripts, loops, `aspirate`/`dispense`,
  `consolidate` and labware moves are reported as not simulated instead of being guessed.
- Dead volumes are conservative defaults (for example 1,000 µL for a 12-well reservoir trough, 10 µL for a
  96-well plate). Set your own with `dead=` on the `DECK` line.
- Supported: Opentrons Flex, the Flex 1/8/96-channel pipettes, 22 common labware definitions, and four modules.
  OT-2, partial-tip pickup, the gripper and custom labware are not supported yet.
- Results are advisory. Always run Opentrons App analysis and a water run before using real reagents.

## Development

```
pip install -e ".[simulate]"
python -m unittest discover -s tests -v
python scripts/build_web.py      # refresh docs/bundle.js after changing src/
```

The web studio (`docs/index.html`) loads [Pyodide](https://pyodide.org) and runs this same Python package
in the browser. Serve it with GitHub Pages from the `docs/` folder.

## Feedback and citing

Found a false alarm or a missed error? [Open an issue](https://github.com/DhruvASharma2004/protocollint/issues/new/choose)
with the protocol (water-and-dye version is fine). To cite ProtocolLint, use GitHub's **Cite this repository**
button, which reads `CITATION.cff`.

ProtocolLint is part of [Dhruva](https://dhruvasharma2004.github.io/dhruva/), a studio of free, open-source
tools for life science.

## License

Apache-2.0. Copyright 2026 Dhruv Akhilesh Sharma. Not affiliated with or endorsed by Opentrons.
Provided as is, without warranty; see `LICENSE`.
