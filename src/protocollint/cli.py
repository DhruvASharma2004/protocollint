"""Command-line interface: ``protocollint <file>``."""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from . import hardware as hw
from .audit_report import render_audit_html
from .compiler import compile_protocol
from .importers import SOP_HELP, ImportError_, detect_and_parse, parse_sop
from .labware_catalog import LABWARE
from .linter import RULES, lint

_ICON = {"ERROR": "x", "WARNING": "!", "INFO": "i"}


def _print_report(spec, result, stream=sys.stdout):
    p = lambda *a: print(*a, file=stream)  # noqa: E731
    p(f"ProtocolLint {__version__}  |  {spec.name}  ({spec.source_format})")
    for i in result.issues:
        where = f"[{i.step_id}{', line ' + str(i.line) if i.line else ''}] " if i.step_id else ""
        p(f"  {_ICON[i.severity]} {i.severity:<7} {i.code:<30} {where}{i.message}")
        if i.fix:
            p(f"      fix: {i.fix}")
    tips = ", ".join(f"{m}: {result.tips_used.get(m, 0)}/{result.tips_available.get(m, 0)}"
                     for m in result.tips_available)
    status = "PASSED" if result.passed else "FAILED"
    p(f"{status}: {len(result.errors)} errors, {len(result.warnings)} warnings"
      f"{'  |  tips used (' + tips + ')' if tips else ''}")


def _benchmark(simulate: bool) -> int:
    from .benchmarks import run_benchmarks
    results = run_benchmarks(simulate=simulate)
    for r in results:
        sim = "" if r.simulated is None else ("  sim OK" if r.simulated and r.tips_match else "  sim FAIL")
        print(f"  {'OK  ' if r.ok else 'FAIL'} {r.id}  {r.title:<42} bug caught: {'yes' if r.bug_caught else 'NO'}{sim}"
              + (f"\n        {r.detail}" if r.detail else ""))
    ok = sum(r.ok for r in results)
    print(f"{ok}/{len(results)} benchmarks verified"
          + (" against opentrons_simulate" if simulate else " (add --simulate to cross-check with Opentrons)"))
    return 0 if ok == len(results) else 1


def _convert(a) -> int:
    from .ai_convert import DEFAULT_MODEL, PRIVACY_NOTICE, convert_sop, read_document
    print(f"Note: {PRIVACY_NOTICE}", file=sys.stderr)
    try:
        prose = read_document(a.input)
        conv = convert_sop(prose, model=a.model or DEFAULT_MODEL)
    except (OSError, ImportError_, RuntimeError) as e:
        print(f"protocollint: {e}", file=sys.stderr)
        return 2
    out = a.output or (a.input.rsplit(".", 1)[0] + ".protocollint.txt")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(conv.sop_text)
    print(f"Converted SOP -> {out}")
    if conv.parse_error:
        print(f"The draft still does not parse ({conv.parse_error}). Edit {out} by hand, then lint it.")
        return 1
    for q in conv.questions:
        print(f"  ? QUESTION  {q}")
    for m in conv.manual_steps:
        print(f"  - MANUAL    {m}")
    _print_report(conv.spec, conv.lint_result)
    print(f"Answer the questions in {out}, then run: protocollint {out} -o protocol_flex.py")
    return 0 if conv.lint_result.passed and not conv.questions else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="protocollint",
                                 description="Pre-flight fluidic validation and compilation for Opentrons Flex.")
    ap.add_argument("input", nargs="?", help="SOP (.txt), CSV worklist (.csv), JSON spec (.json) or Opentrons script (.py)")
    ap.add_argument("-o", "--output", help="write the compiled Opentrons script here")
    ap.add_argument("--base", help="SOP/JSON file with the deck setup for a CSV worklist")
    ap.add_argument("--json", action="store_true", help="print the lint result as JSON")
    ap.add_argument("--emit-spec", help="write the parsed protocol as ProtocolLint JSON")
    ap.add_argument("--emit-audit-html", help="write a printable pre-flight validation report")
    ap.add_argument("--force", action="store_true", help="compile even if lint errors remain (not recommended)")
    ap.add_argument("--benchmark", action="store_true", help="run the 20-assay validation benchmark")
    ap.add_argument("--simulate", action="store_true", help="with --benchmark: also run opentrons_simulate")
    ap.add_argument("--convert", action="store_true",
                    help="opt-in: convert a prose SOP (.txt/.docx/.pdf) with the Anthropic API "
                         "(sends the text to Anthropic; needs ANTHROPIC_API_KEY)")
    ap.add_argument("--model", default=None, help="model for --convert")
    ap.add_argument("--list-labware", action="store_true")
    ap.add_argument("--list-rules", action="store_true")
    ap.add_argument("--sop-help", action="store_true", help="show the plain-text SOP format")
    ap.add_argument("--version", action="version", version=f"protocollint {__version__}")
    a = ap.parse_args(argv)

    if a.benchmark:
        return _benchmark(a.simulate)
    if a.list_labware:
        for name, d in LABWARE.items():
            cap = d.get("well_volume_ul") or "mixed"
            print(f"{name:<55} {d['kind']:<9} wells={sum(len(c) for c in d['ordering']):<4} capacity={cap} "
                  f"dead={d['dead_volume_ul']}")
        print("\nPipettes: " + ", ".join(hw.PIPETTES))
        print("Modules:  " + ", ".join(hw.MODULES))
        print("Liquid classes: " + ", ".join(hw.LIQUID_CLASSES))
        return 0
    if a.list_rules:
        for code, desc in RULES.items():
            print(f"{code:<34} {desc}")
        return 0
    if a.sop_help:
        print(SOP_HELP)
        return 0
    if not a.input:
        ap.print_help()
        return 2

    if a.convert:
        return _convert(a)

    try:
        with open(a.input, encoding="utf-8") as fh:
            text = fh.read()
        base = None
        if a.base:
            with open(a.base, encoding="utf-8") as fh:
                base = detect_and_parse(fh.read(), a.base)
        spec = detect_and_parse(text, a.input, base)
    except (OSError, ImportError_) as e:
        print(f"protocollint: {e}", file=sys.stderr)
        return 2

    result = lint(spec)
    compiled = None
    if result.passed or a.force:
        compiled = compile_protocol(spec, result, force=a.force)
        if a.output:
            with open(a.output, "w", encoding="utf-8") as fh:
                fh.write(compiled)
    if a.emit_spec:
        with open(a.emit_spec, "w", encoding="utf-8") as fh:
            fh.write(spec.to_json())
    if a.emit_audit_html:
        with open(a.emit_audit_html, "w", encoding="utf-8") as fh:
            fh.write(render_audit_html(spec, result, compiled))

    if a.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        _print_report(spec, result)
        if compiled and a.output:
            print(f"Compiled Opentrons Flex script -> {a.output}")
        elif not result.passed:
            print("Not compiled: fix the errors above (or use --force).")
    return 0 if result.passed else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
