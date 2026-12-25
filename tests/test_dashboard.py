import csv
import json
import re

import pytest

from dashboard.allocation_input import RESULT
from dashboard.build_report import OUTPUT, owned_files, render
from dashboard.model import ASSETS, DIMENSION, KEY, TABLES
from dashboard.pages import PAGES
from dashboard.visuals import field
from database.connection import connect
from database.queries import dashboard_headlines
from pipeline.context import ReviewSettings
from pipeline.review import run_review
from scripts.reconcile_dashboard import main as reconcile
from tests.portfolio_helpers import build_database, fetch, make_portfolio
from tests.test_similar_regimes import macro_rows

FAST = ReviewSettings(history_days=60, asset_history_days=60, n_paths=100, horizon_days=5)
FACTS = [t for t in TABLES if t.name not in (DIMENSION, ASSETS)]
ON_DEMAND = {"pbi_scenario_weights", "pbi_replay_path", "pbi_allocation_searches"}  # tested in test_scenario_views
COLUMNS = {t.name: set(t.columns) for t in (*TABLES, RESULT)}


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    """Portfolio 'calm' is within policy, 'risky' breaches and has a limit that cannot be checked."""
    path = str(tmp_path_factory.mktemp("dashboard") / "risk.db")
    build_database(path, [
        make_portfolio("calm", weights={"SPY": 0.6, "TLT": 0.4}, limits={"max_volatility": 0.9}),
        make_portfolio("risky", weights={"BTC-USD": 1.0}, limits={"max_volatility": 0.05, "min_effective_bets": 2}),
    ])
    with connect(path) as conn:
        conn.executemany("INSERT INTO raw_macro (indicator_name, date, indicator_value) VALUES (?, ?, ?)",
                         macro_rows())
        conn.commit()
        for seed in (1, 2):  # the second run replaces the first as the latest for the same date
            for pid in ("calm", "risky"):
                assert run_review(conn, pid, "2024-12-31", seed=seed, settings=FAST).status == "complete"
        run_review(conn, "calm", "2024-11-29", settings=FAST)
        # Make one stored check unknown, so the report's three states can be tested.
        conn.execute("UPDATE policy_checks SET status = 'unknown', severity = 'unknown', current_value = NULL, "
                     "distance_to_limit = NULL WHERE limit_name = 'min_effective_bets'")
    return path


@pytest.fixture
def conn(db):
    with connect(db) as connection:
        yield connection


def bound_fields(node):
    """Every (table, name) bound anywhere in a visual."""
    if isinstance(node, dict):
        for kind in ("Column", "Measure"):
            source = node.get(kind, {}).get("Expression", {}).get("SourceRef", {}) if kind in node else {}
            if "Entity" in source:
                yield kind, source["Entity"], node[kind]["Property"]
        node = list(node.values())
    if isinstance(node, list):
        for item in node:
            yield from bound_fields(item)


def test_committed_project_matches_the_generator():
    files = render()
    assert owned_files() == set(files)
    changed = [p for p, text in files.items() if (OUTPUT / p).read_text(encoding="utf-8") != text]
    assert not changed, "run python -m dashboard.build_report"


def test_project_json_and_page_index_are_valid():
    files = {p: json.loads(t) for p, t in render().items() if p.endswith((".json", ".pbip", ".pbir", ".pbism"))}
    index = next(v for p, v in files.items() if p.endswith("pages.json"))
    assert index["pageOrder"] == [p.key for p in PAGES]
    for path, content in files.items():
        if path.endswith(("page.json", "visual.json")):
            assert content["name"] == path.split("/")[-2]


def test_no_personal_path_is_written():
    assert not [p for p, t in render().items() if re.search(r"\\Users\\|/Users/", t)]


def test_visual_fields_exist_in_the_model():
    measures = {(t.name, m) for t in (*TABLES, RESULT) for m in t.measures}
    found = 0
    for path, text in render().items():
        if path.endswith("visual.json"):
            for kind, table, name in bound_fields(json.loads(text)):
                found += 1
                assert (table, name) in measures if kind == "Measure" else name in COLUMNS[table], path
    assert found > 30
    with pytest.raises(KeyError):
        field("pbi_reviews.not_a_field")


def test_names_do_not_clash_when_case_is_ignored():
    """Desktop refuses a project in which a measure and a column, or two measures, share a name."""
    measures = [m.lower() for t in (*TABLES, RESULT) for m in t.measures]
    assert len(measures) == len(set(measures))
    for table in (*TABLES, RESULT):
        assert not {m.lower() for m in table.measures} & {c.lower() for c in table.columns}, table.name


def test_queries_keep_missing_values_missing(conn):
    """Power BI loads NULL numbers as 0 unless they arrive as empty text and are converted in the query."""
    for table in TABLES:
        text = next(t for p, t in render().items() if p.endswith(f"tables/{table.name}.tmdl"))
        assert 'Table.ReplaceValue(Source, "", null' in text
        sql = re.search(r'"(SELECT .+? FROM \w+)"', text).group(1)
        for row in fetch(conn, sql):
            assert all(isinstance(value, str) for value in row.values()), table.name


def test_measures_reference_existing_columns_and_never_aggregate():
    for table in TABLES:
        for name, dax in table.measures.items():
            for ref_table, column in re.findall(r"(\w+)\[(\w+)\]", dax):
                assert column in COLUMNS[ref_table], name
            assert not re.search(r"\b(SUM|AVERAGE|MAX|MIN)X?\(", dax), name
            assert dax.count("(") == dax.count(")"), name
            if name != "Policy Status Colour":
                assert dax.startswith(f"IF(HASONEVALUE({DIMENSION}[{KEY}])"), name


def test_visuals_do_not_overlap_and_fit_the_page():
    for page in PAGES:
        boxes = [v.box for v in page.visuals]
        for i, a in enumerate(boxes):
            assert a.x + a.width <= 1280 and a.y + a.height <= 720
            for b in boxes[i + 1:]:
                assert (a.x + a.width <= b.x or b.x + b.width <= a.x
                        or a.y + a.height <= b.y or b.y + b.height <= a.y), (page.key, a, b)


def test_facts_relate_only_to_reviews_and_assets_in_one_direction():
    text = next(t for p, t in render().items() if p.endswith("relationships.tmdl"))
    links = re.findall(r"fromColumn: (.+)\n\ttoColumn: (.+)", text)
    assert links == ([(f"{t.name}.{KEY}", f"{DIMENSION}.{KEY}") for t in FACTS]
                     + [(f"{t.name}.{t.asset}", f"{ASSETS}.ticker") for t in FACTS if t.asset])
    assert len(set(re.findall(r"relationship (.+)", text))) == len(links)
    assert "crossFilteringBehavior" not in text and "Cardinality" not in text


@pytest.mark.parametrize("table", TABLES, ids=lambda t: t.name)
def test_model_columns_match_the_view(conn, table):
    assert set(table.columns) == {c["name"] for c in fetch(conn, f"PRAGMA table_info({table.name})")}


def test_reviews_hold_the_latest_run_once_per_portfolio_and_date(conn):
    reviews = fetch(conn, "SELECT * FROM pbi_reviews")
    keys = [(r["portfolio_id"], r["as_of_date"]) for r in reviews]
    assert sorted(keys) == [("calm", "2024-11-29"), ("calm", "2024-12-31"), ("risky", "2024-12-31")]
    latest = {r["calculation_run_id"] for r in fetch(conn, "SELECT calculation_run_id FROM calculation_runs "
                                                           "WHERE seed = 2")}
    assert {r["calculation_run_id"] for r in reviews if r["as_of_date"] == "2024-12-31"} == latest
    assert {r["is_latest"] for r in reviews if r["as_of_date"] == "2024-11-29"} == {0}


@pytest.mark.parametrize("table", FACTS, ids=lambda t: t.name)
def test_every_fact_row_belongs_to_one_listed_review(conn, table):
    orphans = fetch(conn, f"SELECT 1 FROM {table.name} WHERE {KEY} NOT IN (SELECT {KEY} FROM pbi_reviews)")
    runs = {r[KEY] for r in fetch(conn, f"SELECT DISTINCT {KEY} FROM {table.name}")}
    assert not orphans
    assert runs or table.name in ON_DEMAND


def test_selecting_one_review_shows_only_its_portfolio(conn):
    for pid, tickers in (("calm", {"SPY", "TLT"}), ("risky", {"BTC-USD"})):
        run_id = fetch(conn, f"SELECT {KEY} FROM pbi_reviews WHERE portfolio_id = ? AND is_latest = 1", pid)[0][KEY]

        def values(table, column):
            return {r[column] for r in fetch(conn, f"SELECT {column} FROM {table} WHERE {KEY} = ?", run_id)}

        assert values("pbi_holdings", "ticker") == values("pbi_asset_risk", "ticker") == tickers
        assert values("pbi_risk_changes", "subject") == tickers | {"portfolio"}
        assert values("pbi_events", "subject_label") <= tickers | {"Portfolio"}


def test_policy_states_are_distinct(conn):
    states = {r["portfolio_id"]: r for r in fetch(conn, "SELECT * FROM pbi_reviews WHERE is_latest = 1")}
    assert states["calm"]["policy_status"] == "within"
    risky = states["risky"]
    assert (risky["policy_status"], risky["breach_count"], risky["unknown_count"]) == ("breach", 1, 1)


def test_views_match_the_independent_reconciliation(conn):
    for row in dashboard_headlines(conn):
        run_id = row[KEY]
        current = fetch(conn, f"SELECT * FROM pbi_portfolio_risk WHERE {KEY} = ? AND is_current = 1", run_id)
        assert [(r["risk_score"], r["volatility"]) for r in current] == [(row["risk_score"], row["volatility"])]
        changes = fetch(conn, f"SELECT * FROM pbi_risk_changes WHERE {KEY} = ? AND is_portfolio = 1 "
                              "AND metric = 'risk_score'", run_id)
        assert [(c["change_7d"], c["change_30d"]) for c in changes] == [
            (row["score_change_7d"], row["score_change_30d"])]
        attention = fetch(conn, f"SELECT 1 FROM pbi_events WHERE {KEY} = ? AND needs_attention = 1", run_id)
        assert len(attention) == row["open_events"]


def test_reconciliation_export(db, tmp_path, capsys):
    out = tmp_path / "out.csv"
    assert reconcile(["--db", db, "--out", str(out)]) == 0
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert len(rows) == 3
    assert {r["portfolio_id"]: r["breaches"] for r in rows} == {"calm": "0", "risky": "1"}
    empty = build_database(str(tmp_path / "empty.db"))
    assert reconcile(["--db", empty, "--out", str(out)]) == 1
    assert "No complete reviews" in capsys.readouterr().out


def test_every_related_asset_is_listed_once(conn):
    """Relationships ignore case, so 'portfolio' and 'Portfolio' are the same asset."""
    assets = [r["ticker"].lower() for r in fetch(conn, f"SELECT ticker FROM {ASSETS}")]
    assert len(assets) == len(set(assets))
    for table in (t for t in FACTS if t.asset):
        used = {r[table.asset].lower() for r in fetch(conn, f"SELECT DISTINCT {table.asset} FROM {table.name}")}
        assert used <= set(assets), table.name


def test_risk_pages_drill_through_to_one_asset():
    files = render()
    page = json.loads(next(t for p, t in files.items() if p.endswith("asset_changes/page.json")))
    [filtered], [parameter] = page["filterConfig"]["filters"], page["pageBinding"]["parameters"]
    assert page["type"] == page["pageBinding"]["type"] == filtered["howCreated"] == "Drillthrough"
    assert parameter["boundFilter"] == filtered["name"] and parameter["fieldExpr"] == filtered["field"]
    assert page["pageBinding"]["acceptsFilterContext"] == "None"  # otherwise hidden filters of the source page stay
    asset = ("Column", ASSETS, "ticker")
    for source, count in (("portfolio_review", 2), ("risk_decomposition", 2)):  # visuals that offer the drill-through
        visuals = [json.loads(t) for p, t in files.items() if f"/{source}/visuals/" in p]
        assert sum(asset in set(bound_fields(v)) for v in visuals) == count, source


def test_portfolio_changes_ignore_a_selected_asset():
    measures = next(t for t in TABLES if t.name == "pbi_risk_changes").measures
    for name in ("Risk Score Change 7d / 30d", "Volatility Change 7d / 30d"):
        assert measures[name].count("REMOVEFILTERS(pbi_assets)") == 2
