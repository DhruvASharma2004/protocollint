"""ProtocolLint: pre-flight fluidic validation and compilation for Opentrons Flex protocols."""
__version__ = "0.2.0"

from .schema import ProtocolSpec, Labware, Pipette, Module, Step  # noqa: E402,F401
from .linter import lint, LintResult, Issue, RULES  # noqa: E402,F401
from .compiler import compile_protocol, CompileError  # noqa: E402,F401
from .importers import (parse_sop, parse_csv_worklist, parse_json,  # noqa: E402,F401
                        parse_opentrons_python, detect_and_parse)
