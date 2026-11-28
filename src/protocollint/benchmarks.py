"""20-assay validation benchmark.

Every benchmark has a clean protocol and a one-line mutation that plants a known bug.
A benchmark passes when:
  1. the clean protocol lints with zero errors and zero warnings,
  2. it compiles to an Opentrons Flex script,
  3. the planted bug is reported with the expected rule code, and
  4. (with --simulate and the `opentrons` package installed) the compiled script runs in
     Opentrons' official simulator and its tip pickups match ProtocolLint's count.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from typing import List, Optional

from .compiler import compile_protocol
from .importers import detect_and_parse
from .linter import lint

TIPS200 = "DECK: A2 opentrons_flex_96_tiprack_200ul tips\n"
TIPS1000 = "DECK: A2 opentrons_flex_96_tiprack_1000ul tips\n"
TIPS50 = "DECK: A1 opentrons_flex_96_tiprack_50ul tips\n"

BENCHMARKS = [
    dict(id="BM_01", title="Bradford protein assay", fmt="sop", expect="DEAD_VOLUME_UNDERFLOW",
         mutate=("A1=12000", "A1=2500"),
         text="NAME: Bradford protein assay\nTRASH: A3\n" + TIPS200 +
              "DECK: B1 nest_12_reservoir_15ml reagents [A1=12000 (Bradford dye), A2=3000 (BSA standard)]\n"
              "DECK: C1 corning_96_wellplate_360ul_flat assay plate\n"
              "PIPETTE: left flex_1channel_1000 tips=A2\n"
              "TRANSFER: 10 uL from B1:A2 to C1:A1-H1 using left\n"
              "TRANSFER: 200 uL from B1:A1 to C1:A1-H1 using left mix=3x100\nDELAY: 5min\n"),
    dict(id="BM_02", title="BCA assay with 37 °C incubation", fmt="sop", expect="MODULE_TEMP_OUT_OF_RANGE",
         mutate=("TEMP: D1 37C", "TEMP: D1 30C"),
         text="NAME: BCA assay\nTRASH: A3\n" + TIPS200 +
              "DECK: B1 nest_12_reservoir_15ml reagents [A1=13000 (BCA working reagent), A2=2000 (samples)]\n"
              "MODULE: D1 heaterShakerModuleV1\nDECK: D1 nest_96_wellplate_200ul_flat assay plate\n"
              "PIPETTE: left flex_8channel_1000 tips=A2\n"
              "TRANSFER: 10 uL from B1:A2 to D1:A1-A6 using left\n"
              "TRANSFER: 150 uL from B1:A1 to D1:A1-A6 using left\n"
              "TEMP: D1 37C\nSHAKE: D1 300rpm 30s\nDELAY: 30min\n"),
    dict(id="BM_03", title="1:2 serial dilution", fmt="sop", expect="PIPETTE_MIN_VOL",
         mutate=("TRANSFER: 100 uL from C1:A1", "TRANSFER: 2 uL from C1:A1"),
         text="NAME: Serial dilution 1:2\nTRASH: A3\n" + TIPS200 +
              "DECK: B1 nest_12_reservoir_15ml diluent [A1=5000 (PBS)]\n"
              "DECK: C1 corning_96_wellplate_360ul_flat dilution plate [A1=200 (stock)]\n"
              "PIPETTE: left flex_1channel_1000 tips=A2\n"
              "TRANSFER: 100 uL from B1:A1 to C1:A2-A6 using left tip=once\n"
              "TRANSFER: 100 uL from C1:A1 to C1:A2 using left mix=3x80\n"
              "TRANSFER: 100 uL from C1:A2 to C1:A3 using left mix=3x80\n"
              "TRANSFER: 100 uL from C1:A3 to C1:A4 using left mix=3x80\n"
              "TRANSFER: 100 uL from C1:A4 to C1:A5 using left mix=3x80\n"),
    dict(id="BM_04", title="qPCR master mix on cold block", fmt="sop", expect="WELL_OVERFLOW",
         mutate=("TRANSFER: 15 uL", "TRANSFER: 250 uL"),
         text="NAME: qPCR master mix\nTRASH: A3\n" + TIPS50 +
              "DECK: B1 opentrons_24_tuberack_nest_1.5ml_snapcap tubes [A1=1400 (master mix)]\n"
              "MODULE: C1 temperatureModuleV2\nDECK: C1 opentrons_96_wellplate_200ul_pcr_full_skirt qPCR plate\n"
              "PIPETTE: left flex_1channel_50 tips=A1\n"
              "TEMP: C1 4C\n"
              "TRANSFER: 15 uL from B1:A1 to C1:A1-H6 using left tip=once\n"),
    dict(id="BM_05", title="qPCR template addition (8-channel)", fmt="sop", expect="MULTICHANNEL_ROW_MISALIGNMENT",
         mutate=("from B1:A1 to C1:A1", "from B1:B1 to C1:A1"),
         text="NAME: qPCR templates\nTRASH: A3\n" + TIPS50 +
              "DECK: B1 biorad_96_wellplate_200ul_pcr cDNA plate [A1-H6=40 (cDNA)]\n"
              "DECK: C1 biorad_96_wellplate_200ul_pcr qPCR plate [A1-H6=15 (master mix)]\n"
              "PIPETTE: right flex_8channel_50 tips=A1\n"
              "TRANSFER: 5 uL from B1:A1 to C1:A1 using right mix=2x10\n"
              "TRANSFER: 5 uL from B1:A2 to C1:A2 using right mix=2x10\n"
              "TRANSFER: 5 uL from B1:A3 to C1:A3 using right mix=2x10\n"),
    dict(id="BM_06", title="ELISA plate coating", fmt="sop", expect="TIP_RACK_EXHAUSTED",
         mutate=("# extra", "TRANSFER: 50 uL from B1:A1 to C1:A1-A12 using left"),
         text="NAME: ELISA coating\nTRASH: A3\n" + TIPS200 +
              "DECK: B1 nest_12_reservoir_15ml coating buffer [A1=14000 (capture antibody)]\n"
              "DECK: C1 corning_96_wellplate_360ul_flat ELISA plate\n"
              "PIPETTE: left flex_8channel_1000 tips=A2\n"
              "TRANSFER: 100 uL from B1:A1 to C1:A1-A12 using left\n# extra\n"),
    dict(id="BM_07", title="ELISA detection antibody", fmt="sop", expect="MIX_VOLUME_EXCEEDS_WELL",
         mutate=("mix=3x80", "mix=3x150"),
         text="NAME: ELISA detection\nTRASH: A3\n" + TIPS200 +
              "DECK: B1 nest_12_reservoir_15ml reagents [A1=8000 (detection antibody)]\n"
              "DECK: C1 corning_96_wellplate_360ul_flat ELISA plate\n"
              "PIPETTE: left flex_8channel_1000 tips=A2\n"
              "TRANSFER: 100 uL from B1:A1 to C1:A1-A6 using left mix=3x80\n"),
    dict(id="BM_08", title="Lipid extraction (methanol/chloroform)", fmt="sop", expect="VOLATILE_NO_AIR_GAP",
         mutate=("class=volatile", "class=volatile airgap=0"),
         text="NAME: Bligh-Dyer lipid extraction\nTRASH: A3\n" + TIPS1000 +
              "DECK: B1 nest_1_reservoir_195ml methanol [A1=60000 (methanol)]\n"
              "DECK: C1 nest_96_wellplate_2ml_deep extraction plate [A1-H1=100 (plasma)]\n"
              "PIPETTE: left flex_1channel_1000 tips=A2\n"
              "TRANSFER: 375 uL from B1:A1 to C1:A1-H1 using left class=volatile\n"),
    dict(id="BM_09", title="Ceramide internal-standard spike", fmt="sop", expect="TIPRACK_INCOMPATIBLE",
         mutate=("opentrons_flex_96_tiprack_50ul", "opentrons_flex_96_tiprack_200ul"),
         text="NAME: Ceramide IS spike\nTRASH: A3\n" + TIPS50 +
              "DECK: B1 opentrons_24_tuberack_nest_1.5ml_snapcap standards [A1=1000 (C17 ceramide IS)]\n"
              "DECK: C1 nest_96_wellplate_2ml_deep extraction plate [A1-H2=100 (plasma)]\n"
              "PIPETTE: left flex_1channel_50 tips=A1\n"
              "TRANSFER: 10 uL from B1:A1 to C1:A1-H2 using left class=volatile\n"),
    dict(id="BM_10", title="NGS bead clean-up on magnetic block", fmt="sop", expect="INVALID_SLOT",
         mutate=("MODULE: D2 magneticBlockV1", "MODULE: D4 magneticBlockV1"),
         text="NAME: NGS bead clean-up\nTRASH: A3\n" + TIPS1000 +
              "DECK: B1 nest_12_reservoir_15ml reagents [A1=12000 (80% ethanol), A2=6000 (EB buffer)]\n"
              "MODULE: D2 magneticBlockV1\nDECK: D2 nest_96_wellplate_2ml_deep library plate [A1-H3=100 (beads + library)]\n"
              "PIPETTE: left flex_8channel_1000 tips=A2\n"
              "TRANSFER: 200 uL from B1:A1 to D2:A1-A3 using left class=volatile\n"
              "DELAY: 30s\n"
              "TRANSFER: 30 uL from B1:A2 to D2:A1-A3 using left mix=5x20\n"),
    dict(id="BM_11", title="NGS library normalization (CSV worklist)", fmt="csv", expect="WELL_OVERFLOW",
         mutate=("C1,A3,180", "C1,A3,980"),
         text="#! NAME: NGS normalization\n#! TRASH: A3\n#! DECK: A2 opentrons_flex_96_tiprack_200ul tips\n"
              "#! DECK: B1 biorad_96_wellplate_200ul_pcr libraries [A1-H1=50 (library)]\n"
              "#! DECK: B2 nest_12_reservoir_15ml water [A1=10000 (water)]\n"
              "#! DECK: C1 nest_96_wellplate_200ul_flat pool plate\n"
              "#! PIPETTE: left flex_1channel_1000 tips=A2\n"
              "source_slot,source_well,dest_slot,dest_well,volume_ul\n"
              "B2,A1,C1,A1,180\nB2,A1,C1,A2,175\nB2,A1,C1,A3,180\n"
              "B1,A1,C1,A1,20\nB1,B1,C1,A2,25\nB1,C1,C1,A3,20\n"),
    dict(id="BM_12", title="PCR setup on thermocycler", fmt="sop", expect="DECK_CONFLICT",
         mutate=("# conflict", "DECK: A1 nest_12_reservoir_15ml extra"),
         text="NAME: PCR setup\nTRASH: A3\nDECK: C2 opentrons_flex_96_tiprack_50ul tips\n"
              "MODULE: B1 thermocyclerModuleV2\nDECK: B1 nest_96_wellplate_100ul_pcr_full_skirt PCR plate\n"
              "DECK: C1 biorad_96_wellplate_200ul_pcr master mix plate [A1-H2=150 (PCR master mix)]\n"
              "PIPETTE: right flex_8channel_50 tips=C2\n"
              "TEMP: B1 4C\n# conflict\n"
              "TRANSFER: 20 uL from C1:A1 to B1:A1-A3 using right\n"
              "TRANSFER: 20 uL from C1:A2 to B1:A4-A6 using right\n"),
    dict(id="BM_13", title="Cell seeding from 1-well reservoir", fmt="sop", expect="MISSING_TRASH",
         mutate=("TRASH: A3\n", ""),
         text="NAME: Cell seeding\nTRASH: A3\n" + TIPS200 +
              "DECK: B1 nest_1_reservoir_195ml cell suspension [A1=50000 (cells)]\n"
              "DECK: C1 corning_96_wellplate_360ul_flat culture plate\n"
              "PIPETTE: left flex_8channel_1000 tips=A2\n"
              "TRANSFER: 100 uL from B1:A1 to C1:A1-A12 using left tip=once\n"),
    dict(id="BM_14", title="Compound plate in DMSO", fmt="sop", expect="UNKNOWN_LIQUID_CLASS",
         mutate=("class=dmso", "class=honey"),
         text="NAME: Compound dilution\nTRASH: A3\n" + TIPS50 +
              "DECK: B1 opentrons_24_tuberack_nest_1.5ml_snapcap compounds [A1-D1=500 (compound stocks)]\n"
              "DECK: C1 corning_96_wellplate_360ul_flat assay plate [A1-D1=190 (medium)]\n"
              "PIPETTE: left flex_1channel_50 tips=A1\n"
              "TRANSFER: 10 uL from B1:A1 to C1:A1 using left class=dmso mix=3x40\n"
              "TRANSFER: 10 uL from B1:B1 to C1:B1 using left class=dmso mix=3x40\n"
              "TRANSFER: 10 uL from B1:C1 to C1:C1 using left class=dmso mix=3x40\n"
              "TRANSFER: 10 uL from B1:D1 to C1:D1 using left class=dmso mix=3x40\n"),
    dict(id="BM_15", title="Serum aliquoting", fmt="sop", expect="TIP_REUSE_CONTAMINATION",
         mutate=("to C1:A1-A6 using left class=serum", "to C1:A1-A6 using left class=serum tip=once"),
         text="NAME: Serum aliquots\nTRASH: A3\n" + TIPS200 +
              "DECK: B1 opentrons_15_tuberack_falcon_15ml_conical serum [A1=8000 (pooled serum)]\n"
              "DECK: B2 nest_12_reservoir_15ml diluent [A1=6000 (assay diluent)]\n"
              "DECK: C1 nest_96_wellplate_2ml_deep aliquot plate\n"
              "PIPETTE: left flex_1channel_1000 tips=A2\n"
              "TRANSFER: 200 uL from B2:A1 to C1:A1-A6 using left tip=once\n"
              "TRANSFER: 100 uL from B1:A1 to C1:A1-A6 using left class=serum\n"),
    dict(id="BM_16", title="Hit-picking (CSV worklist)", fmt="csv", expect="UNKNOWN_WELL",
         mutate=("B1:D7,C1:A4", "B1:I7,C1:A4"),
         text="#! NAME: Hit picking\n#! TRASH: A3\n#! DECK: A1 opentrons_flex_96_tiprack_50ul tips\n"
              "#! DECK: B1 corning_96_wellplate_360ul_flat source plate [A1-H12=100 (library compounds)]\n"
              "#! DECK: C1 corning_96_wellplate_360ul_flat hit plate\n"
              "#! PIPETTE: left flex_1channel_50 tips=A1\n"
              "source,dest,volume_ul\n"
              "B1:A3,C1:A1,20\nB1:C9,C1:A2,20\nB1:F2,C1:A3,20\nB1:D7,C1:A4,20\nB1:H11,C1:A5,20\n"),
    dict(id="BM_17", title="96-channel plate stamp", fmt="sop", expect="MULTICHANNEL_INCOMPATIBLE_LABWARE",
         mutate=("DECK: C1 corning_96_wellplate_360ul_flat", "DECK: C1 opentrons_24_tuberack_nest_1.5ml_snapcap"),
         text="NAME: 96-channel stamp\nTRASH: A3\nDECK: A2 opentrons_flex_96_tiprack_200ul tips\n"
              "DECK: B1 nest_1_reservoir_195ml buffer [A1=60000 (assay buffer)]\n"
              "DECK: C1 corning_96_wellplate_360ul_flat assay plate\n"
              "PIPETTE: left flex_96channel_1000 tips=A2\n"
              "TRANSFER: 150 uL from B1:A1 to C1:A1 using left\n"),
    dict(id="BM_18", title="384-well assay fill (8-channel)", fmt="sop", expect="MULTICHANNEL_ROW_MISALIGNMENT",
         mutate=("to C1:A1-A4", "to C1:C1-C4"),
         text="NAME: 384-well fill\nTRASH: A3\n" + TIPS50 +
              "DECK: B1 nest_12_reservoir_15ml reagents [A1=8000 (detection reagent)]\n"
              "DECK: C1 corning_384_wellplate_112ul_flat assay plate\n"
              "PIPETTE: right flex_8channel_50 tips=A1\n"
              "TRANSFER: 25 uL from B1:A1 to C1:A1-A4 using right tip=once\n"
              "TRANSFER: 25 uL from B1:A1 to C1:B1-B4 using right tip=once\n"),
    dict(id="BM_19", title="Heater-shaker resuspension", fmt="sop", expect="SHAKE_SPEED_OUT_OF_RANGE",
         mutate=("SHAKE: D1 1500rpm", "SHAKE: D1 5000rpm"),
         text="NAME: Bead resuspension\nTRASH: A3\n" + TIPS1000 +
              "DECK: B1 nest_12_reservoir_15ml buffer [A1=10000 (resuspension buffer)]\n"
              "MODULE: D1 heaterShakerModuleV1\nDECK: D1 nest_96_wellplate_2ml_deep sample plate\n"
              "PIPETTE: left flex_8channel_1000 tips=A2\n"
              "TRANSFER: 500 uL from B1:A1 to D1:A1-A2 using left\n"
              "SHAKE: D1 1500rpm 2min\n"),
    dict(id="BM_20", title="Existing Opentrons Python script", fmt="py", expect="STAGING_SLOT_UNREACHABLE",
         mutate=('"nest_12_reservoir_15ml", "B1"', '"nest_12_reservoir_15ml", "B4"'),
         text='from opentrons import protocol_api\n'
              'metadata = {"protocolName": "Hand-written Flex protocol"}\n'
              'requirements = {"robotType": "Flex", "apiLevel": "2.19"}\n\n'
              'def run(ctx):\n'
              '    trash = ctx.load_trash_bin("A3")\n'
              '    tips = ctx.load_labware("opentrons_flex_96_tiprack_200ul", "A2")\n'
              '    res = ctx.load_labware("nest_12_reservoir_15ml", "B1")\n'
              '    plate = ctx.load_labware("corning_96_wellplate_360ul_flat", "C1")\n'
              '    p = ctx.load_instrument("flex_1channel_1000", "left", tip_racks=[tips])\n'
              '    buf = ctx.define_liquid(name="buffer", description="PBS", display_color="#0000FF")\n'
              '    res["A1"].load_liquid(liquid=buf, volume=5000)\n'
              '    p.transfer(100, res["A1"], [plate["A1"], plate["A2"], plate["A3"]], new_tip="always")\n'),
]


@dataclass
class BenchmarkResult:
    id: str
    title: str
    clean_ok: bool
    compiled: bool
    bug_caught: bool
    simulated: Optional[bool]
    tips_match: Optional[bool]
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.clean_ok and self.compiled and self.bug_caught and self.simulated is not False \
            and self.tips_match is not False


def _simulate(script: str):
    """Run Opentrons' official simulator; return (ok, tip_pickups, error)."""
    from opentrons import simulate  # imported lazily: optional dependency
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(script)
        path = f.name
    try:
        with open(path) as fh:
            runlog, _ = simulate.simulate(fh, file_name=os.path.basename(path))
        pickups = 0

        def walk(entries):
            nonlocal pickups
            for e in entries:
                if str(e.get("payload", {}).get("text", "")).startswith("Picking up tip"):
                    pickups += 1
                walk(e.get("logs", []))
        walk(runlog)
        return True, pickups, ""
    except Exception as e:  # noqa: BLE001 - report any simulator failure
        return False, None, f"{type(e).__name__}: {e}"
    finally:
        os.unlink(path)


def run_benchmarks(simulate: bool = False) -> List[BenchmarkResult]:
    results = []
    for bm in BENCHMARKS:
        ext = {"sop": "protocol.txt", "csv": "worklist.csv", "py": "protocol.py"}[bm["fmt"]]
        spec = detect_and_parse(bm["text"], ext)
        r = lint(spec)
        clean_ok = r.passed and not r.warnings
        detail = "; ".join(f"{i.code}: {i.message}" for i in r.issues if i.severity != "INFO") if not clean_ok else ""
        compiled, script = False, ""
        if r.passed:
            script = compile_protocol(spec, r)
            compiled = True
        old, new = bm["mutate"]
        assert old in bm["text"], f"{bm['id']}: mutation anchor missing"
        bug_spec = detect_and_parse(bm["text"].replace(old, new, 1), ext)
        bug_codes = {i.code for i in lint(bug_spec).issues}
        caught = bm["expect"] in bug_codes
        if not caught:
            detail += f" expected {bm['expect']}, got {sorted(bug_codes)}"
        sim_ok = tips_match = None
        if simulate and compiled:
            sim_ok, pickups, err = _simulate(script)
            if sim_ok:
                tips_match = pickups == r.tip_pickups
                if not tips_match:
                    detail += f" tip pickups: simulator {pickups}, ProtocolLint {r.tip_pickups}"
            else:
                detail += " simulator: " + err
        results.append(BenchmarkResult(bm["id"], bm["title"], clean_ok, compiled, caught, sim_ok, tips_match,
                                       detail.strip()))
    return results


def benchmark_by_id(bid: str) -> dict:
    return next(b for b in BENCHMARKS if b["id"] == bid)
