"""JSON bridge used by the in-browser studio (Pyodide). Pure Python, also usable from scripts."""
from __future__ import annotations

import json

from . import __version__
from . import hardware as hw
from .audit_report import render_audit_html
from .compiler import compile_protocol
from .importers import detect_and_parse
from .linter import lint


def _deck(spec):
    deck = {s: [] for s in hw.ALL_SLOTS}
    if spec.trash_slot in deck:
        deck[spec.trash_slot].append({"kind": "trash", "name": "Trash bin"})
    for m in spec.modules:
        for s in hw.MODULES.get(m.model, {}).get("occupies", [m.slot]):
            if s in deck:
                deck[s].append({"kind": "module", "name": m.model})
    for lw in spec.labware:
        d = hw.labware_def(lw.load_name)
        if lw.slot in deck:
            deck[lw.slot].append({"kind": d["kind"] if d else "unknown",
                                  "name": lw.label or (d["display"] if d else lw.load_name),
                                  "load_name": lw.load_name})
    return deck


def lint_for_web(text: str, filename: str = "") -> dict:
    try:
        spec = detect_and_parse(text, filename)
    except Exception as e:  # noqa: BLE001 - surface any parse problem to the UI
        return {"ok": False, "parse_error": str(e), "version": __version__}
    result = lint(spec)
    compiled = compile_protocol(spec, result) if result.passed else None
    return {
        "ok": True, "version": __version__, "name": spec.name, "format": spec.source_format,
        "result": result.to_dict(), "deck": _deck(spec), "compiled": compiled,
        "report_html": render_audit_html(spec, result, compiled), "sha256": spec.sha256(),
    }


def lint_for_web_json(text: str, filename: str = "") -> str:
    return json.dumps(lint_for_web(text, filename))


def benchmarks_json() -> str:
    from .benchmarks import run_benchmarks
    return json.dumps([{"id": r.id, "title": r.title, "ok": r.ok, "bug_caught": r.bug_caught, "detail": r.detail}
                       for r in run_benchmarks(simulate=False)])
