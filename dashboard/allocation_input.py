"""Power Query side of the allocation input: parameters, the editable table and the Python call.

The script text is constant. Every input, including both paths, reaches Python as DataFrame data.
"""
import base64
import json
import zlib

from dashboard.adapter import COLUMNS
from dashboard.model import NUMBER, TEXT, Table
from models.portfolio.allocation import FUNDING_RULES, MODES

SCRIPT = """import sys
settings = dict(zip(allocation_settings['name'], allocation_settings['value']))
sys.path.insert(0, settings['project_path'])
from dashboard.adapter import run
allocation_result = run(allocation_input, allocation_settings)
"""
EXAMPLE = [["BTC-USD", "-0.5", ""], ["TLT", "", "1.0"]]

# parameter -> (setting name read by Python, starting value, allowed values, required)
PARAMETERS = {
    "ProjectPath": ("project_path", r"C:\FinancialRiskMonitor", (), True),
    "AllocationPortfolio": ("portfolio_id", "sample_concentrated", (), False),
    "AllocationRunId": ("run_id", "", (), False),
    "AllocationName": ("scenario_name", "Halve bitcoin into bonds", (), True),
    "AllocationMode": ("mode", "relative_change", tuple(MODES), True),
    "AllocationFundingRule": ("funding_rule", "tickers", FUNDING_RULES, True),
}


def m_text(value: str) -> str:
    """An M text literal."""
    escaped = value.replace("#(", "#(#)(").replace('"', '""').replace("\n", "#(lf)")
    return f'"{escaped}"'


def parameter_m(name: str) -> str:
    _, value, allowed, required = PARAMETERS[name]
    choices = f"List={{{', '.join(map(m_text, allowed))}}}, DefaultValue={m_text(value)}, " if allowed else ""
    return (f'{m_text(value)} meta [IsParameterQuery=true, {choices}Type="Text", '
            f"IsParameterQueryRequired={str(required).lower()}]")


def input_m(rows: list[list[str]] = EXAMPLE) -> list[str]:
    """The form Desktop writes for Enter Data, so the gear icon on Source opens the grid."""
    packer = zlib.compressobj(0, zlib.DEFLATED, -15)  # stored, so the text is the same on every zlib
    packed = packer.compress(json.dumps(rows, separators=(",", ":")).encode()) + packer.flush()
    return ["let",
            "    Source = Table.FromRows(Json.Document(Binary.Decompress(Binary.FromText("
            f'"{base64.b64encode(packed).decode()}", BinaryEncoding.Base64), Compression.Deflate)), '
            "let _t = ((type nullable text) meta [Serialized.Text = true]) in "
            "type table [ticker = _t, value = _t, funding_share = _t])",
            "in",
            "    Source"]


_COLUMN_TYPES = {c: NUMBER if c.endswith("_value") else TEXT for c in COLUMNS}


def _result_m() -> tuple[str, ...]:
    settings = [*((setting, name) for name, (setting, *_) in PARAMETERS.items()), ("database_path", "DatabasePath")]
    rows = ", ".join(f'{{"{setting}", {name}}}' for setting, name in settings)
    types = ", ".join(f'{{"{c}", type {"number" if kind == NUMBER else "text"}}}' for c, kind in _COLUMN_TYPES.items())
    return ("let",
            f"    Settings = #table(type table [name = text, value = text], {{{rows}}}),",
            f"    Source = Python.Execute({m_text(SCRIPT)}, "
            "[allocation_input = allocation_input, allocation_settings = Settings]),",
            '    Result = Source{[Name = "allocation_result"]}[Value],',
            f'    Typed = Table.TransformColumnTypes(Result, {{{types}}}, "en-US")',
            "in",
            "    Typed")


RESULT = Table("allocation_result", _COLUMN_TYPES, {
    "Allocation Status": 'VAR s = CALCULATE(SELECTEDVALUE(allocation_result[message]), '
                         'allocation_result[section] = "status") RETURN IF(ISBLANK(s), '
                         '"NOT EVALUATED: refresh allocation_result", s)',
}, {c: "0.0000" for c, kind in _COLUMN_TYPES.items() if kind == NUMBER}, _result_m())
