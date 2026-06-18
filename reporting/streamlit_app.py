"""CampaignCanary — Streamlit quick-view over the marketing-data-ops warehouse.

Reads the conformed dbt marts and the anomaly monitor's alerts table from the
local DuckDB warehouse (dev.duckdb) and renders three views:
  1. Blended CAC by channel over time
  2. Spend vs. new paid subscriptions
  3. Data-quality / anomaly scorecard (from main_monitoring.alerts)

ALL DATA IS SYNTHETIC / ILLUSTRATIVE — not a real ad account.

Setup + run (VS Code integrated terminal, from the project root):
    python3 -m venv .venv-streamlit
    .venv-streamlit/bin/pip install -r reporting/requirements-streamlit.txt
    .venv-streamlit/bin/streamlit run reporting/streamlit_app.py

Prereqs: build the warehouse first (`.venv/bin/dbt build`) and, for the
scorecard, run the monitor (`.venv/bin/python monitoring/anomaly_monitor.py`).
"""
from pathlib import Path

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

DUCKDB_PATH = Path(__file__).resolve().parents[1] / "dev.duckdb"

st.set_page_config(page_title="CampaignCanary", page_icon="🐤", layout="wide")


@st.cache_data(show_spinner=False)
def query(sql: str) -> pd.DataFrame:
    con = duckdb.connect(str(DUCKDB_PATH), read_only=True)
    try:
        return con.execute(sql).df()
    finally:
        con.close()


def table_exists(qualified: str) -> bool:
    schema, _, name = qualified.partition(".")
    try:
        df = query(
            "select 1 from information_schema.tables "
            f"where table_schema = '{schema}' and table_name = '{name}' limit 1"
        )
        return not df.empty
    except Exception:
        return False


st.title("🐤 CampaignCanary")
st.caption(
    "Marketing Data Operations — streaming subscriber-acquisition (Pluto TV / Paramount+). "
    "**All data is synthetic / illustrative.**"
)

if not DUCKDB_PATH.exists():
    st.error("No warehouse found. Build it first:  `.venv/bin/dbt build`  (from the project root).")
    st.stop()

cac = query(
    """
    select channel, activity_date, spend_usd, new_paid_subscriptions, blended_cac_usd
    from main_marts.rpt_blended_cac
    order by activity_date, channel
    """
)
cac["activity_date"] = pd.to_datetime(cac["activity_date"])

# ---- KPI row ---------------------------------------------------------------
total_spend = float(cac["spend_usd"].sum())
total_subs = int(cac["new_paid_subscriptions"].sum())
blended = total_spend / total_subs if total_subs else float("nan")
k1, k2, k3 = st.columns(3)
k1.metric("Total spend (synthetic)", f"${total_spend:,.0f}")
k2.metric("New paid subscriptions", f"{total_subs:,}")
k3.metric("Blended CAC", f"${blended:,.2f}")

# ---- 1. Blended CAC over time ---------------------------------------------
st.subheader("Blended CAC by channel")
cac_chart = (
    alt.Chart(cac.dropna(subset=["blended_cac_usd"]))
    .mark_line(point=True)
    .encode(
        x=alt.X("activity_date:T", title="Date"),
        y=alt.Y("blended_cac_usd:Q", title="Blended CAC (USD)"),
        color=alt.Color("channel:N", title="Channel"),
        tooltip=["channel", "activity_date", alt.Tooltip("blended_cac_usd:Q", format="$.2f")],
    )
    .properties(height=320)
)
st.altair_chart(cac_chart, use_container_width=True)
st.caption("The injected TikTok discrepancy surfaces as a CAC spike on 2026-06-13…15.")

# ---- 2. Spend vs. subscriptions -------------------------------------------
st.subheader("Spend vs. new paid subscriptions, by channel")
by_channel = (
    cac.groupby("channel", as_index=False)
    .agg(spend_usd=("spend_usd", "sum"), new_paid_subscriptions=("new_paid_subscriptions", "sum"))
)
c1, c2 = st.columns(2)
c1.altair_chart(
    alt.Chart(by_channel).mark_bar().encode(
        x=alt.X("channel:N", title="Channel"),
        y=alt.Y("spend_usd:Q", title="Spend (USD)"),
        color="channel:N",
        tooltip=["channel", alt.Tooltip("spend_usd:Q", format="$,.0f")],
    ).properties(height=300, title="Total spend"),
    use_container_width=True,
)
c2.altair_chart(
    alt.Chart(by_channel).mark_bar().encode(
        x=alt.X("channel:N", title="Channel"),
        y=alt.Y("new_paid_subscriptions:Q", title="New paid subs"),
        color="channel:N",
        tooltip=["channel", "new_paid_subscriptions"],
    ).properties(height=300, title="New paid subscriptions"),
    use_container_width=True,
)

# ---- 3. Data-quality / anomaly scorecard ----------------------------------
st.subheader("Data-quality & anomaly scorecard")
if not table_exists("main_monitoring.alerts"):
    st.info("No `alerts` table yet. Run the monitor:  "
            "`.venv/bin/python monitoring/anomaly_monitor.py`")
else:
    alerts = query(
        """
        select alert_type, severity, channel, activity_date, metric,
               observed_value, expected_value, deviation, description
        from main_monitoring.alerts
        order by severity, channel, activity_date
        """
    )
    if alerts.empty:
        st.success("No anomalies detected in the current build. ✅")
    else:
        crit = int((alerts["severity"] == "critical").sum())
        warn = int((alerts["severity"] == "warning").sum())
        s1, s2, s3 = st.columns(3)
        s1.metric("Total alerts", len(alerts))
        s2.metric("Critical", crit)
        s3.metric("Warning", warn)
        st.dataframe(alerts, use_container_width=True, hide_index=True)

st.caption("CampaignCanary · synthetic data · built with dbt + DuckDB + the Anthropic Claude API.")
