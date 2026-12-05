"""Printable HTML pre-flight validation report, for attaching to an ELN entry."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from html import escape
from typing import Optional

from . import __version__
from . import hardware as hw
from .linter import LintResult
from .schema import ProtocolSpec


def _row(*cells, tag="td"):
    attr = ' scope="col"' if tag == "th" else ""
    return "<tr>" + "".join(f"<{tag}{attr}>{escape(str(c))}</{tag}>" for c in cells) + "</tr>"


def render_audit_html(spec: ProtocolSpec, result: LintResult, compiled: Optional[str] = None,
                      timestamp: Optional[str] = None) -> str:
    ts = timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    status = "PASSED" if result.passed else "FAILED"
    color = "#1b7f3b" if result.passed else "#b42318"
    script_hash = hashlib.sha256(compiled.encode()).hexdigest() if compiled else "not compiled"

    deck = []
    if spec.trash_slot:
        deck.append(_row(spec.trash_slot, "Trash bin", ""))
    for m in spec.modules:
        deck.append(_row(m.slot, m.model, "module"))
    for lw in sorted(spec.labware, key=lambda x: x.slot):
        d = hw.labware_def(lw.load_name)
        deck.append(_row(lw.slot, lw.load_name, lw.label or (d["display"] if d else "")))
    pips = [_row(p.mount, p.model, ", ".join(p.tiprack_slots),
                 f"{result.tips_used.get(p.mount, 0)} / {result.tips_available.get(p.mount, 0)}")
            for p in spec.pipettes]
    vols = []
    starts = {f"{lw.slot}:{w}": v for lw in spec.labware for w, v in lw.initial_volumes_ul.items()}
    for key, end in result.final_volumes_ul.items():
        vols.append(_row(key, f"{starts.get(key, 0):g}", f"{end:g}", f"{end - starts.get(key, 0):+g}"))
    diags = [_row(i.severity, i.code, i.step_id or "-", i.message, i.fix or "-") for i in result.issues] \
        or [_row("-", "-", "-", "No issues found.", "-")]

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>ProtocolLint pre-flight report: {escape(spec.name)}</title>
<style>
 body {{ font: 13px/1.45 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; color:#1d2433; max-width: 900px; margin: 32px auto; padding: 0 24px; }}
 h1 {{ font-size: 20px; margin: 0 0 4px; }} h2 {{ font-size: 14px; margin: 24px 0 6px; text-transform: uppercase; letter-spacing: .04em; color:#4a5568; }}
 .status {{ display:inline-block; padding: 3px 10px; border-radius: 4px; color:#fff; background:{color}; font-weight:600; }}
 table {{ border-collapse: collapse; width: 100%; }} th, td {{ border: 1px solid #d5dae3; padding: 5px 7px; text-align: left; vertical-align: top; }}
 th {{ background: #f3f5f8; font-weight: 600; }} code {{ font-size: 12px; word-break: break-all; }}
 .meta td:first-child {{ width: 200px; color:#4a5568; }} .note {{ color:#4a5568; font-size: 12px; margin-top: 24px; }}
 .sign {{ margin-top: 28px; display:flex; gap: 48px; }} .sign div {{ flex:1; border-top: 1px solid #1d2433; padding-top: 4px; color:#4a5568; }}
 @media print {{ body {{ margin: 0; }} }}
</style></head><body><main>
<h1>Pre-flight validation report</h1>
<div>{escape(spec.name)} &nbsp; <span class="status">{status}</span></div>
<h2>Record</h2>
<table class="meta">
{_row("Generated", ts)}
{_row("ProtocolLint version", __version__)}
{_row("Input format", spec.source_format)}
{_row("Robot / API level", f"Opentrons {spec.robot} / {spec.api_level}")}
<tr><td>Protocol spec SHA-256</td><td><code>{spec.sha256()}</code></td></tr>
<tr><td>Compiled script SHA-256</td><td><code>{script_hash}</code></td></tr>
{_row("Result", f"{len(result.errors)} errors, {len(result.warnings)} warnings, {result.tip_pickups} tip pickups, {result.aspirations} aspirations")}
</table>
<h2>Deck</h2><table>{_row("Slot", "Item", "Label", tag="th")}{"".join(deck)}</table>
<h2>Pipettes and tips</h2><table>{_row("Mount", "Model", "Tip racks", "Tips used / loaded", tag="th")}{"".join(pips)}</table>
<h2>Liquid volumes (simulated)</h2><table>{_row("Well", "Start (uL)", "End (uL)", "Change (uL)", tag="th")}{"".join(vols)}</table>
<h2>Diagnostics</h2><table>{_row("Severity", "Rule", "Step", "Finding", "Suggested fix", tag="th")}{"".join(diags)}</table>
<div class="sign"><div>Reviewed by</div><div>Date</div></div>
<p class="note">ProtocolLint performs an advisory dry-run simulation of liquid volumes, tips and deck layout.
It is not a substitute for Opentrons App analysis, deck calibration, or a water run, and this report is not a
validated electronic record under 21 CFR Part 11. The SHA-256 digests identify exactly which protocol was checked.</p>
</main></body></html>
"""
