"""Opt-in AI conversion of prose lab SOPs into ProtocolLint's SOP format.

Privacy: unlike the rest of ProtocolLint, this sends the SOP text to the Anthropic API.
It only runs when called explicitly (``protocollint --convert``) with an API key set in
ANTHROPIC_API_KEY. Nothing is sent otherwise.

The model is told never to guess: anything the prose leaves out (a volume, a labware
type, a deck slot) becomes a ``# QUESTION:`` line for the scientist to answer, and the
converted protocol is then linted like any other input.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from . import hardware as hw
from .importers import SOP_HELP, ImportError_, parse_sop
from .labware_catalog import LABWARE
from .linter import LintResult, lint
from .schema import ProtocolSpec

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"

PRIVACY_NOTICE = (
    "AI conversion sends the SOP text to the Anthropic API. Do not convert SOPs that your "
    "organisation does not allow to leave its network. Everything else in ProtocolLint runs locally."
)


def _system_prompt() -> str:
    labware = "\n".join(f"- {n} ({d['kind']})" for n, d in LABWARE.items())
    return f"""You convert laboratory SOPs written in prose into ProtocolLint's plain-text SOP format
for an Opentrons Flex robot. Output ONLY the converted SOP text, with no explanations and no code fences.

The format, by example:
{SOP_HELP}
Rules:
- One instruction per line. Keywords: NAME, TRASH, DECK, PIPETTE, MODULE, TRANSFER, TEMP, SHAKE, DELAY.
- Locations are SLOT:WELL (e.g. C1:A1). Slots are A1-D3. Ranges: A1-A12 (row), A1-H1 (column), A1-H6 (block).
- Multi-channel pipettes target row-A wells (C1:A3 means column 3).
- Use only these labware load names:
{labware}
- Pipettes: {", ".join(hw.PIPETTES)}. Modules: {", ".join(hw.MODULES)}.
- Liquid classes: aqueous, volatile, viscous, serum.
- NEVER invent a number, labware type or slot that the SOP does not state or clearly imply.
  When something is missing or ambiguous, choose a sensible placeholder AND add a line
  "# QUESTION: <what the scientist must confirm>" directly above the line that uses it.
- If a step cannot be expressed in this format (e.g. centrifuge, manual handling), add
  "# MANUAL STEP: <description>" and continue.
- Always include TRASH: A3 unless the SOP says otherwise, and declare starting volumes for every
  source well in DECK lines when the SOP gives them (otherwise add a QUESTION).
"""


def read_document(path: str) -> str:
    """Return plain text from .txt/.md or .docx (no extra dependencies). PDF needs pypdf."""
    low = path.lower()
    if low.endswith(".docx"):
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        xml = re.sub(r"</w:p>", "\n", xml)
        xml = re.sub(r"<w:tab/>", "\t", xml)
        text = re.sub(r"<[^>]+>", "", xml)
        return re.sub(r"\n{3,}", "\n\n", text).strip()
    if low.endswith(".pdf"):
        try:
            import pypdf  # optional
        except ImportError as e:  # pragma: no cover - depends on environment
            raise ImportError_("reading PDF needs `pip install pypdf`; or save the SOP as .docx or .txt") from e
        return "\n".join(page.extract_text() or "" for page in pypdf.PdfReader(path).pages)
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _call_anthropic(system: str, messages: list, model: str, api_key: str, timeout: float = 120) -> str:
    body = json.dumps({"model": model, "max_tokens": 4000, "system": system,
                       "messages": messages}).encode("utf-8")
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"Anthropic API error {e.code}: {detail}") from e
    return "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")


def _clean(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\n", "", text)
    text = re.sub(r"\n```$", "", text)
    return text.strip() + "\n"


@dataclass
class ConversionResult:
    sop_text: str
    spec: Optional[ProtocolSpec]
    lint_result: Optional[LintResult]
    questions: List[str] = field(default_factory=list)
    manual_steps: List[str] = field(default_factory=list)
    parse_error: str = ""
    attempts: int = 1


def convert_sop(prose: str, api_key: Optional[str] = None, model: str = DEFAULT_MODEL,
                call: Optional[Callable[[str, list, str, str], str]] = None) -> ConversionResult:
    """Convert prose to ProtocolLint SOP text, parse it, and lint it.

    If the first draft does not parse, the parse error is sent back once for a fix.
    ``call`` replaces the HTTP call (used by tests).
    """
    api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
    if call is None:
        if not api_key:
            raise RuntimeError("Set ANTHROPIC_API_KEY to use AI conversion.")
        call = _call_anthropic
    system = _system_prompt()
    messages = [{"role": "user", "content": f"Convert this SOP:\n\n{prose}"}]
    sop, spec, err, attempts = "", None, "", 0
    for attempts in (1, 2):
        sop = _clean(call(system, messages, model, api_key))
        try:
            spec = parse_sop(sop)
            err = ""
            break
        except ImportError_ as e:
            err = str(e)
            messages = messages + [
                {"role": "assistant", "content": sop},
                {"role": "user", "content": f"That output fails to parse: {err}. Return the corrected full SOP only."},
            ]
    questions = [l.split(":", 1)[1].strip() for l in sop.splitlines() if l.strip().upper().startswith("# QUESTION:")]
    manual = [l.split(":", 1)[1].strip() for l in sop.splitlines() if l.strip().upper().startswith("# MANUAL STEP:")]
    result = lint(spec) if spec else None
    return ConversionResult(sop, spec, result, questions, manual, err, attempts)
