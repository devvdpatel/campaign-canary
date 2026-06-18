"""Read-only DuckDB tools for the Claude anomaly-triage assistant.

Every tool runs against a READ-ONLY DuckDB connection, and `run_sql` additionally
rejects anything that is not a single SELECT/WITH statement. This is the same
guardrail used in the worldcup-stats-mcp project, adapted for the marketing-ops
warehouse. The assistant can read marts, the alerts table, and dbt artifacts —
it can never mutate the warehouse.
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DUCKDB_PATH = PROJECT_ROOT / "dev.duckdb"
RUN_RESULTS_PATH = PROJECT_ROOT / "target" / "run_results.json"

# A single SELECT/WITH statement only — block writes, DDL, multi-statement, PRAGMA.
_FORBIDDEN = (
    "insert", "update", "delete", "drop", "create", "alter", "replace",
    "attach", "copy", "pragma", "call", "export", "install", "load", "set",
    "truncate", "grant", "revoke", "merge", "vacuum",
)


def _connect():
    return duckdb.connect(str(DUCKDB_PATH), read_only=True)


def _query(sql: str, params: list | None = None) -> str:
    con = _connect()
    try:
        df = con.execute(sql, params or []).df()
    finally:
        con.close()
    if df.empty:
        return "No rows found."
    return df.to_string(index=False)


def list_tables() -> str:
    """List the queryable tables/views and their columns across all schemas
    (marts, monitoring, staging). Call this before run_sql to learn the schema."""
    con = _connect()
    try:
        rows = con.execute("""
            select table_schema, table_name
            from information_schema.tables
            where table_schema not in ('information_schema')
            order by table_schema, table_name
        """).fetchall()
        out = []
        for schema, name in rows:
            cols = [r[0] for r in con.execute(
                "select column_name from information_schema.columns "
                "where table_schema = ? and table_name = ? order by ordinal_position",
                [schema, name],
            ).fetchall()]
            out.append(f"{schema}.{name}: {', '.join(cols)}")
        return "\n".join(out) if out else "No tables found (run `dbt build` first)."
    finally:
        con.close()


def get_alerts(severity: str | None = None, channel: str | None = None) -> str:
    """Return rows from the anomaly monitor's alerts table, optionally filtered by
    severity ('critical'/'warning') or channel ('meta'/'google'/'tiktok')."""
    clauses, params = [], []
    if severity:
        clauses.append("severity = ?")
        params.append(severity)
    if channel:
        clauses.append("channel = ?")
        params.append(channel)
    where = ("where " + " and ".join(clauses)) if clauses else ""
    return _query(
        f"select alert_type, severity, channel, activity_date, metric, "
        f"observed_value, expected_value, deviation, description "
        f"from main_monitoring.alerts {where} "
        f"order by severity, channel, activity_date",
        params,
    )


def blended_cac(channel: str | None = None, start_date: str | None = None,
                end_date: str | None = None) -> str:
    """Blended CAC report rows (spend, subs, blended CAC, 7-day rolling CAC) per
    channel/day. Optionally filter by channel and/or an inclusive date range
    (YYYY-MM-DD)."""
    clauses, params = [], []
    if channel:
        clauses.append("channel = ?")
        params.append(channel)
    if start_date:
        clauses.append("activity_date >= ?")
        params.append(start_date)
    if end_date:
        clauses.append("activity_date <= ?")
        params.append(end_date)
    where = ("where " + " and ".join(clauses)) if clauses else ""
    return _query(
        f"select channel, activity_date, spend_usd, new_paid_subscriptions, "
        f"blended_cac_usd, rolling_7d_cac_usd from main_marts.rpt_blended_cac "
        f"{where} order by channel, activity_date",
        params,
    )


def spend_vs_billing(channel: str | None = None) -> str:
    """Reconcile platform-REPORTED spend (from fct_ad_performance) against finance
    BILLED spend (the finance_billing seed) per channel/day, with the absolute and
    percent difference. The place to confirm a spend discrepancy."""
    clause, params = "", []
    if channel:
        clause = "where r.channel = ?"
        params.append(channel)
    return _query(
        f"""
        with reported as (
            select channel, ad_date as activity_date, sum(spend_usd) as reported_spend_usd
            from main_marts.fct_ad_performance group by 1, 2
        ),
        billed as (
            select platform as channel, cast(billing_date as date) as activity_date,
                   sum(billed_spend_usd) as billed_spend_usd
            from main_raw.finance_billing group by 1, 2
        )
        select r.channel, r.activity_date,
               round(r.reported_spend_usd, 2) as reported_spend_usd,
               round(b.billed_spend_usd, 2)   as billed_spend_usd,
               round(r.reported_spend_usd - b.billed_spend_usd, 2) as diff_usd,
               round(100.0 * (r.reported_spend_usd - b.billed_spend_usd)
                     / nullif(b.billed_spend_usd, 0), 1) as pct_diff
        from reported r
        join billed b on r.channel = b.channel and r.activity_date = b.activity_date
        {clause}
        order by abs(r.reported_spend_usd - b.billed_spend_usd) desc
        """,
        params,
    )


def dbt_test_results() -> str:
    """Summarize the latest dbt test outcomes from target/run_results.json
    (status per test node). Shows which data-quality / reconciliation tests
    passed, warned, or failed in the last `dbt build`."""
    if not RUN_RESULTS_PATH.exists():
        return "No dbt run_results.json found yet — run `dbt build` first."
    data = json.loads(RUN_RESULTS_PATH.read_text())
    lines = []
    for r in data.get("results", []):
        node = r.get("unique_id", "")
        if not node.startswith("test."):  # dbt test node ids look like 'test.<project>.<name>'
            continue
        status = r.get("status", "")
        failures = r.get("failures", 0)
        name = node.split(".")[-1]
        if status in ("warn", "fail", "error") or failures:
            lines.append(f"{status.upper():5s} ({failures}) {name}")
    if not lines:
        return "All dbt tests passed (no warnings or failures in the last build)."
    return "Non-passing dbt tests in the last build:\n" + "\n".join(sorted(lines))


def run_sql(query: str) -> str:
    """Run ONE read-only SQL SELECT/WITH query against the warehouse. Use
    list_tables first to see schemas/columns. Schemas: main_marts (fct_*, dim_*,
    rpt_blended_cac), main_monitoring (alerts), main_raw (finance_billing),
    main_staging (stg_*). Only a single SELECT/WITH statement is allowed."""
    stripped = query.strip().rstrip(";").lstrip("(").lstrip()
    low = stripped.lower()
    if not low.startswith(("select", "with")):
        return "Only read-only SELECT/WITH queries are allowed."
    if ";" in query.strip().rstrip(";"):
        return "Only a single statement is allowed (no semicolons mid-query)."
    if any(low.startswith(tok) or f" {tok} " in low for tok in _FORBIDDEN):
        return "Query rejected: it contains a write/DDL keyword. Read-only access only."
    try:
        return _query(query)
    except Exception as exc:  # surface SQL errors back to the model
        return f"SQL error: {exc}"


# Tool registry: (callable, JSON schema) exposed to Claude's tool-use API.
TOOLS = [
    (list_tables, {
        "name": "list_tables",
        "description": list_tables.__doc__,
        "input_schema": {"type": "object", "properties": {}},
    }),
    (get_alerts, {
        "name": "get_alerts",
        "description": get_alerts.__doc__,
        "input_schema": {
            "type": "object",
            "properties": {
                "severity": {"type": "string", "enum": ["critical", "warning"]},
                "channel": {"type": "string", "enum": ["meta", "google", "tiktok"]},
            },
        },
    }),
    (blended_cac, {
        "name": "blended_cac",
        "description": blended_cac.__doc__,
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "enum": ["meta", "google", "tiktok"]},
                "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD"},
            },
        },
    }),
    (spend_vs_billing, {
        "name": "spend_vs_billing",
        "description": spend_vs_billing.__doc__,
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "enum": ["meta", "google", "tiktok"]},
            },
        },
    }),
    (dbt_test_results, {
        "name": "dbt_test_results",
        "description": dbt_test_results.__doc__,
        "input_schema": {"type": "object", "properties": {}},
    }),
    (run_sql, {
        "name": "run_sql",
        "description": run_sql.__doc__,
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    }),
]

TOOL_FUNCS = {schema["name"]: fn for fn, schema in TOOLS}
TOOL_SCHEMAS = [schema for _, schema in TOOLS]
