"""Write the V2 Power BI Project from the model and page specs.

Usage:
    python -m dashboard.build_report
"""
import hashlib
import json
import uuid
from pathlib import Path

from dashboard.allocation_input import PARAMETERS, RESULT, input_m, parameter_m
from dashboard.model import ASSETS, DATE, DIMENSION, KEY, NUMBER, TABLES, WHOLE, Table
from dashboard.pages import PAGES
from dashboard.visuals import Page, Visual, field

NAME = "financial_risk_monitor_v2"
OUTPUT = Path(__file__).parent / "v2"
BASE_THEME = "CY26SU05"
PLACEHOLDER_PATH = r"C:\FinancialRiskMonitor\database\financial_risk.db"
SCHEMAS = "https://developer.microsoft.com/json-schemas/fabric"
REPORT_SCHEMAS = f"{SCHEMAS}/item/report/definition"
M_TYPES = {DATE: "type date", NUMBER: "type number", WHOLE: "Int64.Type"}
FORMATS = {DATE: "yyyy-mm-dd", WHOLE: "0"}


def _guid(*parts: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "/".join((NAME, *parts))))


def _json(content: dict) -> str:
    return json.dumps(content, indent=2, ensure_ascii=False) + "\n"


def _query(table: Table) -> list[str]:
    """Read every column as text and convert it here.

    Power BI's ODBC import loads NULL numbers as 0 when a column starts with
    NULL, which would show missing data as zero risk.
    """
    if table.query:
        return list(table.query)
    columns = ", ".join(f"COALESCE(CAST({name} AS TEXT), '') AS {name}" for name in table.columns)
    types = ", ".join(f'{{"{name}", {M_TYPES.get(kind, "type text")}}}' for name, kind in table.columns.items())
    return ["let",
            '    Source = Odbc.Query("Driver={SQLite3 ODBC Driver};Database=" & DatabasePath & ";", '
            f'"SELECT {columns} FROM {table.name}"),',
            '    Missing = Table.ReplaceValue(Source, "", null, Replacer.ReplaceValue, Table.ColumnNames(Source)),',
            f'    Typed = Table.TransformColumnTypes(Missing, {{{types}}}, "en-US")',
            "in",
            "    Typed"]


def table_tmdl(table: Table) -> str:
    lines = [f"table {table.name}", f"\tlineageTag: {_guid(table.name)}", ""]
    for name, dax in table.measures.items():
        lines.append(f"\tmeasure '{name}' = {dax}")
        lines += [f"\t\tformatString: {table.formats[name]}"] if name in table.formats else []
        lines += [f"\t\tlineageTag: {_guid(table.name, 'measure', name)}", ""]
    for name, kind in table.columns.items():
        lines += [f"\tcolumn {name}", f"\t\tdataType: {kind}"]
        style = table.formats.get(name) or FORMATS.get(kind)
        lines += [f"\t\tformatString: {style}"] if style else []
        lines += ["\t\tisHidden"] if name == KEY and table.name != DIMENSION else []
        lines += [f"\t\tlineageTag: {_guid(table.name, name)}", "\t\tsummarizeBy: none", f"\t\tsourceColumn: {name}",
                  "", "\t\tannotation SummarizationSetBy = User", ""]
    lines += [f"\tpartition {table.name} = m", "\t\tmode: import", "\t\tsource ="]
    lines += [f"\t\t\t\t{line}" for line in _query(table)]
    return "\n".join([*lines, "", "\tannotation PBI_ResultType = Table", ""])


def _model_files() -> dict[str, str]:
    names = [t.name for t in TABLES]
    inputs = [*PARAMETERS, "allocation_input", RESULT.name]
    model = ["model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
             "\tsourceQueryCulture: en-US", "\tdataAccessOptions", "\t\tlegacyRedirects",
             "\t\treturnErrorValuesAsNull", "", "annotation __PBI_TimeIntelligenceEnabled = 0", "",
             f"annotation PBI_QueryOrder = {json.dumps(['DatabasePath', *names, *inputs])}", "",
             'annotation PBI_ProTooling = ["DevMode"]', "", *(f"ref table {n}" for n in (*names, RESULT.name)), ""]
    # Many-to-one and single-direction are the TMDL defaults.
    links = [(t.name, KEY, DIMENSION, KEY) for t in TABLES if KEY in t.columns and t.name != DIMENSION]
    links += [(t.name, t.asset, ASSETS, "ticker") for t in TABLES if t.asset]
    relationships = [line for table, column, dimension, key in links for line in (
        f"relationship {_guid('relationship', table, *([] if dimension == DIMENSION else [dimension]))}",
        f"\tfromColumn: {table}.{column}", f"\ttoColumn: {dimension}.{key}", "")]
    parameter = [f'expression DatabasePath = "{PLACEHOLDER_PATH}" meta '
                 '[IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]',
                 f"\tlineageTag: {_guid('DatabasePath')}", "", "\tannotation PBI_ResultType = Text", ""]
    for name in PARAMETERS:
        parameter += [f"expression {name} = {parameter_m(name)}", f"\tlineageTag: {_guid(name)}", "",
                      "\tannotation PBI_ResultType = Text", ""]
    parameter += ["expression allocation_input =", *(f"\t\t{line}" for line in input_m()),
                  f"\tlineageTag: {_guid('allocation_input')}", "", "\tannotation PBI_ResultType = Table", ""]
    return {
        "database.tmdl": "database\n\tcompatibilityLevel: 1600\n",
        "model.tmdl": "\n".join(model), "relationships.tmdl": "\n".join(relationships),
        "expressions.tmdl": "\n".join(parameter),
        **{f"tables/{t.name}.tmdl": table_tmdl(t) for t in (*TABLES, RESULT)},
    }


def visual_json(page: Page, visual: Visual, order: int) -> tuple[str, dict]:
    name = hashlib.sha256(f"{page.key}/{visual.key}".encode()).hexdigest()[:20]
    content = {"$schema": f"{REPORT_SCHEMAS}/visualContainer/2.10.0/schema.json", "name": name,
               "position": {"x": visual.box.x, "y": visual.box.y, "z": order * 1000, "height": visual.box.height,
                            "width": visual.box.width, "tabOrder": order * 1000},
               "visual": visual.body}
    if visual.filters:
        content["filterConfig"] = {"filters": list(visual.filters)}
    return name, content


def _drill_through(page: Page) -> dict:
    """Make the page a drill-through target that receives only the asset.

    The selectors are synced between pages, so the review carries over without
    the source page's other filters.
    """
    if not page.drill_field:
        return {}
    name, source = f"{page.key}_drill", field(page.drill_field)
    return {"filterConfig": {"filters": [{"name": name, "field": source, "type": "Categorical", "howCreated": "Drillthrough"}]},
            "pageBinding": {"name": f"{page.key}_binding", "type": "Drillthrough", "referenceScope": "Default",
                            "acceptsFilterContext": "None",
                            "parameters": [{"name": f"Param_{name}", "boundFilter": name, "fieldExpr": source}]},
            "type": "Drillthrough"}


def _report_files() -> dict[str, str]:
    theme = {"name": BASE_THEME, "type": "SharedResources",
             "reportVersionAtImport": {"visual": "2.9.0", "report": "3.3.0", "page": "2.3.1"}}
    report = {
        "$schema": f"{REPORT_SCHEMAS}/report/3.3.0/schema.json", "themeCollection": {"baseTheme": theme},
        "resourcePackages": [{"name": "SharedResources", "type": "SharedResources", "items": [
            {"name": BASE_THEME, "path": f"BaseThemes/{BASE_THEME}.json", "type": "BaseTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "exportDataMode": "AllowSummarized",
                     "defaultDrillFilterOtherVisuals": True, "allowChangeFilterTypes": True,
                     "useEnhancedTooltips": True, "useDefaultAggregateDisplayName": True},
    }
    files = {
        "report.json": _json(report),
        "version.json": _json({"$schema": f"{REPORT_SCHEMAS}/versionMetadata/1.0.0/schema.json", "version": "2.0.0"}),
        "pages/pages.json": _json({"$schema": f"{REPORT_SCHEMAS}/pagesMetadata/1.1.0/schema.json",
                                   "pageOrder": [p.key for p in PAGES], "activePageName": PAGES[0].key}),
    }
    for page in PAGES:
        folder = f"pages/{page.key}"
        files[f"{folder}/page.json"] = _json({
            "$schema": f"{REPORT_SCHEMAS}/page/2.1.0/schema.json", "name": page.key, "displayName": page.title,
            "displayOption": "FitToPage", "height": 720, "width": 1280, **_drill_through(page)})
        for order, visual in enumerate(page.visuals):
            name, content = visual_json(page, visual, order)
            files[f"{folder}/visuals/{name}/visual.json"] = _json(content)
    return files


def _platform(kind: str) -> str:
    return _json({"$schema": f"{SCHEMAS}/gitIntegration/platformProperties/2.0.0/schema.json",
                  "metadata": {"type": kind, "displayName": NAME},
                  "config": {"version": "2.0", "logicalId": _guid(kind)}})


def render() -> dict[str, str]:
    """Every project file as relative path -> text."""
    report, model = f"{NAME}.Report", f"{NAME}.SemanticModel"
    theme = (Path(__file__).parent / "assets" / f"{BASE_THEME}.json").read_text(encoding="utf-8")
    return {
        f"{NAME}.pbip": _json({"version": "1.0", "artifacts": [{"report": {"path": report}}],
                               "settings": {"enableAutoRecovery": True}}),
        f"{report}/.platform": _platform("Report"),
        f"{report}/definition.pbir": _json({"version": "4.0", "datasetReference": {"byPath": {"path": f"../{model}"}}}),
        f"{report}/StaticResources/SharedResources/BaseThemes/{BASE_THEME}.json": theme,
        **{f"{report}/definition/{path}": text for path, text in _report_files().items()},
        f"{model}/.platform": _platform("SemanticModel"),
        f"{model}/definition.pbism": _json({"version": "4.2", "settings": {}}),
        **{f"{model}/definition/{path}": text for path, text in _model_files().items()},
    }


def owned_files(output: Path = OUTPUT) -> set[str]:
    """Files in the project folder, ignoring Desktop's machine-local .pbi folders."""
    return {p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file() and ".pbi" not in p.parts}


def main(output: Path = OUTPUT) -> None:
    files = render()
    for path, text in files.items():
        (output / path).parent.mkdir(parents=True, exist_ok=True)
        (output / path).write_text(text, encoding="utf-8", newline="\n")
    for stale in owned_files(output) - files.keys():
        (output / stale).unlink()
    print(f"Wrote {len(files)} files to {output}")


if __name__ == "__main__":
    main()
