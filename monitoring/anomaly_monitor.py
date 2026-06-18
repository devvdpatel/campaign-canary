"""Anomaly & latency monitor for the marketing-data-ops warehouse.

Reads the conformed marts in DuckDB and writes an `alerts` table (schema:
main_monitoring) describing anything that looks wrong. This is the pipeline-
monitoring layer the Paramount JD calls out: "monitor pipelines for anomalies,
failures, and latency." The Claude triage assistant and the Streamlit dashboard
both read this table.

Four detector families
-----------------------
1. SPEND SPIKE/DROP  — rolling z-score of daily spend per channel. A |z| above
   the threshold flags a day whose spend is far from its recent trailing mean.
   (Catches the injected TikTok double-count: spend jumps ~2x for 3 days.)
2. CAC SPIKE/DROP    — rolling z-score of blended CAC per channel. Spend up with
   subscriptions flat shows up here even when spend alone looks plausible.
3. FRESHNESS         — for each source/channel, the lag between its latest date
   and the newest date in the warehouse. A stale feed = a latency/stall failure.
4. NULL-RATE JUMP    — per source, the share of NULL values in key columns vs a
   baseline; a jump means a schema/parse change upstream.

Run (VS Code integrated terminal, from the project root):
    .venv/bin/python monitoring/anomaly_monitor.py

Idempotent: it DROPs and recreates main_monitoring.alerts each run, then prints a
summary. Deterministic given the deterministic synthetic data.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DUCKDB_PATH = PROJECT_ROOT / "dev.duckdb"

# Detection thresholds (documented + tunable).
ROLLING_WINDOW = 7          # trailing days for the rolling baseline
Z_THRESHOLD = 2.5           # |z-score| above this is an anomaly
MIN_OBS_FOR_Z = 5           # need at least this many trailing points to score
FRESHNESS_MAX_LAG_DAYS = 2  # a source older than this vs the newest date is stale
NULL_RATE_JUMP = 0.10       # +10pp null-rate vs baseline is a jump

ALERT_COLUMNS = [
    "alert_id", "detected_at", "alert_type", "severity", "channel",
    "activity_date", "metric", "observed_value", "expected_value",
    "deviation", "description",
]


def _rolling_z(df: pd.DataFrame, value_col: str) -> pd.DataFrame:
    """Add trailing rolling mean/std and a z-score per channel (excludes the
    current row from its own baseline by shifting one day)."""
    out = []
    for channel, g in df.sort_values("activity_date").groupby("channel"):
        g = g.copy()
        prior = g[value_col].shift(1)
        g["roll_mean"] = prior.rolling(ROLLING_WINDOW, min_periods=MIN_OBS_FOR_Z).mean()
        g["roll_std"] = prior.rolling(ROLLING_WINDOW, min_periods=MIN_OBS_FOR_Z).std()
        g["zscore"] = (g[value_col] - g["roll_mean"]) / g["roll_std"].replace(0, pd.NA)
        out.append(g)
    return pd.concat(out, ignore_index=True)


def detect_spend_anomalies(con) -> list[dict]:
    df = con.execute("""
        select channel, activity_date, spend_usd
        from main_marts.rpt_blended_cac
        order by channel, activity_date
    """).df()
    df = _rolling_z(df, "spend_usd")
    alerts = []
    for _, r in df.iterrows():
        z = r["zscore"]
        if pd.isna(z) or abs(z) < Z_THRESHOLD:
            continue
        direction = "spike" if z > 0 else "drop"
        alerts.append(dict(
            alert_type=f"spend_{direction}",
            severity="critical" if abs(z) >= 4 else "warning",
            channel=r["channel"],
            activity_date=r["activity_date"],
            metric="spend_usd",
            observed_value=round(float(r["spend_usd"]), 2),
            expected_value=round(float(r["roll_mean"]), 2),
            deviation=round(float(z), 2),
            description=(f"{r['channel']} spend {direction}: ${r['spend_usd']:.0f} vs "
                         f"~${r['roll_mean']:.0f} trailing avg (z={z:.1f})."),
        ))
    return alerts


def detect_cac_anomalies(con) -> list[dict]:
    df = con.execute("""
        select channel, activity_date, blended_cac_usd
        from main_marts.rpt_blended_cac
        where blended_cac_usd is not null
        order by channel, activity_date
    """).df()
    df = _rolling_z(df, "blended_cac_usd")
    alerts = []
    for _, r in df.iterrows():
        z = r["zscore"]
        if pd.isna(z) or abs(z) < Z_THRESHOLD:
            continue
        direction = "spike" if z > 0 else "drop"
        alerts.append(dict(
            alert_type=f"cac_{direction}",
            severity="critical" if abs(z) >= 4 else "warning",
            channel=r["channel"],
            activity_date=r["activity_date"],
            metric="blended_cac_usd",
            observed_value=round(float(r["blended_cac_usd"]), 2),
            expected_value=round(float(r["roll_mean"]), 2),
            deviation=round(float(z), 2),
            description=(f"{r['channel']} blended CAC {direction}: "
                         f"${r['blended_cac_usd']:.0f} vs ~${r['roll_mean']:.0f} "
                         f"trailing avg (z={z:.1f})."),
        ))
    return alerts


def detect_freshness(con) -> list[dict]:
    """Per-channel freshness: lag between a channel's latest ad_date and the newest
    ad_date across all channels. A stale channel = a stalled/late feed."""
    df = con.execute("""
        with per_channel as (
            select channel, max(ad_date) as last_date
            from main_marts.fct_ad_performance group by 1
        ),
        overall as (select max(ad_date) as newest from main_marts.fct_ad_performance)
        select p.channel, p.last_date, o.newest,
               date_diff('day', p.last_date, o.newest) as lag_days
        from per_channel p cross join overall o
    """).df()
    alerts = []
    for _, r in df.iterrows():
        if int(r["lag_days"]) <= FRESHNESS_MAX_LAG_DAYS:
            continue
        alerts.append(dict(
            alert_type="freshness_lag",
            severity="critical",
            channel=r["channel"],
            activity_date=r["last_date"],
            metric="lag_days",
            observed_value=float(r["lag_days"]),
            expected_value=float(FRESHNESS_MAX_LAG_DAYS),
            deviation=float(r["lag_days"] - FRESHNESS_MAX_LAG_DAYS),
            description=(f"{r['channel']} feed is stale: last data {r['last_date']}, "
                         f"{int(r['lag_days'])} days behind the newest source date "
                         f"{r['newest']}."),
        ))
    return alerts


def detect_null_rate_jumps(con) -> list[dict]:
    """Per-channel null-rate in key fact columns vs the cross-channel baseline.
    A channel whose null rate is far above the others signals a parse/schema break
    in that source. On clean synthetic data this normally fires nothing."""
    df = con.execute("""
        select channel,
               avg(case when spend_usd is null then 1.0 else 0.0 end)            as null_spend,
               avg(case when platform_conversions is null then 1.0 else 0.0 end) as null_conv
        from main_marts.fct_ad_performance
        group by 1
    """).df()
    if df.empty:
        return []
    baseline_spend = df["null_spend"].median()
    baseline_conv = df["null_conv"].median()
    alerts = []
    for _, r in df.iterrows():
        for metric, val, base in [("null_spend_rate", r["null_spend"], baseline_spend),
                                  ("null_conv_rate", r["null_conv"], baseline_conv)]:
            if val - base >= NULL_RATE_JUMP:
                alerts.append(dict(
                    alert_type="null_rate_jump",
                    severity="warning",
                    channel=r["channel"],
                    activity_date=None,
                    metric=metric,
                    observed_value=round(float(val), 4),
                    expected_value=round(float(base), 4),
                    deviation=round(float(val - base), 4),
                    description=(f"{r['channel']} {metric} is {val:.0%}, "
                                 f"{(val - base):.0%} above baseline — possible "
                                 f"upstream schema/parse change."),
                ))
    return alerts


def run() -> pd.DataFrame:
    con = duckdb.connect(str(DUCKDB_PATH))
    try:
        alerts: list[dict] = []
        alerts += detect_spend_anomalies(con)
        alerts += detect_cac_anomalies(con)
        alerts += detect_freshness(con)
        alerts += detect_null_rate_jumps(con)

        detected_at = datetime.utcnow().isoformat(timespec="seconds")
        for i, a in enumerate(alerts, start=1):
            a["alert_id"] = i
            a["detected_at"] = detected_at

        df = pd.DataFrame(alerts, columns=ALERT_COLUMNS)

        con.execute("CREATE SCHEMA IF NOT EXISTS main_monitoring")
        con.execute("DROP TABLE IF EXISTS main_monitoring.alerts")
        # register the dataframe and persist it as a real table
        con.register("alerts_df", df)
        con.execute("CREATE TABLE main_monitoring.alerts AS SELECT * FROM alerts_df")
        con.unregister("alerts_df")
        return df
    finally:
        con.close()


def main() -> None:
    df = run()
    print("Anomaly & latency monitor — wrote main_monitoring.alerts "
          "(SYNTHETIC data).")
    print(f"  alerts written : {len(df)}")
    if df.empty:
        print("  (no anomalies detected)")
        return
    by_type = df.groupby(["alert_type", "severity"]).size().reset_index(name="n")
    print("  by type        :")
    for _, r in by_type.iterrows():
        print(f"    - {r['alert_type']:18s} [{r['severity']:8s}] x{r['n']}")
    print("\n  detail:")
    show = df[["alert_type", "severity", "channel", "activity_date",
               "metric", "observed_value", "expected_value", "deviation"]]
    print(show.to_string(index=False))


if __name__ == "__main__":
    main()
