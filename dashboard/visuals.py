"""Builders for PBIR visual.json content (visualContainer schema 2.10.0)."""
from dataclasses import dataclass, replace
from typing import NamedTuple

from dashboard.allocation_input import RESULT
from dashboard.model import TABLES

_MEASURES = {(t.name, m) for t in (*TABLES, RESULT) for m in t.measures}
_COLUMNS = {(t.name, c) for t in (*TABLES, RESULT) for c in t.columns}


class Box(NamedTuple):
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class Visual:
    key: str  # unique on its page
    box: Box
    body: dict
    filters: tuple[dict, ...] = ()


@dataclass(frozen=True)
class Page:
    key: str
    title: str
    visuals: tuple[Visual, ...]
    drill_field: str = ""  # drilling through on this 'table.column' opens the page filtered to one value


def literal(value: str | bool | int) -> dict:
    if isinstance(value, bool):
        text = str(value).lower()
    elif isinstance(value, int):
        text = f"{value}D"
    else:
        text = "'" + value.replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": text}}}


def field(ref: str) -> dict:
    """'table.name' as a column or measure expression. Unknown fields fail at build time."""
    table, name = ref.split(".", 1)
    kind = "Measure" if (table, name) in _MEASURES else "Column"
    if kind == "Column" and (table, name) not in _COLUMNS:
        raise KeyError(f"'{ref}' is not in the semantic model")
    return {kind: {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}


def _projections(refs: dict[str, str]) -> dict:
    return {"projections": [{"field": field(ref), "queryRef": ref, "nativeQueryRef": ref.split(".", 1)[1],
                             "displayName": label} for ref, label in refs.items()]}


def _container(title: str) -> dict:
    return {"title": [{"properties": {"show": literal(True), "text": literal(title), "fontSize": literal(11)}}],
            "border": [{"properties": {"show": literal(True)}}]}


def _query_visual(kind: str, title: str, roles: dict[str, dict[str, str]], objects: dict | None = None,
                  sort: tuple[str, str] | None = None) -> dict:
    query: dict = {"queryState": {role: _projections(refs) for role, refs in roles.items()}}
    if sort:
        query["sortDefinition"] = {"sort": [{"field": field(sort[0]), "direction": sort[1]}]}
    return {"visualType": kind, "query": query, "objects": objects or {},
            "visualContainerObjects": _container(title), "drillFilterOtherVisuals": True}


def card(key: str, box: Box, title: str, measure: str, colour: str | None = None, size: int = 16) -> Visual:
    default = {"selector": {"id": "default"}}
    value: dict = {"fontSize": literal(size)}
    if colour:
        value["fontColor"] = {"solid": {"color": {"expr": field(colour)}}}
    objects = {"label": [{"properties": {"show": literal(False)}, **default}],
               "value": [{"properties": value, **default}]}
    return Visual(key, box, _query_visual("cardVisual", title, {"Data": {measure: title}}, objects))


def table(key: str, box: Box, title: str, fields: dict[str, str], sort: tuple[str, str] | None = None,
          filters: tuple[dict, ...] = ()) -> Visual:
    font = [{"properties": {"fontSize": literal(9)}}]
    objects = {"total": [{"properties": {"totals": literal(False)}}], "values": font, "columnHeaders": font}
    return Visual(key, box, _query_visual("tableEx", title, {"Values": fields}, objects, sort), filters)


def line(key: str, box: Box, title: str, x: str, y: dict[str, str]) -> Visual:
    no_title = [{"properties": {"showAxisTitle": literal(False)}}]
    return Visual(key, box, _query_visual("lineChart", title, {"Category": {x: "Date"}, "Y": y},
                                          {"categoryAxis": no_title, "valueAxis": no_title}, (x, "Ascending")))


def bar(key: str, box: Box, title: str, category: str, y: dict[str, str], sort: tuple[str, str]) -> Visual:
    return Visual(key, box, _query_visual("clusteredBarChart", title, {"Category": {category: "Ticker"}, "Y": y},
                                          sort=sort))


def matrix(key: str, box: Box, title: str, rows: str, columns: str, value: str,
           filters: tuple[dict, ...] = ()) -> Visual:
    """Rows by columns without subtotals."""
    objects = {"subTotals": [{"properties": {"rowSubtotals": literal(False), "columnSubtotals": literal(False)}}]}
    roles = {"Rows": {rows: "Ticker"}, "Columns": {columns: "Ticker"}, "Values": {value: title}}
    return Visual(key, box, _query_visual("pivotTable", title, roles, objects), filters)


def explain(visual: Visual, text: str) -> Visual:
    """Add a help icon whose tooltip explains the visual."""
    objects = {**visual.body["visualContainerObjects"],
               "visualHeader": [{"properties": {"show": literal(True), "showTooltipButton": literal(True)}}],
               "visualHeaderTooltip": [{"properties": {"text": literal(text)}}]}
    return replace(visual, body={**visual.body, "visualContainerObjects": objects})


def slicer(key: str, box: Box, title: str, column: str, direction: str = "Ascending") -> Visual:
    """A single-choice dropdown that keeps its selection across pages."""
    objects = {"data": [{"properties": {"mode": literal("Dropdown")}}],
               "selection": [{"properties": {"strictSingleSelect": literal(True)}}],
               "header": [{"properties": {"show": literal(False)}}]}
    body = _query_visual("slicer", title, {"Values": {column: title}}, objects, (column, direction))
    group = {"groupName": column.split(".")[1], "fieldChanges": True, "filterChanges": True}
    return Visual(key, box, {**body, "syncGroup": group})


def text(key: str, box: Box, heading: str, body: str = "", size: int = 11) -> Visual:
    runs = [{"textRuns": [{"value": heading, "textStyle": {"fontWeight": "bold", "fontSize": f"{size}pt"}}]}]
    if body:
        runs.append({"textRuns": [{"value": body, "textStyle": {"fontSize": "10pt"}}]})
    return Visual(key, box, {"visualType": "textbox", "objects": {"general": [{"properties": {"paragraphs": runs}}]}})


def page_button(key: str, box: Box, label: str, page_name: str) -> Visual:
    objects = {"text": [{"properties": {"show": literal(True)}},
                        {"properties": {"text": literal(label)}, "selector": {"id": "default"}}]}
    link = {"show": literal(True), "type": literal("PageNavigation"), "navigationSection": literal(page_name)}
    return Visual(key, box, {"visualType": "actionButton", "objects": objects,
                             "visualContainerObjects": {"visualLink": [{"properties": link}]}})


def equals(ref: str, value: int | str) -> dict:
    """A visual-level filter keeping rows where a whole-number or text column equals value."""
    constant = f"{value}L" if isinstance(value, int) else literal(value)["expr"]["Literal"]["Value"]
    table_name, column = ref.split(".", 1)
    source = {"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": column}}
    condition = {"In": {"Expressions": [source], "Values": [[{"Literal": {"Value": constant}}]]}}
    return {"name": f"{column}_equals_{value}", "field": field(ref), "type": "Categorical",
            "filter": {"Version": 2, "From": [{"Name": "t", "Entity": table_name, "Type": 0}],
                       "Where": [{"Condition": condition}]}}


def selectors() -> tuple[Visual, Visual]:
    """The review selectors, in the same place on every page."""
    return (slicer("select portfolio", Box(560, 8, 420, 60), "Portfolio", "pbi_reviews.portfolio_label"),
            slicer("select as-of date", Box(992, 8, 272, 60), "Review as of", "pbi_reviews.as_of_label", "Descending"))
