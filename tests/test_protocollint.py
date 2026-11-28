"""ProtocolLint test suite. Run: python -m unittest discover -s tests -v"""
import importlib.util
import os
import unittest

from protocollint import (compile_protocol, CompileError, lint, parse_csv_worklist, parse_json,
                          parse_opentrons_python, parse_sop)
from protocollint.audit_report import render_audit_html
from protocollint.benchmarks import run_benchmarks

HERE = os.path.dirname(__file__)
EX = os.path.join(HERE, "..", "examples")
HAS_OPENTRONS = importlib.util.find_spec("opentrons") is not None


def read(name):
    with open(os.path.join(EX, name), encoding="utf-8") as fh:
        return fh.read()


def codes(result):
    return [i.code for i in result.issues]


BASE = """TRASH: A3
DECK: A2 opentrons_flex_96_tiprack_200ul tips
DECK: B1 nest_12_reservoir_15ml reagents [A1=10000]
DECK: C1 corning_96_wellplate_360ul_flat plate
PIPETTE: left flex_1channel_1000 tips=A2
"""


class TestLinter(unittest.TestCase):
    def test_buggy_protocol_catches_errors(self):
        r = lint(parse_sop(read("sample_assay_buggy.txt")))
        self.assertFalse(r.passed)
        for c in ("PIPETTE_MIN_VOL", "DEAD_VOLUME_UNDERFLOW", "WELL_OVERFLOW", "TIP_REUSE_CONTAMINATION"):
            self.assertIn(c, codes(r))
        dead = next(i for i in r.issues if i.code == "DEAD_VOLUME_UNDERFLOW")
        self.assertIn("900 uL", dead.fix)  # 2500 - 8*300 = 100 left; needs 1000 -> add 900

    def test_clean_protocol_passes_and_compiles(self):
        spec = parse_sop(read("sample_assay_clean.txt"))
        r = lint(spec)
        self.assertTrue(r.passed)
        self.assertEqual(r.warnings, [])
        script = compile_protocol(spec, r)
        self.assertIn('"robotType": "Flex"', script)
        self.assertIn("load_trash_bin('A3')", script)
        compile(script, "compiled.py", "exec")  # valid Python

    def test_refuses_to_compile_with_errors(self):
        with self.assertRaises(CompileError):
            compile_protocol(parse_sop(read("sample_assay_buggy.txt")))

    def test_volume_split_matches_tip_size(self):
        r = lint(parse_sop(BASE + "TRANSFER: 300 uL from B1:A1 to C1:A1 using left\n"))
        self.assertIn("PIPETTE_MAX_VOL_SPLIT", codes(r))
        self.assertEqual(r.tip_pickups, 2)  # new_tip=always -> one tip per 150 uL chunk
        self.assertAlmostEqual(r.final_volumes_ul["C1:A1"], 300)

    def test_eight_channel_reservoir_draws_eight_times(self):
        spec = parse_sop(BASE.replace("flex_1channel_1000", "flex_8channel_1000")
                         + "TRANSFER: 100 uL from B1:A1 to C1:A1 using left\n")
        r = lint(spec)
        self.assertTrue(r.passed)
        self.assertAlmostEqual(r.final_volumes_ul["B1:A1"], 10000 - 800)
        self.assertAlmostEqual(r.final_volumes_ul["C1:H1"], 100)
        self.assertEqual(r.tips_used["left"], 8)

    def test_multichannel_row_misalignment(self):
        spec = parse_sop(BASE.replace("flex_1channel_1000", "flex_8channel_1000")
                         + "TRANSFER: 100 uL from B1:A1 to C1:B1 using left\n")
        self.assertIn("MULTICHANNEL_ROW_MISALIGNMENT", codes(lint(spec)))

    def test_tip_rack_exhausted(self):
        r = lint(parse_sop(BASE + "TRANSFER: 20 uL from B1:A1 to C1:A1-H12 using left\n"
                                  "TRANSFER: 20 uL from B1:A1 to C1:A1 using left\n"))
        self.assertIn("TIP_RACK_EXHAUSTED", codes(r))

    def test_deck_and_module_rules(self):
        r = lint(parse_sop("DECK: A2 opentrons_flex_96_tiprack_50ul t\nMODULE: B1 thermocycler\n"
                           "DECK: A1 nest_12_reservoir_15ml r\nMODULE: B2 heaterShakerModuleV1\n"
                           "PIPETTE: left flex_1channel_50 tips=A2\nTEMP: B1 120C\n"))
        for c in ("MISSING_TRASH", "DECK_CONFLICT", "INVALID_SLOT", "MODULE_TEMP_OUT_OF_RANGE"):
            self.assertIn(c, codes(r))

    def test_volatile_air_gap_compiled(self):
        spec = parse_sop(BASE + "TRANSFER: 100 uL from B1:A1 to C1:A1 using left class=ethanol\n")
        script = compile_protocol(spec)
        self.assertIn("air_gap=10", script)
        self.assertIn("blow_out=True", script)


class TestImporters(unittest.TestCase):
    def test_sop_text_parser_errors_have_line_numbers(self):
        from protocollint.importers import ImportError_
        with self.assertRaises(ImportError_) as cm:
            parse_sop("NAME: x\nTRASH: A3\nFROBNICATE: yes\n")
        self.assertEqual(cm.exception.line, 3)

    def test_csv_worklist(self):
        spec = parse_csv_worklist(read("sample_hitpicking.csv"))
        self.assertEqual(len(spec.steps), 5)
        self.assertTrue(lint(spec).passed)

    def test_python_reverse_lint_round_trip(self):
        original = parse_sop(read("sample_assay_clean.txt"))
        reparsed = parse_opentrons_python(compile_protocol(original))
        a, b = lint(original), lint(reparsed)
        self.assertTrue(b.passed)
        self.assertEqual(a.final_volumes_ul, b.final_volumes_ul)
        self.assertEqual(a.tip_pickups, b.tip_pickups)

    def test_python_script_bug_and_loop_note(self):
        r = lint(parse_opentrons_python(read("existing_opentrons_script.py")))
        self.assertIn("WELL_OVERFLOW", codes(r))
        self.assertIn("IMPORT_NOT_MODELLED", codes(r))

    def test_json_round_trip_and_digest(self):
        spec = parse_sop(read("sample_assay_clean.txt"))
        again = parse_json(spec.to_json())
        self.assertEqual(spec.sha256(), again.sha256())

    def test_audit_report(self):
        spec = parse_sop(read("sample_assay_clean.txt"))
        r = lint(spec)
        html = render_audit_html(spec, r, compile_protocol(spec, r), timestamp="2026-01-01 00:00:00 UTC")
        self.assertIn(spec.sha256(), html)
        self.assertIn("PASSED", html)


class TestWebBridge(unittest.TestCase):
    def test_web_api_payload(self):
        import json
        from protocollint.web_api import lint_for_web_json
        d = json.loads(lint_for_web_json(read("sample_assay_clean.txt"), "x.txt"))
        self.assertTrue(d["ok"])
        self.assertTrue(d["result"]["passed"])
        self.assertIn("load_trash_bin", d["compiled"])
        self.assertEqual(d["deck"]["A3"][0]["kind"], "trash")
        bad = json.loads(lint_for_web_json("NOPE", "x.txt"))
        self.assertFalse(bad["ok"])


class TestBenchmarks(unittest.TestCase):
    def test_twenty_benchmarks(self):
        results = run_benchmarks(simulate=False)
        self.assertEqual(len(results), 20)
        failed = [f"{r.id}: {r.detail}" for r in results if not r.ok]
        self.assertEqual(failed, [])

    @unittest.skipUnless(HAS_OPENTRONS, "opentrons not installed")
    def test_benchmarks_against_opentrons_simulator(self):
        results = run_benchmarks(simulate=True)
        failed = [f"{r.id}: {r.detail}" for r in results if not r.ok]
        self.assertEqual(failed, [])


if __name__ == "__main__":
    unittest.main()


class TestAIConvert(unittest.TestCase):
    """Uses a stand-in for the API, so no key or network is needed."""

    GOOD = """```
NAME: Bradford from prose
TRASH: A3
DECK: A2 opentrons_flex_96_tiprack_200ul tips
# QUESTION: The SOP does not say how much dye is in the reservoir; 12 mL assumed.
DECK: B1 nest_12_reservoir_15ml reagents [A1=12000 (Bradford dye)]
DECK: C1 corning_96_wellplate_360ul_flat plate
PIPETTE: left flex_1channel_1000 tips=A2
TRANSFER: 200 uL from B1:A1 to C1:A1-H1 using left
# MANUAL STEP: Read absorbance at 595 nm on a plate reader.
```"""

    def test_conversion_parses_lints_and_surfaces_questions(self):
        from protocollint.ai_convert import convert_sop
        seen = {}

        def fake(system, messages, model, key):
            seen["system"] = system
            return self.GOOD
        r = convert_sop("Add 200 uL Bradford dye to column 1...", api_key="test", call=fake)
        self.assertEqual(r.parse_error, "")
        self.assertTrue(r.lint_result.passed)
        self.assertEqual(len(r.questions), 1)
        self.assertEqual(len(r.manual_steps), 1)
        self.assertIn("NEVER invent", seen["system"])
        self.assertIn("nest_12_reservoir_15ml", seen["system"])

    def test_retries_once_on_parse_error(self):
        from protocollint.ai_convert import convert_sop
        replies = ["NAME: x\nFROBNICATE: 3\n", self.GOOD]
        calls = []

        def fake(system, messages, model, key):
            calls.append(messages)
            return replies[len(calls) - 1]
        r = convert_sop("prose", api_key="test", call=fake)
        self.assertEqual(r.attempts, 2)
        self.assertEqual(r.parse_error, "")
        self.assertIn("fails to parse", calls[1][-1]["content"])

    def test_requires_key_without_stand_in(self):
        import os
        from protocollint.ai_convert import convert_sop
        old = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            with self.assertRaises(RuntimeError):
                convert_sop("prose")
        finally:
            if old is not None:
                os.environ["ANTHROPIC_API_KEY"] = old

    def test_reads_docx(self):
        import tempfile
        import zipfile
        from protocollint.ai_convert import read_document
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as f:
            path = f.name
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>Add 200 uL dye.</w:t></w:r></w:p>"
                                            "<w:p><w:r><w:t>Incubate 5 min.</w:t></w:r></w:p></w:body></w:document>")
        self.assertEqual(read_document(path), "Add 200 uL dye.\nIncubate 5 min.")
