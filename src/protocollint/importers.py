"""Importers: plain-text SOP, CSV worklist, JSON spec, and existing Opentrons Python scripts."""
from __future__ import annotations

import ast
import csv
import io
import json
import re
from typing import List, Optional

from . import hardware as hw
from .schema import Labware, Module, Pipette, ProtocolSpec, Step


class ImportError_(ValueError):
    """Raised when an input cannot be parsed. Carries the 1-based line number if known."""

    def __init__(self, message: str, line: Optional[int] = None):
        self.line = line
        super().__init__(f"line {line}: {message}" if line else message)


# ---------------------------------------------------------------------------
# Plain-text SOP
# ---------------------------------------------------------------------------
SOP_HELP = """\
NAME: Bradford assay
TRASH: A3
DECK: A2 opentrons_flex_96_tiprack_200ul tips
DECK: B1 nest_12_reservoir_15ml reagents [A1=12000 (Bradford dye), A2=3000 (BSA standard)] dead=1000
DECK: C1 corning_96_wellplate_360ul_flat assay plate
PIPETTE: left flex_1channel_1000 tips=A2
MODULE: D1 heaterShakerModuleV1
TRANSFER: 150 uL from B1:A1 to C1:A1-H1 using left tip=once class=aqueous mix=3x50
TEMP: D1 37C
SHAKE: D1 500rpm 60s
DELAY: 5min
"""

_VOL_RE = re.compile(r"^([\d.]+)\s*(ul|µl|uL|μl|ml|mL)?$", re.I)


def _parse_volume(tok: str, line: int) -> float:
    m = _VOL_RE.match(tok.strip())
    if not m:
        raise ImportError_(f"cannot read volume '{tok}'", line)
    v = float(m.group(1))
    if (m.group(2) or "").lower() == "ml":
        v *= 1000
    return v


def _parse_seconds(tok: str, line: int) -> float:
    m = re.match(r"^([\d.]+)\s*(s|sec|secs|seconds|m|min|mins|minutes|h|hr|hours)?$", tok.strip(), re.I)
    if not m:
        raise ImportError_(f"cannot read duration '{tok}'", line)
    v = float(m.group(1))
    unit = (m.group(2) or "s").lower()
    if unit.startswith("m"):
        v *= 60
    elif unit.startswith("h"):
        v *= 3600
    return v


def _expand_dest(token: str, spec: ProtocolSpec, line: int) -> List[str]:
    try:
        slot, wells = hw.split_loc(token)
    except ValueError as e:
        raise ImportError_(str(e), line)
    lw = spec.labware_at(slot)
    return [f"{slot}:{w}" for w in hw.expand_well_range(lw.load_name if lw else None, wells)]


def _apply_sop_line(spec: ProtocolSpec, raw: str, n: int, step_prefix: str = "STEP") -> None:
    line = raw.split("#", 1)[0].strip()
    if not line:
        return
    if ":" not in line:
        raise ImportError_(f"expected 'KEY: value', got '{line}'", n)
    key, val = line.split(":", 1)
    key, val = key.strip().upper(), val.strip()

    if key == "NAME":
        spec.name = val
    elif key == "ROBOT":
        if val.lower() != "flex":
            raise ImportError_("only ROBOT: Flex is supported", n)
    elif key in ("API", "APILEVEL"):
        spec.api_level = val
    elif key == "TRASH":
        spec.trash_slot = val.upper()
    elif key == "DECK":
        vols, names = {}, {}
        bracket = re.search(r"\[(.*?)\]", val)
        if bracket:
            for part in bracket.group(1).split(","):
                part = part.strip()
                if not part:
                    continue
                m = re.match(r"^([A-P]\d{1,2}(?:-[A-P]\d{1,2})?)\s*=\s*([\d.]+\s*(?:ul|ml|µl)?)\s*(?:\((.*)\))?$", part, re.I)
                if not m:
                    raise ImportError_(f"cannot read well volume '{part}' (use A1=1000 (name))", n)
                v = _parse_volume(m.group(2), n)
                for w in hw.expand_well_range(None, m.group(1)):
                    vols[w] = v
                    if m.group(3):
                        names[w] = m.group(3).strip()
            val = (val[: bracket.start()] + val[bracket.end():]).strip()
        dead = None
        dm = re.search(r"\bdead=([\d.]+\s*(?:ul|ml)?)", val, re.I)
        if dm:
            dead = _parse_volume(dm.group(1), n)
            val = (val[: dm.start()] + val[dm.end():]).strip()
        parts = val.split()
        if len(parts) < 2:
            raise ImportError_("DECK needs a slot and a labware load name", n)
        spec.labware.append(Labware(slot=parts[0].upper(), load_name=parts[1], label=" ".join(parts[2:]),
                                    initial_volumes_ul=vols, liquid_names=names, dead_volume_ul=dead))
    elif key == "PIPETTE":
        parts = val.split()
        if len(parts) < 2:
            raise ImportError_("PIPETTE needs a mount and a model", n)
        tips = []
        for p in parts[2:]:
            if p.lower().startswith("tips="):
                tips = [t.strip().upper() for t in p.split("=", 1)[1].split(",") if t.strip()]
        spec.pipettes.append(Pipette(mount=parts[0].lower(), model=parts[1], tiprack_slots=tips))
    elif key == "MODULE":
        parts = val.split()
        if len(parts) < 2:
            raise ImportError_("MODULE needs a slot and a model", n)
        spec.modules.append(Module(slot=parts[0].upper(), model=hw.normalize_module(parts[1])))
    elif key == "TRANSFER":
        m = re.match(r"^(.+?)\s+from\s+(\S+)\s+to\s+(.+?)\s+using\s+(\S+)(.*)$", val, re.I)
        if not m:
            raise ImportError_("TRANSFER must read '<vol> from SLOT:WELL to SLOT:WELL[,..] using <mount> [options]'", n)
        vol = _parse_volume(m.group(1), n)
        dests = []
        for tok in m.group(3).split(","):
            dests += _expand_dest(tok.strip(), spec, n)
        step = Step(kind="transfer", id=f"{step_prefix}_{len(spec.steps) + 1}", pipette=m.group(4).lower(),
                    volume_ul=vol, source=m.group(2).upper(), dests=dests, line=n)
        for opt in m.group(5).split():
            k, _, v = opt.partition("=")
            k = k.lower()
            if k == "tip":
                step.new_tip = v.lower()
            elif k in ("class", "liquid"):
                step.liquid_class = v.lower()
            elif k == "mix":
                mm = re.match(r"^(\d+)x([\d.]+)", v, re.I)
                if not mm:
                    raise ImportError_("mix must look like mix=3x50", n)
                step.mix_after = [int(mm.group(1)), float(mm.group(2))]
            elif k in ("airgap", "air_gap"):
                step.air_gap_ul = _parse_volume(v, n)
            else:
                raise ImportError_(f"unknown TRANSFER option '{opt}'", n)
        spec.steps.append(step)
    elif key in ("TEMP", "TEMPERATURE"):
        parts = val.split(None, 1)
        if len(parts) != 2:
            raise ImportError_("TEMP needs a module slot and a temperature, e.g. TEMP: C3 4C", n)
        c = float(re.sub(r"[^\d.\-]", "", parts[1]))
        spec.steps.append(Step(kind="set_temperature", id=f"{step_prefix}_{len(spec.steps) + 1}",
                               module_slot=parts[0].upper(), celsius=c, line=n))
    elif key == "SHAKE":
        parts = val.split()
        if len(parts) != 3:
            raise ImportError_("SHAKE needs slot, speed and time, e.g. SHAKE: D1 1000rpm 60s", n)
        rpm = int(float(re.sub(r"[^\d.]", "", parts[1])))
        spec.steps.append(Step(kind="shake", id=f"{step_prefix}_{len(spec.steps) + 1}", module_slot=parts[0].upper(),
                               rpm=rpm, seconds=_parse_seconds(parts[2], n), line=n))
    elif key in ("DELAY", "WAIT", "INCUBATE"):
        spec.steps.append(Step(kind="delay", id=f"{step_prefix}_{len(spec.steps) + 1}",
                               seconds=_parse_seconds(val, n), line=n))
    else:
        raise ImportError_(f"unknown keyword '{key}'", n)


def parse_sop(text: str) -> ProtocolSpec:
    spec = ProtocolSpec(source_format="SOP")
    for n, raw in enumerate(text.splitlines(), 1):
        _apply_sop_line(spec, raw, n)
    return spec


# ---------------------------------------------------------------------------
# CSV worklist
# ---------------------------------------------------------------------------
def parse_csv_worklist(text: str, base: Optional[ProtocolSpec] = None) -> ProtocolSpec:
    """Hit-picking / cherry-picking worklist.

    Deck setup comes from ``base`` or from ``#!`` lines in SOP syntax at the top of the file.
    Required columns: source_slot, source_well, dest_slot, dest_well, volume_ul
    (or source/dest as SLOT:WELL). Optional: pipette, liquid_class, tip.
    """
    spec = base or ProtocolSpec(source_format="CSV")
    spec.source_format = "CSV"
    rows_text, header_line = [], None
    lines = text.splitlines()
    for n, raw in enumerate(lines, 1):
        s = raw.strip()
        if s.startswith("#!"):
            _apply_sop_line(spec, s[2:], n)
        elif s.startswith("#") or not s:
            continue
        else:
            if header_line is None:
                header_line = n
            rows_text.append((n, raw))
    if not rows_text:
        raise ImportError_("CSV has no header row")
    reader = csv.reader(io.StringIO("\n".join(r for _, r in rows_text)))
    rows = list(reader)
    header = [h.strip().lower() for h in rows[0]]

    def col(row, *names):
        for nm in names:
            if nm in header:
                idx = header.index(nm)
                return row[idx].strip() if idx < len(row) else ""
        return ""

    has_split = "source_slot" in header and "dest_slot" in header
    has_joined = "source" in header and "dest" in header
    if not (has_split or has_joined) or not ({"volume_ul", "volume"} & set(header)):
        raise ImportError_("CSV needs source_slot,source_well,dest_slot,dest_well,volume_ul "
                           "(or source,dest,volume_ul) columns", header_line)
    default_mount = spec.pipettes[0].mount if spec.pipettes else "left"
    for (n, _), row in zip(rows_text[1:], rows[1:]):
        if not any(c.strip() for c in row):
            continue
        if has_split:
            src = f"{col(row, 'source_slot').upper()}:{col(row, 'source_well').upper()}"
            dst = f"{col(row, 'dest_slot').upper()}:{col(row, 'dest_well').upper()}"
        else:
            src, dst = col(row, "source").upper(), col(row, "dest").upper()
        try:
            vol = float(col(row, "volume_ul", "volume"))
        except ValueError:
            raise ImportError_(f"bad volume in row: {row}", n)
        spec.steps.append(Step(kind="transfer", id=f"ROW_{n}", pipette=(col(row, "pipette") or default_mount).lower(),
                               volume_ul=vol, source=src, dests=[dst],
                               new_tip=(col(row, "tip") or "always").lower(),
                               liquid_class=(col(row, "liquid_class") or "aqueous").lower(), line=n))
    return spec


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------
def parse_json(text: str) -> ProtocolSpec:
    try:
        spec = ProtocolSpec.from_dict(json.loads(text))
    except (KeyError, TypeError, json.JSONDecodeError) as e:
        raise ImportError_(f"invalid ProtocolLint JSON: {e}")
    spec.source_format = "JSON"
    return spec


# ---------------------------------------------------------------------------
# Existing Opentrons Python scripts (static AST reading, never executed)
# ---------------------------------------------------------------------------
_PY_MODULE_NAMES = {
    "heatershakermodulev1": "heaterShakerModuleV1", "heater-shaker module gen1": "heaterShakerModuleV1",
    "temperature module gen2": "temperatureModuleV2", "temperaturemodulev2": "temperatureModuleV2",
    "thermocyclermodulev2": "thermocyclerModuleV2", "thermocycler module gen2": "thermocyclerModuleV2",
    "magneticblockv1": "magneticBlockV1",
}


def _const(node):
    return node.value if isinstance(node, ast.Constant) else None


def parse_opentrons_python(text: str) -> ProtocolSpec:
    """Statically read a Flex protocol. The script is parsed, never run.

    Understood: load_trash_bin, load_labware (deck, adapter, or module), load_module,
    load_instrument, define_liquid/load_liquid, and transfer()/distribute() with literal
    volumes and well["A1"] locations. Anything else is reported as not modelled.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        raise ImportError_(f"Python syntax error: {e.msg}", e.lineno)
    spec = ProtocolSpec(source_format="Opentrons Python")
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "metadata":
                    for k, v in zip(node.value.keys, node.value.values):
                        if _const(k) == "protocolName" and _const(v):
                            spec.name = _const(v)
                if isinstance(t, ast.Name) and t.id == "requirements":
                    for k, v in zip(node.value.keys, node.value.values):
                        if _const(k) == "apiLevel" and _const(v):
                            spec.api_level = str(_const(v))
    run_fn = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "run"), None)
    if run_fn is None:
        raise ImportError_("no run() function found")

    var_labware, var_module, var_pip, var_liquid = {}, {}, {}, {}

    def loc(node, line):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in var_labware:
            well = _const(node.slice)
            if isinstance(well, str):
                return f"{var_labware[node.value.id]}:{well.upper()}"
        return None

    def call_name(call):
        return call.func.attr if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) else None

    def kw(call, name, pos=None):
        for k in call.keywords:
            if k.arg == name:
                return k.value
        if pos is not None and len(call.args) > pos:
            return call.args[pos]
        return None

    def handle_labware_call(target, call, line):
        # unwrap mod.load_adapter(...).load_labware(...)
        base = call.func.value
        while isinstance(base, ast.Call) and call_name(base) == "load_adapter":
            base = base.func.value
        name = _const(kw(call, "load_name", 0))
        if isinstance(base, ast.Name) and base.id in var_module:
            slot = var_module[base.id]
        else:
            slot = _const(kw(call, "location", 1))
        if not (isinstance(name, str) and isinstance(slot, str)):
            spec.import_notes.append(f"line {line}: load_labware with non-literal arguments was skipped.")
            return
        label = _const(kw(call, "label", 2)) or ""
        spec.labware.append(Labware(slot=slot.upper(), load_name=name, label=label))
        if target:
            var_labware[target] = slot.upper()

    def iter_stmts(body):  # source order, including nested blocks
        for s in body:
            yield s
            for attr in ("body", "orelse", "finalbody"):
                yield from iter_stmts(getattr(s, attr, None) or [])

    for stmt in iter_stmts(run_fn.body):
        if not isinstance(stmt, (ast.Assign, ast.Expr)):
            if isinstance(stmt, (ast.For, ast.While, ast.If)):
                spec.import_notes.append(
                    f"line {stmt.lineno}: '{type(stmt).__name__.lower()}' block — loops and branches are not simulated.")
            continue
        call = stmt.value
        if not isinstance(call, ast.Call):
            continue
        target = stmt.targets[0].id if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name) else None
        name = call_name(call)
        line = stmt.lineno
        if name == "load_trash_bin":
            spec.trash_slot = str(_const(kw(call, "location", 0))).upper()
        elif name == "load_module":
            api = str(_const(kw(call, "module_name", 0)) or "")
            model = _PY_MODULE_NAMES.get(api.lower(), hw.normalize_module(api))
            slot = _const(kw(call, "location", 1)) or ("B1" if model == "thermocyclerModuleV2" else None)
            if slot:
                spec.modules.append(Module(slot=str(slot).upper(), model=model))
                if target:
                    var_module[target] = str(slot).upper()
        elif name == "load_labware":
            handle_labware_call(target, call, line)
        elif name == "load_instrument":
            model = _const(kw(call, "instrument_name", 0))
            mount = _const(kw(call, "mount", 1)) or "left"
            racks = kw(call, "tip_racks", 2)
            slots = [var_labware[e.id] for e in getattr(racks, "elts", []) if isinstance(e, ast.Name) and e.id in var_labware]
            spec.pipettes.append(Pipette(mount=str(mount).lower(), model=str(model), tiprack_slots=slots))
            if target:
                var_pip[target] = str(mount).lower()
        elif name == "define_liquid":
            if target:
                var_liquid[target] = _const(kw(call, "name", 0)) or target
        elif name == "load_liquid":
            where = loc(call.func.value, line)
            vol = _const(kw(call, "volume", 1))
            liq = kw(call, "liquid", 0)
            if where and isinstance(vol, (int, float)):
                slot, well = where.split(":")
                lw = spec.labware_at(slot)
                lw.initial_volumes_ul[well] = float(vol)
                if isinstance(liq, ast.Name) and liq.id in var_liquid:
                    lw.liquid_names[well] = var_liquid[liq.id]
        elif name in ("transfer", "distribute") and isinstance(call.func.value, ast.Name) \
                and call.func.value.id in var_pip:
            vol = _const(kw(call, "volume", 0))
            src = loc(kw(call, "source", 1), line)
            dest_node = kw(call, "dest", 2)
            dests = [loc(e, line) for e in dest_node.elts] if isinstance(dest_node, (ast.List, ast.Tuple)) \
                else [loc(dest_node, line)]
            if not isinstance(vol, (int, float)) or not src or not all(dests):
                spec.import_notes.append(f"line {line}: {name}() with computed arguments was not simulated.")
                continue
            new_tip = _const(kw(call, "new_tip")) or ("once" if name == "distribute" else "once")
            step = Step(kind="transfer", id=f"LINE_{line}", pipette=var_pip[call.func.value.id],
                        volume_ul=float(vol), source=src, dests=dests, new_tip=str(new_tip), line=line)
            mix = kw(call, "mix_after")
            if isinstance(mix, ast.Tuple) and all(isinstance(_const(e), (int, float)) for e in mix.elts):
                step.mix_after = [float(_const(e)) for e in mix.elts]
            air = _const(kw(call, "air_gap"))
            if isinstance(air, (int, float)):
                step.air_gap_ul = float(air)
            spec.steps.append(step)
        elif name in ("aspirate", "dispense", "mix", "consolidate", "pick_up_tip", "move_labware"):
            spec.import_notes.append(f"line {line}: {name}() is not simulated yet.")
    return spec


# ---------------------------------------------------------------------------
def detect_and_parse(text: str, filename: str = "", base: Optional[ProtocolSpec] = None) -> ProtocolSpec:
    fn = filename.lower()
    stripped = text.lstrip()
    if fn.endswith(".json") or stripped.startswith("{"):
        return parse_json(text)
    if fn.endswith(".py") or "def run(" in text:
        return parse_opentrons_python(text)
    if fn.endswith(".csv") or (stripped.startswith("#!") or re.match(r"^\s*source", stripped, re.I)):
        return parse_csv_worklist(text, base)
    return parse_sop(text)
