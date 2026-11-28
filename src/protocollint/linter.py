"""Physical and fluidic pre-flight simulation for Opentrons Flex protocols.

The linter replays every step in order, tracking the microlitres in every well
and the tips in every rack, and reports issues before anything touches a robot.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple

from . import hardware as hw
from .schema import ProtocolSpec, Step

ERROR, WARNING, INFO = "ERROR", "WARNING", "INFO"

RULES = {
    "MISSING_TRASH": "No trash bin is loaded; tips cannot be dropped.",
    "INVALID_SLOT": "Slot name is not on the Flex deck, or not allowed for this item.",
    "DECK_CONFLICT": "Two items occupy the same deck slot.",
    "STAGING_SLOT_UNREACHABLE": "Pipettes cannot reach column-4 staging slots.",
    "UNKNOWN_LABWARE": "Labware load name is not in the ProtocolLint catalog.",
    "UNKNOWN_WELL": "Well does not exist on that labware.",
    "UNKNOWN_PIPETTE": "Pipette model or mount is not recognised.",
    "UNKNOWN_MODULE": "Module model is not recognised or missing at that slot.",
    "UNKNOWN_LIQUID_CLASS": "Liquid class is not recognised.",
    "TIPRACK_INCOMPATIBLE": "Tip rack is missing, not a tip rack, or the wrong size for the pipette.",
    "PIPETTE_MIN_VOL": "Volume is below the pipette's minimum.",
    "PIPETTE_MAX_VOL_SPLIT": "Volume exceeds one tip, so the transfer is split into several aspirations.",
    "DEAD_VOLUME_UNDERFLOW": "Source well would be drawn below its dead volume.",
    "UNDECLARED_SOURCE_VOLUME": "Source well has no declared starting volume, so depletion is not checked.",
    "WELL_OVERFLOW": "Destination well would exceed its capacity.",
    "TIP_RACK_EXHAUSTED": "Not enough tips loaded for the protocol.",
    "TIP_REUSE_CONTAMINATION": "A reused tip touches liquid in a destination, then returns to the source.",
    "MULTICHANNEL_ROW_MISALIGNMENT": "Multi-channel pipette must target row A (or A/B on 384-well plates).",
    "MULTICHANNEL_INCOMPATIBLE_LABWARE": "This labware cannot be used with a multi-channel pipette.",
    "VOLATILE_NO_AIR_GAP": "Volatile liquid transferred without an air gap will drip.",
    "MIX_VOLUME_EXCEEDS_WELL": "Mix volume is larger than the liquid in the well.",
    "MODULE_TEMP_OUT_OF_RANGE": "Requested temperature is outside the module's range.",
    "SHAKE_SPEED_OUT_OF_RANGE": "Requested shake speed is outside 200-3000 rpm.",
    "UNSUPPORTED_TIP_MODE": "Only new_tip 'always' or 'once' is supported.",
    "UNSUPPORTED_STEP": "Step type is not supported.",
    "IMPORT_NOT_MODELLED": "Part of an imported Python script could not be simulated.",
}


@dataclass
class Issue:
    severity: str
    code: str
    message: str
    step_id: str = ""
    fix: str = ""
    line: Optional[int] = None


@dataclass
class LintResult:
    spec_name: str
    issues: List[Issue] = field(default_factory=list)
    tips_used: Dict[str, int] = field(default_factory=dict)  # by pipette mount
    tips_available: Dict[str, int] = field(default_factory=dict)
    final_volumes_ul: Dict[str, float] = field(default_factory=dict)  # "SLOT:WELL" -> uL
    aspirations: int = 0
    tip_pickups: int = 0

    @property
    def errors(self) -> List[Issue]:
        return [i for i in self.issues if i.severity == ERROR]

    @property
    def warnings(self) -> List[Issue]:
        return [i for i in self.issues if i.severity == WARNING]

    @property
    def passed(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {
            "spec_name": self.spec_name, "passed": self.passed,
            "errors": len(self.errors), "warnings": len(self.warnings),
            "issues": [asdict(i) for i in self.issues],
            "tips_used": self.tips_used, "tips_available": self.tips_available,
            "final_volumes_ul": self.final_volumes_ul, "aspirations": self.aspirations,
            "tip_pickups": self.tip_pickups,
        }


def _fmt(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


class _Linter:
    def __init__(self, spec: ProtocolSpec):
        self.spec = spec
        self.r = LintResult(spec_name=spec.name)
        self.vol: Dict[str, float] = {}        # tracked wells
        self.untracked_warned: set = set()
        self.rack_used: Dict[str, int] = {}    # rack slot -> tips consumed (column-major)
        self.bad_labware: set = set()

    def add(self, sev, code, msg, step: Optional[Step] = None, fix=""):
        self.r.issues.append(Issue(sev, code, msg, step.id if step else "", fix,
                                   step.line if step else None))

    # ---- deck ------------------------------------------------------------
    def check_deck(self):
        s = self.spec
        occupied: Dict[str, str] = {}

        def occupy(slot, what):
            if slot in occupied:
                self.add(ERROR, "DECK_CONFLICT", f"Slot {slot} holds both {occupied[slot]} and {what}.",
                         fix=f"Move {what} to a free slot.")
            else:
                occupied[slot] = what

        if not s.trash_slot:
            self.add(ERROR, "MISSING_TRASH", RULES["MISSING_TRASH"], fix="Add 'TRASH: A3' (any column 1 or 3 slot).")
        elif s.trash_slot not in hw.EDGE_SLOTS:
            self.add(ERROR, "INVALID_SLOT", f"Trash bin slot {s.trash_slot} must be in column 1 or 3.",
                     fix="Use A3, the Flex default.")
        else:
            occupy(s.trash_slot, "trash bin")

        module_slots = {}
        for m in s.modules:
            m.model = hw.normalize_module(m.model)
            info = hw.MODULES.get(m.model)
            if not info:
                self.add(ERROR, "UNKNOWN_MODULE", f"Unknown module '{m.model}'.",
                         fix="Use heaterShakerModuleV1, temperatureModuleV2, thermocyclerModuleV2 or magneticBlockV1.")
                continue
            if m.slot not in info["slots"]:
                self.add(ERROR, "INVALID_SLOT", f"{m.model} cannot go in slot {m.slot}.",
                         fix=f"Allowed slots: {', '.join(info['slots'])}.")
            for sl in info.get("occupies", [m.slot]):
                occupy(sl, m.model)
            module_slots[m.slot] = m.model  # labware may sit on the module's own slot only

        seen_lw: Dict[str, str] = {}
        for lw in s.labware:
            if lw.slot not in hw.ALL_SLOTS:
                self.add(ERROR, "INVALID_SLOT", f"Labware '{lw.label or lw.load_name}' is in unknown slot {lw.slot}.",
                         fix="Flex slots are A1-D3 (plus A4-D4 staging).")
            if hw.labware_def(lw.load_name) is None:
                self.add(ERROR, "UNKNOWN_LABWARE", f"Unknown labware '{lw.load_name}' in {lw.slot}.",
                         fix="Use a load name from the Opentrons Labware Library that ProtocolLint knows (see `protocollint --list-labware`).")
                self.bad_labware.add(lw.slot)
            if lw.slot in seen_lw:
                self.add(ERROR, "DECK_CONFLICT", f"Slot {lw.slot} holds both {seen_lw[lw.slot]} and {lw.load_name}.",
                         fix=f"Move {lw.load_name} to a free slot.")
            seen_lw[lw.slot] = lw.load_name
            if lw.slot in module_slots:
                continue  # labware sits on the module
            occupy(lw.slot, lw.load_name)
        for lw in s.labware:
            if lw.slot in self.bad_labware:
                continue
            valid = set(hw.wells_of(lw.load_name))
            for well, v in lw.initial_volumes_ul.items():
                if well not in valid:
                    self.add(ERROR, "UNKNOWN_WELL", f"Well {well} does not exist on {lw.load_name} ({lw.slot}).")
                    continue
                cap = hw.well_capacity(lw.load_name, well)
                if v > cap:
                    self.add(ERROR, "WELL_OVERFLOW",
                             f"{lw.slot}:{well} starts with {_fmt(v)} uL but holds at most {_fmt(cap)} uL.",
                             fix=f"Reduce the starting volume by {_fmt(v - cap)} uL.")
                self.vol[f"{lw.slot}:{well}"] = float(v)

    def check_pipettes(self):
        s = self.spec
        mounts = [p.mount for p in s.pipettes]
        for p in s.pipettes:
            info = hw.PIPETTES.get(p.model)
            if not info or p.mount not in ("left", "right"):
                self.add(ERROR, "UNKNOWN_PIPETTE", f"Pipette '{p.model}' on mount '{p.mount}' is not recognised.",
                         fix=f"Use one of: {', '.join(hw.PIPETTES)} on left/right.")
                continue
            if info["channels"] == 96 and len(mounts) > 1:
                self.add(ERROR, "DECK_CONFLICT", "The 96-channel pipette occupies both mounts.",
                         fix="Remove the other pipette.")
            if not p.tiprack_slots:
                self.add(ERROR, "TIPRACK_INCOMPATIBLE", f"{p.model} ({p.mount}) has no tip racks.",
                         fix="Add tips=<slot> to the PIPETTE line.")
            for slot in p.tiprack_slots:
                lw = s.labware_at(slot)
                if lw is None or slot in self.bad_labware:
                    self.add(ERROR, "TIPRACK_INCOMPATIBLE", f"No tip rack is loaded in {slot} for {p.model}.",
                             fix=f"Add 'DECK: {slot} opentrons_flex_96_tiprack_{max(info['tips'])}ul tips'.")
                    continue
                d = hw.labware_def(lw.load_name)
                if d["kind"] != "tiprack":
                    self.add(ERROR, "TIPRACK_INCOMPATIBLE", f"{slot} holds {lw.load_name}, not a tip rack.")
                elif d["tip_volume_ul"] not in info["tips"]:
                    self.add(ERROR, "TIPRACK_INCOMPATIBLE",
                             f"{p.model} cannot use {int(d['tip_volume_ul'])} uL tips ({slot}).",
                             fix=f"Use {', '.join(str(t) for t in info['tips'])} uL Flex tips.")
                if slot in hw.STAGING_SLOTS:
                    self.add(ERROR, "STAGING_SLOT_UNREACHABLE", f"Tip rack in staging slot {slot} cannot be reached.",
                             fix="Move the tip rack to a slot in columns 1-3.")
                self.rack_used.setdefault(slot, 0)
            self.r.tips_available[p.mount] = 96 * len(p.tiprack_slots)
            self.r.tips_used[p.mount] = 0

    # ---- helpers -----------------------------------------------------------
    def pipette_limits(self, mount) -> Tuple[Optional[dict], float, float]:
        p = self.spec.pipette(mount)
        if not p or p.model not in hw.PIPETTES:
            return None, 0, 0
        info = hw.PIPETTES[p.model]
        tip = None
        for slot in p.tiprack_slots:
            lw = self.spec.labware_at(slot)
            d = hw.labware_def(lw.load_name) if lw else None
            if d and d["kind"] == "tiprack":
                tip = d["tip_volume_ul"]
                break
        eff_max = min(info["max_ul"], tip or info["max_ul"])
        return info, info["min_ul"], eff_max

    def pick_up(self, mount, channels, step) -> bool:
        self.r.tip_pickups += 1
        p = self.spec.pipette(mount)
        for slot in p.tiprack_slots:
            if slot not in self.rack_used:
                continue
            u = self.rack_used[slot]
            if channels == 1 and u < 96:
                self.rack_used[slot] = u + 1
                break
            if channels == 8:
                start = math.ceil(u / 8) * 8
                if start + 8 <= 96:
                    self.rack_used[slot] = start + 8
                    break
            if channels == 96 and u == 0:
                self.rack_used[slot] = 96
                break
        else:
            self.r.tips_used[mount] = self.r.tips_used.get(mount, 0) + channels
            self._tip_short[mount] = self._tip_short.get(mount, 0) + channels
            return False
        self.r.tips_used[mount] = self.r.tips_used.get(mount, 0) + channels
        return True

    def resolve(self, loc: str, step: Step):
        try:
            slot, well = hw.split_loc(loc)
        except ValueError as e:
            self.add(ERROR, "UNKNOWN_WELL", str(e), step)
            return None
        lw = self.spec.labware_at(slot)
        if lw is None:
            self.add(ERROR, "UNKNOWN_WELL", f"No labware in slot {slot} (location {loc}).", step,
                     fix=f"Add a DECK line for {slot}.")
            return None
        if slot in self.bad_labware:
            return None
        if well not in hw.wells_of(lw.load_name):
            self.add(ERROR, "UNKNOWN_WELL", f"Well {well} does not exist on {lw.load_name} ({slot}).", step)
            return None
        if hw.labware_def(lw.load_name)["kind"] == "tiprack":
            self.add(ERROR, "UNKNOWN_WELL", f"{slot} is a tip rack and cannot hold liquid.", step)
            return None
        if slot in hw.STAGING_SLOTS:
            self.add(ERROR, "STAGING_SLOT_UNREACHABLE", f"{loc} is in a staging slot pipettes cannot reach.", step,
                     fix="Move this labware to columns 1-3.")
            return None
        return slot, well, lw

    def dead_volume(self, lw) -> float:
        if lw.dead_volume_ul is not None:
            return float(lw.dead_volume_ul)
        return float(hw.labware_def(lw.load_name)["dead_volume_ul"])

    # ---- steps -------------------------------------------------------------
    def run(self) -> LintResult:
        self._tip_short: Dict[str, int] = {}
        for note in self.spec.import_notes:
            self.add(WARNING, "IMPORT_NOT_MODELLED", note,
                     fix="Check this part of the script by hand; ProtocolLint did not simulate it.")
        self.check_deck()
        self.check_pipettes()
        for step in self.spec.steps:
            if step.kind == "transfer":
                self.transfer(step)
            elif step.kind in ("set_temperature", "shake"):
                self.module_step(step)
            elif step.kind == "delay":
                pass
            else:
                self.add(ERROR, "UNSUPPORTED_STEP", f"Step type '{step.kind}' is not supported.", step)
        for mount, short in self._tip_short.items():
            avail = self.r.tips_available.get(mount, 0)
            racks = math.ceil(short / 96)
            self.add(ERROR, "TIP_RACK_EXHAUSTED",
                     f"The {mount} pipette needs {self.r.tips_used[mount]} tips but only {avail} are loaded.",
                     fix=f"Add {racks} more tip rack{'s' if racks > 1 else ''} or reuse tips with new_tip=once where safe.")
        self.r.final_volumes_ul = {k: round(v, 2) for k, v in sorted(self.vol.items())}
        return self.r

    def module_step(self, step: Step):
        m = self.spec.module_at(step.module_slot)
        if m is None:
            self.add(ERROR, "UNKNOWN_MODULE", f"No module in slot {step.module_slot}.", step)
            return
        info = hw.MODULES.get(m.model, {})
        if step.kind == "set_temperature":
            if "temp" not in info:
                self.add(ERROR, "UNKNOWN_MODULE", f"{m.model} cannot set temperature.", step)
                return
            lo, hi = info["temp"]
            if step.celsius is None or not (lo <= step.celsius <= hi):
                self.add(ERROR, "MODULE_TEMP_OUT_OF_RANGE",
                         f"{m.model} accepts {_fmt(lo)}-{_fmt(hi)} °C, requested {step.celsius} °C.", step,
                         fix=f"Choose a temperature between {_fmt(lo)} and {_fmt(hi)} °C.")
        if step.kind == "shake":
            if m.model != "heaterShakerModuleV1":
                self.add(ERROR, "UNKNOWN_MODULE", f"{m.model} in {m.slot} cannot shake.", step)
                return
            lo, hi = info["rpm"]
            if step.rpm is None or not (lo <= step.rpm <= hi):
                self.add(ERROR, "SHAKE_SPEED_OUT_OF_RANGE",
                         f"Heater-Shaker accepts {lo}-{hi} rpm, requested {step.rpm}.", step)
            if not step.seconds or step.seconds <= 0:
                self.add(ERROR, "SHAKE_SPEED_OUT_OF_RANGE", "Shake needs a positive duration.", step)

    def transfer(self, step: Step):
        info, vmin, vmax = self.pipette_limits(step.pipette)
        if info is None:
            self.add(ERROR, "UNKNOWN_PIPETTE", f"No pipette on mount '{step.pipette}'.", step)
            return
        step.liquid_class = hw.normalize_liquid_class(step.liquid_class)
        if step.liquid_class not in hw.LIQUID_CLASSES:
            self.add(ERROR, "UNKNOWN_LIQUID_CLASS", f"Unknown liquid class '{step.liquid_class}'.", step,
                     fix=f"Use one of: {', '.join(hw.LIQUID_CLASSES)}.")
            return
        if step.new_tip not in ("always", "once"):
            self.add(ERROR, "UNSUPPORTED_TIP_MODE", f"new_tip='{step.new_tip}' is not supported.", step,
                     fix="Use tip=once to reuse one tip for the whole step.")
            return
        channels = info["channels"]
        v = float(step.volume_ul)
        model = self.spec.pipette(step.pipette).model
        if v < vmin:
            alt = "flex_1channel_50" if channels == 1 else "flex_8channel_50"
            fix = (f"Raise the volume to at least {_fmt(vmin)} uL" +
                   (f" or switch to {alt} (1-50 uL)." if vmin > 1 else ", or pre-dilute the reagent and transfer more of it."))
            self.add(ERROR, "PIPETTE_MIN_VOL",
                     f"{_fmt(v)} uL is below the {_fmt(vmin)} uL minimum of {model}.", step, fix=fix)
            return
        air = hw.air_gap_for(step.air_gap_ul, step.liquid_class, v)
        if step.liquid_class == "volatile" and air <= 0:
            self.add(WARNING, "VOLATILE_NO_AIR_GAP", RULES["VOLATILE_NO_AIR_GAP"], step,
                     fix="Remove air_gap=0 so ProtocolLint applies a 10% air gap.")
        chunk_max = vmax - air
        n_chunks = max(1, math.ceil(v / chunk_max - 1e-9))
        chunk = v / n_chunks
        if n_chunks > 1:
            self.add(INFO, "PIPETTE_MAX_VOL_SPLIT",
                     f"{_fmt(v)} uL exceeds the {_fmt(chunk_max)} uL a tip can carry; split into {n_chunks} x {_fmt(chunk)} uL.",
                     step, fix="Use larger tips or a larger pipette to cut run time." if vmax < 1000 else "")
            if chunk < vmin:
                self.add(ERROR, "PIPETTE_MIN_VOL", f"Split volume {_fmt(chunk)} uL is below the minimum.", step)
                return

        src = self.resolve(step.source, step)
        if src is None:
            return
        s_slot, s_well, s_lw = src
        s_wells, err = hw.channel_wells(s_lw.load_name, s_well, channels)
        if err:
            self.add(ERROR, err, f"{model} cannot aspirate from {step.source} on {s_lw.load_name}.", step,
                     fix="Target row A wells with multi-channel pipettes." if err.endswith("MISALIGNMENT") else
                     "Use a plate or reservoir with multi-channel pipettes.")
            return
        dests = []
        for d in step.dests:
            res = self.resolve(d, step)
            if res is None:
                return
            d_slot, d_well, d_lw = res
            d_wells, err = hw.channel_wells(d_lw.load_name, d_well, channels)
            if err:
                self.add(ERROR, err, f"{model} cannot dispense into {d} on {d_lw.load_name}.", step,
                         fix="Target row A wells with multi-channel pipettes." if err.endswith("MISALIGNMENT") else
                         "Use a plate or reservoir with multi-channel pipettes.")
                return
            dests.append((d_slot, d_wells, d_lw))

        dead = self.dead_volume(s_lw)
        need_total = {}  # source well -> total drawn this step
        for w in s_wells:
            need_total[w] = need_total.get(w, 0) + v * len(dests)
        underflow_reported = False
        contamination_reported = False
        overflow_reported = set()
        tip_on = False
        total_ops = len(dests) * n_chunks
        op = 0
        for d_slot, d_wells, d_lw in dests:
            for _ in range(n_chunks):
                op += 1
                if step.new_tip == "always" or not tip_on:
                    self.pick_up(step.pipette, channels, step)
                    tip_on = True
                # aspirate
                self.r.aspirations += 1
                for w in s_wells:
                    key = f"{s_slot}:{w}"
                    if key not in self.vol:
                        if key not in self.untracked_warned:
                            self.untracked_warned.add(key)
                            self.add(WARNING, "UNDECLARED_SOURCE_VOLUME",
                                     f"{key} has no declared starting volume; depletion is not checked.", step,
                                     fix=f"Declare it on the DECK line, e.g. [{w}=1000].")
                        continue
                    self.vol[key] -= chunk
                    if self.vol[key] < dead - 1e-6 and not underflow_reported:
                        underflow_reported = True
                        start = s_lw.initial_volumes_ul.get(w, 0.0)
                        total_need = sum(need_total.values()) if len(set(s_wells)) == 1 else need_total[w]
                        short = dead - self.vol[key]
                        self.add(ERROR, "DEAD_VOLUME_UNDERFLOW",
                                 f"{key} drops to {_fmt(max(self.vol[key], 0))} uL, below its {_fmt(dead)} uL dead volume "
                                 f"(this step draws {_fmt(total_need)} uL).", step,
                                 fix=f"Add at least {_fmt(short + (total_ops - op) * chunk * s_wells.count(w))} uL more to {key} "
                                     f"(declared start {_fmt(start)} uL).")
                # dispense
                for w in d_wells:
                    key = f"{d_slot}:{w}"
                    before = self.vol.get(key, 0.0)
                    if (step.new_tip == "once" and before > 0 and op < total_ops and not contamination_reported):
                        contamination_reported = True
                        self.add(WARNING, "TIP_REUSE_CONTAMINATION",
                                 f"With tip=once, the tip dispenses into {key} (already {_fmt(before)} uL) "
                                 f"and then returns to source {step.source}.", step,
                                 fix="Use tip=always, or dispense into empty wells only.")
                    self.vol[key] = before + chunk
                    cap = hw.well_capacity(d_lw.load_name, w)
                    if self.vol[key] > cap + 1e-6 and key not in overflow_reported:
                        overflow_reported.add(key)
                        self.add(ERROR, "WELL_OVERFLOW",
                                 f"{key} would hold {_fmt(self.vol[key])} uL but its capacity is {_fmt(cap)} uL.", step,
                                 fix=f"Reduce the volume into {key} by at least {_fmt(self.vol[key] - cap)} uL, "
                                     f"or use labware with larger wells.")
            if step.mix_after:
                reps, mv = step.mix_after
                if mv < vmin:
                    self.add(ERROR, "PIPETTE_MIN_VOL", f"Mix volume {_fmt(mv)} uL is below the {_fmt(vmin)} uL minimum.", step)
                elif mv > vmax:
                    self.add(ERROR, "WELL_OVERFLOW", f"Mix volume {_fmt(mv)} uL exceeds the {_fmt(vmax)} uL tip.", step)
                else:
                    lowest = min(self.vol.get(f"{d_slot}:{w}", 0) for w in d_wells)
                    if mv > lowest:
                        self.add(WARNING, "MIX_VOLUME_EXCEEDS_WELL",
                                 f"Mixing {_fmt(mv)} uL in wells holding {_fmt(lowest)} uL will aspirate air.", step,
                                 fix=f"Mix with at most {_fmt(lowest * 0.8)} uL.")


def lint(spec: ProtocolSpec) -> LintResult:
    """Run every ProtocolLint rule over ``spec``."""
    return _Linter(spec).run()
