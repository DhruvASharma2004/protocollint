"""Bundle the ProtocolLint Python sources and example presets into docs/bundle.js.

The web studio (docs/index.html) loads Pyodide, writes these files into its
in-browser filesystem and imports protocollint, so protocols never leave the browser.
Run after changing anything in src/: python scripts/build_web.py
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
pkg = ROOT / "src" / "protocollint"
files = {f"protocollint/{p.name}": p.read_text(encoding="utf-8") for p in sorted(pkg.glob("*.py"))}
ex = ROOT / "examples"
presets = [
    ("Clean SOP: Bradford assay", "sample_assay_clean.txt"),
    ("Buggy SOP: 4 planted mistakes", "sample_assay_buggy.txt"),
    ("8-channel + Heater-Shaker SOP", "sample_8channel_heatershaker.txt"),
    ("CSV hit-picking worklist", "sample_hitpicking.csv"),
    ("Existing Opentrons .py (reverse-lint)", "existing_opentrons_script.py"),
    ("JSON spec", "sample_assay_clean.json"),
]
preset_data = [{"label": l, "filename": f, "text": (ex / f).read_text(encoding="utf-8")} for l, f in presets]
out = ROOT / "docs" / "bundle.js"
out.write_text("window.PROTOCOLLINT_FILES = " + json.dumps(files) + ";\n"
               "window.PROTOCOLLINT_PRESETS = " + json.dumps(preset_data) + ";\n", encoding="utf-8")
print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB, {len(files)} modules, {len(presets)} presets)")
