"""Typed protocol specification used by every ProtocolLint stage.

A :class:`ProtocolSpec` is produced by the importers (SOP text, CSV worklist,
JSON, existing Opentrons Python) and consumed by the linter and compiler.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional
import hashlib
import json


@dataclass
class Labware:
    slot: str
    load_name: str
    label: str = ""
    initial_volumes_ul: Dict[str, float] = field(default_factory=dict)
    liquid_names: Dict[str, str] = field(default_factory=dict)
    dead_volume_ul: Optional[float] = None  # None -> catalog default


@dataclass
class Pipette:
    mount: str  # "left" | "right" (96-channel occupies both)
    model: str
    tiprack_slots: List[str] = field(default_factory=list)


@dataclass
class Module:
    slot: str
    model: str


@dataclass
class Step:
    """One protocol step.

    kind = "transfer": pipette, volume_ul, source, dests, new_tip, liquid_class, mix_after
    kind = "set_temperature": module_slot, celsius
    kind = "shake": module_slot, rpm, seconds
    kind = "delay": seconds
    """
    kind: str
    id: str = ""
    pipette: str = ""
    volume_ul: float = 0.0
    source: str = ""  # "SLOT:WELL"
    dests: List[str] = field(default_factory=list)
    new_tip: str = "always"  # always | once | never
    liquid_class: str = "aqueous"
    mix_after: Optional[List[float]] = None  # [repetitions, volume]
    air_gap_ul: Optional[float] = None
    module_slot: str = ""
    celsius: Optional[float] = None
    rpm: Optional[int] = None
    seconds: Optional[float] = None
    line: Optional[int] = None  # source line in the original input, if any


@dataclass
class ProtocolSpec:
    name: str = "Untitled protocol"
    robot: str = "Flex"
    api_level: str = "2.19"
    trash_slot: Optional[str] = None
    labware: List[Labware] = field(default_factory=list)
    pipettes: List[Pipette] = field(default_factory=list)
    modules: List[Module] = field(default_factory=list)
    steps: List[Step] = field(default_factory=list)
    source_format: str = "json"
    import_notes: List[str] = field(default_factory=list)  # parts of the input not modelled

    # ---- helpers -------------------------------------------------------
    def labware_at(self, slot: str) -> Optional[Labware]:
        for lw in self.labware:
            if lw.slot == slot:
                return lw
        return None

    def pipette(self, mount: str) -> Optional[Pipette]:
        for p in self.pipettes:
            if p.mount == mount:
                return p
        return None

    def module_at(self, slot: str) -> Optional[Module]:
        for m in self.modules:
            if m.slot == slot:
                return m
        return None

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("source_format", None)
        d.pop("import_notes", None)
        for s in d["steps"]:
            s.pop("line", None)
        return d

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True)

    def sha256(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def from_dict(cls, d: dict) -> "ProtocolSpec":
        spec = cls(
            name=d.get("name", "Untitled protocol"),
            robot=d.get("robot", "Flex"),
            api_level=str(d.get("api_level", "2.19")),
            trash_slot=d.get("trash_slot"),
        )
        for lw in d.get("labware", []):
            spec.labware.append(Labware(
                slot=lw["slot"], load_name=lw["load_name"], label=lw.get("label", ""),
                initial_volumes_ul={k: float(v) for k, v in lw.get("initial_volumes_ul", {}).items()},
                liquid_names=dict(lw.get("liquid_names", {})),
                dead_volume_ul=lw.get("dead_volume_ul"),
            ))
        for p in d.get("pipettes", []):
            spec.pipettes.append(Pipette(mount=p["mount"], model=p["model"],
                                         tiprack_slots=list(p.get("tiprack_slots", []))))
        for m in d.get("modules", []):
            spec.modules.append(Module(slot=m["slot"], model=m["model"]))
        for i, s in enumerate(d.get("steps", []), 1):
            known = {f for f in Step.__dataclass_fields__}
            kwargs = {k: v for k, v in s.items() if k in known}
            kwargs.setdefault("id", f"STEP_{i}")
            spec.steps.append(Step(**kwargs))
        return spec
