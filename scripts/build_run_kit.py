"""Build the hardware validation run kit: compiled scripts + one-page run sheets.

Reads validation/protocols/*, lints and compiles each protocol, and writes
validation/compiled/<run>.py and validation/run_sheets/<run>.html.
Run: python scripts/build_run_kit.py
"""
import html
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from protocollint import __version__, compile_protocol, detect_and_parse, lint  # noqa: E402
from protocollint import hardware as hw  # noqa: E402

PROTOS = ROOT / "validation" / "protocols"
OUT_PY = ROOT / "validation" / "compiled"
OUT_HTML = ROOT / "validation" / "run_sheets"

GOALS = {
    "R01": ("Check predicted volumes for a two-reagent single-channel layout.", 15),
    "R02": ("Check volumes through a 5-step serial dilution, including mixing.", 15),
    "R03": ("Check a CSV hit-picking worklist across two plates.", 15),
    "R04": ("Check a 24-well distribution with one tip (master-mix style).", 10),
    "R05": ("Check the 8x draw from one trough when an 8-channel fills a full plate.", 10),
    "R06": ("Check two reagents layered by 8-channel with mixing.", 15),
    "R07": ("Check 8-channel aspiration from plate wells (column copy).", 15),
    "R08": ("Measure the real dead volume of a 12-well trough with an 8-channel pipette.", 15),
    "R09": ("Measure the real dead volume of a 12-well trough with a single-channel pipette.", 15),
}
DEAD_VOLUME_RUNS = {"R08", "R09"}

CSS = """
body{font:10.5pt/1.35 -apple-system,"Segoe UI",Helvetica,Arial,sans-serif;color:#14213d;margin:0;padding:24px 32px}
h1{font-size:17pt;margin:0 0 2px} .sub{color:#5b6478;margin-bottom:12px}
h2{font-size:10pt;text-transform:uppercase;letter-spacing:.05em;color:#5b6478;margin:14px 0 5px}
table{border-collapse:collapse;width:100%} td,th{border:1px solid #c9d0db;padding:4px 6px;text-align:left;vertical-align:top}
th{background:#f1f4f8;font-weight:600} .deck td{height:28px;width:33%;font-size:9.5pt}
.deck .slot{color:#5b6478;font-size:8pt;display:block} .blank{width:110px}
ol{margin:4px 0 0 18px;padding:0} li{margin:2px 0} .note{font-size:9pt;color:#5b6478;margin-top:10px}
.box{border:2px solid #0f766e;border-radius:6px;padding:6px 10px;margin-top:8px}
@page{size:letter;margin:0}
"""


def deck_table(spec):
    cells = {s: [] for s in hw.WORKING_SLOTS}
    if spec.trash_slot in cells:
        cells[spec.trash_slot].append("Trash bin")
    for m in spec.modules:
        cells[m.slot].append(m.model)
    for lw in spec.labware:
        d = hw.labware_def(lw.load_name)
        cells[lw.slot].append(f"{html.escape(lw.label or d['display'])}<br><small>{html.escape(lw.load_name)}</small>")
    rows = []
    for r in "ABCD":
        tds = "".join(f"<td><span class='slot'>{r}{c}</span>{'<br>'.join(cells[f'{r}{c}'])}</td>" for c in (1, 2, 3))
        rows.append(f"<tr>{tds}</tr>")
    return "<table class='deck'>" + "".join(rows) + "</table>"


def build(path: pathlib.Path):
    run = path.name[:3]
    text = path.read_text()
    spec = detect_and_parse(text, path.name)
    result = lint(spec)
    if not result.passed:
        raise SystemExit(f"{path.name} does not pass lint: {[i.code for i in result.errors]}")
    script = compile_protocol(spec, result)
    (OUT_PY / f"{path.stem}.py").write_text(script)

    goal, minutes = GOALS[run]
    starts = {f"{lw.slot}:{w}": v for lw in spec.labware for w, v in lw.initial_volumes_ul.items()}

    load_rows = []
    for lw in spec.labware:
        for w, v in lw.initial_volumes_ul.items():
            name = lw.liquid_names.get(w, "")
            load_rows.append(f"<tr><td>{lw.slot}:{w}</td><td>{html.escape(lw.label or lw.load_name)}</td>"
                             f"<td>{html.escape(name)}</td><td>{v:g} uL ({v / 1000:g} mL)</td></tr>")

    # predicted mass change per labware (1 uL water ~ 1 mg)
    by_slot = {}
    for key, end in result.final_volumes_ul.items():
        slot = key.split(":")[0]
        by_slot[slot] = by_slot.get(slot, 0.0) + end - starts.get(key, 0.0)
    weigh_rows = []
    for lw in sorted(spec.labware, key=lambda x: x.slot):
        if lw.slot not in by_slot:
            continue
        delta = by_slot[lw.slot]
        weigh_rows.append(
            f"<tr><td>{lw.slot} {html.escape(lw.label or lw.load_name)}</td><td>{delta:+.0f} mg</td>"
            f"<td class='blank'></td><td class='blank'></td><td class='blank'></td></tr>")
    pip = ", ".join(f"{p.model} ({p.mount} mount)" for p in spec.pipettes)

    extra = ""
    if run in DEAD_VOLUME_RUNS:
        extra = ("<div class='box'><b>Dead-volume observation.</b> Watch the trough near the end of the run "
                 "and record the first well or column that comes out visibly short of dye. The trough's "
                 "\"After\" weight minus its empty weight is the liquid the pipette could not reach.<br><br>"
                 "First short well/column: ____________ &nbsp;&nbsp; Empty trough weight (after rinsing and drying): ____________ g</div>")

    html_doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{run} run sheet</title><style>{CSS}</style></head><body><main>
<h1>{html.escape(spec.name)}</h1>
<div class="sub">ProtocolLint hardware validation &middot; about {minutes} min &middot; water and food dye only &middot; script: <b>{path.stem}.py</b></div>
<b>Goal:</b> {goal}
<h2>Deck setup</h2>{deck_table(spec)}
<p style="margin:6px 0 0"><b>Pipette:</b> {pip}. <b>Tips:</b> a full Flex 200 uL rack in A2 ({result.tips_used.get('left', 0)} tips used).</p>
<h2>Liquids to load before the run</h2>
<table><tr><th scope="col">Well</th><th scope="col">Labware</th><th scope="col">Liquid</th><th scope="col">Volume to load</th></tr>{''.join(load_rows)}</table>
<h2>Steps</h2>
<ol>
<li>Weigh each labware in the table below (with any loaded liquid) and write the weight in "Before".</li>
<li>Load <b>{path.stem}.py</b> in the Opentrons App and run its analysis. Stop if the App reports an error.</li>
<li>Place the labware as shown in the deck setup and start the run.</li>
<li>After the run, weigh the same labware again and write it in "After".</li>
<li>Photograph the plate(s) on white paper. Note anything unusual (drips, bubbles, short wells, errors).</li>
<li>Wipe the deck and discard the dye water down the sink.</li>
</ol>
<h2>Weights (1 uL of water weighs about 1 mg)</h2>
<table><tr><th scope="col">Labware</th><th scope="col">Predicted change</th><th scope="col">Before (g)</th><th scope="col">After (g)</th><th scope="col">Notes</th></tr>{''.join(weigh_rows)}</table>
{extra}
<p style="margin-top:12px">Run by: ____________________ &nbsp;&nbsp; Date: ____________ &nbsp;&nbsp; Balance used: ____________________</p>
<p class="note">Generated by ProtocolLint {__version__}. Protocol SHA-256: {spec.sha256()[:16]}&hellip;
Predicted changes come from ProtocolLint's simulation; the point of this run is to measure how close they are.</p>
</main></body></html>"""
    (OUT_HTML / f"{path.stem}.html").write_text(html_doc)
    return run, spec.name, result


if __name__ == "__main__":
    OUT_PY.mkdir(parents=True, exist_ok=True)
    OUT_HTML.mkdir(parents=True, exist_ok=True)
    for p in sorted(PROTOS.iterdir()):
        run, name, r = build(p)
        print(f"{run}  {name:<58} tips {r.tips_used.get('left', 0):>3}  aspirations {r.aspirations}")
