"""Opentrons Flex hardware model: deck slots, pipettes, modules, liquid classes, wells."""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .labware_catalog import LABWARE

ROWS = "ABCD"
WORKING_SLOTS = [f"{r}{c}" for r in ROWS for c in (1, 2, 3)]
STAGING_SLOTS = [f"{r}4" for r in ROWS]
ALL_SLOTS = WORKING_SLOTS + STAGING_SLOTS
EDGE_SLOTS = [f"{r}{c}" for r in ROWS for c in (1, 3)]  # columns 1 and 3

# ---- pipettes -----------------------------------------------------------
PIPETTES: Dict[str, dict] = {
    "flex_1channel_50": {"channels": 1, "min_ul": 1.0, "max_ul": 50.0, "tips": [50]},
    "flex_1channel_1000": {"channels": 1, "min_ul": 5.0, "max_ul": 1000.0, "tips": [50, 200, 1000]},
    "flex_8channel_50": {"channels": 8, "min_ul": 1.0, "max_ul": 50.0, "tips": [50]},
    "flex_8channel_1000": {"channels": 8, "min_ul": 5.0, "max_ul": 1000.0, "tips": [50, 200, 1000]},
    "flex_96channel_1000": {"channels": 96, "min_ul": 5.0, "max_ul": 1000.0, "tips": [50, 200, 1000]},
}

# ---- modules ------------------------------------------------------------
MODULES: Dict[str, dict] = {
    "heaterShakerModuleV1": {"slots": EDGE_SLOTS, "temp": (37.0, 95.0), "rpm": (200, 3000),
                             "api_name": "heaterShakerModuleV1"},
    "temperatureModuleV2": {"slots": EDGE_SLOTS, "temp": (4.0, 95.0), "api_name": "temperature module gen2"},
    "thermocyclerModuleV2": {"slots": ["B1"], "occupies": ["A1", "B1"], "temp": (4.0, 99.0),
                             "api_name": "thermocyclerModuleV2"},
    "magneticBlockV1": {"slots": WORKING_SLOTS, "api_name": "magneticBlockV1"},
}
MODULE_ALIASES = {
    "heatershaker": "heaterShakerModuleV1", "heater-shaker": "heaterShakerModuleV1",
    "heater_shaker": "heaterShakerModuleV1", "temperature": "temperatureModuleV2",
    "tempdeck": "temperatureModuleV2", "temperaturemodule": "temperatureModuleV2",
    "thermocycler": "thermocyclerModuleV2", "magneticblock": "magneticBlockV1",
    "magnetic_block": "magneticBlockV1", "magblock": "magneticBlockV1",
}


def normalize_module(name: str) -> str:
    if name in MODULES:
        return name
    return MODULE_ALIASES.get(name.lower().replace(" ", ""), name)


def module_adapter(module_model: str, load_name: str) -> Optional[str]:
    """Adapter the Flex needs between a module and a labware, or None if it mounts directly."""
    if module_model == "heaterShakerModuleV1":
        if "2ml_deep" in load_name:
            return "opentrons_96_deep_well_adapter"
        if "pcr" in load_name:
            return "opentrons_96_pcr_adapter"
        if "wellplate" in load_name:
            return "opentrons_96_flat_bottom_adapter"
    if module_model == "temperatureModuleV2" and "pcr" in load_name:
        return "opentrons_96_well_aluminum_block"
    return None


# ---- liquid classes -----------------------------------------------------
LIQUID_CLASSES: Dict[str, dict] = {
    "aqueous": {"air_gap_frac": 0.0, "blow_out": False, "flow_scale": 1.0,
                "note": "Default buffers and water."},
    "volatile": {"air_gap_frac": 0.1, "blow_out": True, "flow_scale": 1.0,
                 "note": "Ethanol/methanol/IPA: air gap stops dripping; blow-out clears the tip."},
    "viscous": {"air_gap_frac": 0.0, "blow_out": True, "flow_scale": 0.25,
                "note": "Glycerol/DMSO/PEG: slow flow, then blow-out for full delivery."},
    "serum": {"air_gap_frac": 0.0, "blow_out": False, "flow_scale": 0.5,
              "note": "Serum/plasma/protein: moderate flow, no blow-out to avoid foaming."},
}
LIQUID_ALIASES = {"water": "aqueous", "buffer": "aqueous", "ethanol": "volatile", "etoh": "volatile",
                  "methanol": "volatile", "ipa": "volatile", "isopropanol": "volatile",
                  "glycerol": "viscous", "dmso": "viscous", "peg": "viscous",
                  "plasma": "serum", "protein": "serum"}


def normalize_liquid_class(name: str) -> str:
    n = (name or "aqueous").lower()
    return n if n in LIQUID_CLASSES else LIQUID_ALIASES.get(n, n)


def air_gap_for(step_air_gap: Optional[float], liquid_class: str, volume: float) -> float:
    if step_air_gap is not None:
        return float(step_air_gap)
    lc = LIQUID_CLASSES.get(liquid_class, LIQUID_CLASSES["aqueous"])
    if lc["air_gap_frac"] <= 0:
        return 0.0
    return round(min(10.0, max(1.0, volume * lc["air_gap_frac"])), 1)


# ---- wells ----------------------------------------------------------------
def labware_def(load_name: str) -> Optional[dict]:
    return LABWARE.get(load_name)


def wells_of(load_name: str) -> List[str]:
    d = labware_def(load_name)
    if not d:
        return []
    return [w for col in d["ordering"] for w in col]


def well_capacity(load_name: str, well: str) -> float:
    d = labware_def(load_name)
    if "well_volume_ul" in d:
        return float(d["well_volume_ul"])
    return float(d["well_volumes_ul"][well])


def split_loc(loc: str) -> Tuple[str, str]:
    if ":" not in loc:
        raise ValueError(f"location '{loc}' must look like SLOT:WELL (e.g. C1:A1)")
    slot, well = loc.split(":", 1)
    return slot.strip().upper(), well.strip().upper()


def well_row_col(well: str) -> Tuple[str, int]:
    return well[0], int(well[1:])


def channel_wells(load_name: str, well: str, channels: int) -> Tuple[List[str], Optional[str]]:
    """Wells physically touched when a pipette with ``channels`` targets ``well``.

    Returns (wells, error_code). Repeated wells (reservoir troughs) are listed once per tip.
    """
    d = labware_def(load_name)
    if channels == 1:
        return [well], None
    kind = d["kind"]
    ordering = d["ordering"]
    n_rows = len(ordering[0])
    if kind == "tubes":
        return [], "MULTICHANNEL_INCOMPATIBLE_LABWARE"
    if channels == 8:
        if n_rows == 1:  # reservoir trough: all 8 tips in the same well
            return [well] * 8, None
        row, col = well_row_col(well)
        if n_rows == 8:
            if row != "A":
                return [], "MULTICHANNEL_ROW_MISALIGNMENT"
            return [f"{r}{col}" for r in "ABCDEFGH"], None
        if n_rows == 16:
            if row not in "AB":
                return [], "MULTICHANNEL_ROW_MISALIGNMENT"
            letters = "ABCDEFGHIJKLMNOP"
            start = letters.index(row)
            return [f"{letters[start + 2 * i]}{col}" for i in range(8)], None
        return [], "MULTICHANNEL_INCOMPATIBLE_LABWARE"
    if channels == 96:
        if well != "A1":
            return [], "MULTICHANNEL_ROW_MISALIGNMENT"
        if n_rows == 1:
            cols = [c[0] for c in ordering]
            if len(cols) == 1:
                return cols * 96, None
            if len(cols) == 12:
                return [w for w in cols for _ in range(8)], None
        if n_rows == 8 and len(ordering) == 12:
            return [w for c in ordering for w in c], None
        return [], "MULTICHANNEL_INCOMPATIBLE_LABWARE"
    return [], "UNKNOWN_PIPETTE"


def expand_well_range(load_name: Optional[str], spec: str) -> List[str]:
    """Expand 'A1-A12' (row), 'A1-H1' (column) or 'A1-H12' (block). Single wells pass through."""
    spec = spec.strip().upper()
    if "-" not in spec:
        return [spec]
    a, b = spec.split("-", 1)
    ra, ca = well_row_col(a)
    rb, cb = well_row_col(b)
    letters = "ABCDEFGHIJKLMNOP"
    rows = letters[letters.index(ra): letters.index(rb) + 1]
    out = []
    for c in range(ca, cb + 1):
        for r in rows:
            out.append(f"{r}{c}")
    if ra == rb:  # row-wise range reads left to right
        out = [f"{ra}{c}" for c in range(ca, cb + 1)]
    return out
