"""Synthetic multi-platform marketing-data generator.

============================================================================
  ALL DATA PRODUCED BY THIS SCRIPT IS SYNTHETIC / ILLUSTRATIVE.
  It is generated from random seeds and hand-tuned business assumptions.
  It is NOT real ad-account data from Meta, Google, TikTok, or any company,
  and must never be presented as such.
============================================================================

Why this exists
---------------
A "Marketing Data Operations" pipeline ingests paid-media spend from several ad
platforms, each of which exports its OWN schema, date field, currency, and
attribution window. The hard part of the job is *conforming* those sources and
*reconciling* them against an internal source of truth — and finding the
discrepancies that inevitably appear.

So this generator deliberately makes the three platforms look DIFFERENT, and
injects one documented discrepancy for the reconciliation tests + anomaly
monitor + Claude assistant to catch.

What it writes (into ./data/landing/, partitioned by load_date)
----------------------------------------------------------------
  meta_ads/load_date=YYYY-MM-DD/meta_insights.csv      Meta Ads "Insights" export shape
  google_ads/load_date=YYYY-MM-DD/google_ads.csv       Google Ads API report shape
  tiktok_ads/load_date=YYYY-MM-DD/tiktok_reporting.csv TikTok Marketing API report shape
  subscriptions/load_date=YYYY-MM-DD/subscriptions.csv internal billing: actual paid subs

It also writes one committed dbt seed (the finance anchor):
  ../seeds/finance_billing.csv     what finance was actually billed per platform/day

Run (from the project root, VS Code integrated terminal):
    .venv/bin/python ingestion/generate_synthetic_ads.py

Deterministic: a fixed RNG seed means every run reproduces the same numbers
(and the same injected discrepancy), so dbt tests are stable.

The injected discrepancy (documented on purpose)
-------------------------------------------------
TikTok DOUBLE-COUNTS the campaign 'tt_summer_pluto' for 3 days (2026-06-13..15):
its reported spend and conversions for that campaign are 2x the true value on
those days. This mimics a real, common failure: a platform-side reporting bug or
a double-fired pixel. Finance billing (the seed) records the TRUE spend, so the
spend-reconciliation test detects the gap, the monitor flags a spend/CAC spike,
and the Claude assistant can explain it.
"""
from __future__ import annotations

import csv
import shutil
from datetime import date, timedelta
from pathlib import Path

import numpy as np

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
PROJECT_ROOT = Path(__file__).resolve().parents[1]
LANDING_DIR = PROJECT_ROOT / "data" / "landing"
SEEDS_DIR = PROJECT_ROOT / "seeds"

START_DATE = date(2026, 5, 1)
END_DATE = date(2026, 6, 16)          # ~6.5 weeks of daily data
RNG = np.random.default_rng(20260617)  # deterministic

# EUR -> USD rate used to convert TikTok's local-currency spend.
TIKTOK_FX_EUR_USD = 1.08

# The documented injected discrepancy.
DOUBLE_COUNT_CAMPAIGN = "tt_summer_pluto"
DOUBLE_COUNT_DATES = {date(2026, 6, 13), date(2026, 6, 14), date(2026, 6, 15)}
DOUBLE_COUNT_FACTOR = 2.0

# Campaigns live across platforms. Each platform names campaigns its own way, but
# they map to a shared, conformed campaign via (channel, platform_campaign_id).
# (channel, platform_campaign_id, conformed_campaign_name, product)
CAMPAIGNS = [
    # Meta
    ("meta",   "23851234001", "Pluto TV — Summer Free Movies",      "pluto_tv"),
    ("meta",   "23851234002", "Paramount+ — Originals Push",         "paramount_plus"),
    ("meta",   "23851234003", "Paramount+ — Sports Bundle",          "paramount_plus"),
    # Google
    ("google", "g-1002339", "Pluto TV — Brand Search",               "pluto_tv"),
    ("google", "g-1002340", "Paramount+ — Competitor Conquesting",   "paramount_plus"),
    ("google", "g-1002341", "Paramount+ — YouTube Trueview",         "paramount_plus"),
    # TikTok  (note: tt_summer_pluto is the one that double-counts)
    ("tiktok", "tt_summer_pluto",  "Pluto TV — Summer Creators",     "pluto_tv"),
    ("tiktok", "tt_pplus_genz",    "Paramount+ — Gen-Z Spark Ads",   "paramount_plus"),
]

# Per-campaign daily "true" economics (mean spend, CTR, CVR, base CPC) used to
# simulate the underlying reality that finance is billed for.
# Tuned so blended CAC lands in a believable streaming range (~$15-$120).
CAMPAIGN_ECON = {
    "23851234001": dict(spend=1400, ctr=0.018, cvr=0.011, cpc=0.85),
    "23851234002": dict(spend=2100, ctr=0.012, cvr=0.020, cpc=1.40),
    "23851234003": dict(spend=1700, ctr=0.010, cvr=0.016, cpc=1.55),
    "g-1002339":   dict(spend=900,  ctr=0.060, cvr=0.030, cpc=0.55),
    "g-1002340":   dict(spend=1600, ctr=0.035, cvr=0.024, cpc=1.10),
    "g-1002341":   dict(spend=1300, ctr=0.022, cvr=0.014, cpc=0.95),
    "tt_summer_pluto": dict(spend=1100, ctr=0.014, cvr=0.009, cpc=0.40),
    "tt_pplus_genz":   dict(spend=1500, ctr=0.016, cvr=0.012, cpc=0.45),
}


def daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def _noisy(mean: float, rel_sd: float = 0.18) -> float:
    """A positive draw around `mean` with relative noise + mild weekly seasonality."""
    return max(0.0, float(RNG.normal(mean, mean * rel_sd)))


def _seasonal(d: date) -> float:
    """Weekend lift for streaming (more eyeballs Fri-Sun)."""
    return 1.18 if d.weekday() >= 4 else 1.0


def _true_day(campaign_id: str, d: date) -> dict:
    """The underlying TRUE daily economics for one campaign (pre-platform-quirks)."""
    econ = CAMPAIGN_ECON[campaign_id]
    spend = _noisy(econ["spend"]) * _seasonal(d)
    cpc = _noisy(econ["cpc"], 0.10)
    clicks = spend / max(cpc, 0.05)
    impressions = clicks / max(econ["ctr"], 0.001)
    conversions = clicks * econ["cvr"] * _noisy(1.0, 0.15)
    return dict(
        spend=round(spend, 2),
        impressions=int(impressions),
        clicks=int(clicks),
        conversions=conversions,  # keep float; platforms round differently
        cpc=cpc,
    )


# --------------------------------------------------------------------------- #
# Per-platform writers — each emits ITS OWN schema (column names, casing,
# units, date field, attribution window).
# --------------------------------------------------------------------------- #
def write_meta(rows_by_day: dict[date, list[dict]]) -> None:
    """Meta Ads 'Insights' export: spend in USD, 7-day-click attribution.
    Columns mimic the Marketing API: date_start, campaign_id, campaign_name,
    spend, impressions, inline_link_clicks, actions (we flatten to conversions)."""
    for d, rows in rows_by_day.items():
        out = _landing_path("meta_ads", d, "meta_insights.csv")
        with out.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow([
                "date_start", "date_stop", "account_currency", "campaign_id",
                "campaign_name", "spend", "impressions", "inline_link_clicks",
                "conversions", "attribution_setting",
            ])
            for r in rows:
                w.writerow([
                    d.isoformat(), d.isoformat(), "USD", r["platform_campaign_id"],
                    r["conformed_campaign_name"], f'{r["spend"]:.2f}',
                    r["impressions"], r["clicks"],
                    int(round(r["conversions"])), "7d_click",
                ])


def write_google(rows_by_day: dict[date, list[dict]]) -> None:
    """Google Ads API report: cost in micros (USD*1e6), last-click attribution,
    conversions as a FRACTIONAL double. Columns mimic GAQL field names."""
    for d, rows in rows_by_day.items():
        out = _landing_path("google_ads", d, "google_ads.csv")
        with out.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow([
                "segments_date", "customer_currency_code", "campaign_id",
                "campaign_name", "metrics_cost_micros", "metrics_impressions",
                "metrics_clicks", "metrics_conversions", "attribution_model",
            ])
            for r in rows:
                w.writerow([
                    d.isoformat(), "USD", r["platform_campaign_id"],
                    r["conformed_campaign_name"],
                    int(round(r["spend"] * 1_000_000)),  # micros
                    r["impressions"], r["clicks"],
                    f'{r["conversions"]:.4f}',            # fractional conversions
                    "LAST_CLICK",
                ])


def write_tiktok(rows_by_day: dict[date, list[dict]]) -> None:
    """TikTok Marketing API report: spend in LOCAL currency (EUR here) with an
    fx_rate column, 28-day-click attribution, conversions as integer 'conversion'.
    This is the platform that double-counts tt_summer_pluto for 3 days."""
    for d, rows in rows_by_day.items():
        out = _landing_path("tiktok_ads", d, "tiktok_reporting.csv")
        with out.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow([
                "stat_time_day", "currency", "fx_rate_to_usd", "campaign_id",
                "campaign_name", "spend_local", "impressions", "clicks",
                "conversion", "attribution_window",
            ])
            for r in rows:
                spend_local = r["spend"] / TIKTOK_FX_EUR_USD  # USD -> EUR
                conv = int(round(r["conversions"]))
                # --- INJECTED DISCREPANCY: double-count one campaign for 3 days ---
                if (r["platform_campaign_id"] == DOUBLE_COUNT_CAMPAIGN
                        and d in DOUBLE_COUNT_DATES):
                    spend_local *= DOUBLE_COUNT_FACTOR
                    conv = int(round(conv * DOUBLE_COUNT_FACTOR))
                w.writerow([
                    d.isoformat(), "EUR", f"{TIKTOK_FX_EUR_USD:.4f}",
                    r["platform_campaign_id"], r["conformed_campaign_name"],
                    f"{spend_local:.2f}", r["impressions"], r["clicks"],
                    conv, "28d_click",
                ])


def write_subscriptions(rows_by_day: dict[date, list[dict]]) -> None:
    """Internal 'subscriptions' source of truth: ACTUAL new paid subscriptions per
    channel/day (deduped billing system). This is the denominator for blended CAC
    and the truth platforms are reconciled against. Platforms over-claim
    conversions vs this (view-through, fraud, attribution overlap), so we scale
    real subs to ~62% of summed platform conversions, with noise."""
    for d, rows in rows_by_day.items():
        by_channel: dict[str, float] = {}
        for r in rows:
            by_channel.setdefault(r["channel"], 0.0)
            # use the TRUE conversions (not the double-counted TikTok values)
            by_channel[r["channel"]] += r["true_conversions"]
        out = _landing_path("subscriptions", d, "subscriptions.csv")
        with out.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow([
                "subscription_date", "acquisition_channel", "new_paid_subscriptions",
                "product", "source_system",
            ])
            for channel, conv in by_channel.items():
                real = max(0, int(round(conv * 0.62 * float(RNG.normal(1.0, 0.08)))))
                # product split is illustrative; one row per channel is enough here
                w.writerow([
                    d.isoformat(), channel, real, "mixed", "internal_billing",
                ])


def write_finance_billing_seed(rows_by_day: dict[date, list[dict]]) -> None:
    """Committed dbt seed: the TRUE spend per platform/day that finance was billed.
    Because it records truth, it disagrees with TikTok's double-counted report on
    the injected days — which is exactly what the spend-reconciliation test catches.
    Written as USD."""
    SEEDS_DIR.mkdir(parents=True, exist_ok=True)
    out = SEEDS_DIR / "finance_billing.csv"
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["billing_date", "platform", "billed_spend_usd", "invoice_currency"])
        for d, rows in rows_by_day.items():
            by_platform: dict[str, float] = {}
            for r in rows:
                by_platform.setdefault(r["channel"], 0.0)
                by_platform[r["channel"]] += r["spend"]  # TRUE spend in USD
            for platform, spend in sorted(by_platform.items()):
                w.writerow([d.isoformat(), platform, f"{spend:.2f}", "USD"])


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _landing_path(source: str, d: date, filename: str) -> Path:
    p = LANDING_DIR / source / f"load_date={d.isoformat()}"
    p.mkdir(parents=True, exist_ok=True)
    return p / filename


def build() -> None:
    if LANDING_DIR.exists():
        shutil.rmtree(LANDING_DIR)
    LANDING_DIR.mkdir(parents=True, exist_ok=True)

    rows_by_day: dict[date, list[dict]] = {}
    for d in daterange(START_DATE, END_DATE):
        day_rows: list[dict] = []
        for (channel, pcid, cname, product) in CAMPAIGNS:
            t = _true_day(pcid, d)
            day_rows.append({
                "channel": channel,
                "platform_campaign_id": pcid,
                "conformed_campaign_name": cname,
                "product": product,
                "spend": t["spend"],                 # TRUE USD spend
                "impressions": t["impressions"],
                "clicks": t["clicks"],
                "conversions": t["conversions"],     # platform-reported basis
                "true_conversions": t["conversions"],  # truth for subs/seed
            })
        rows_by_day[d] = day_rows

    # split rows by platform for the per-platform writers
    meta = {d: [r for r in rs if r["channel"] == "meta"] for d, rs in rows_by_day.items()}
    google = {d: [r for r in rs if r["channel"] == "google"] for d, rs in rows_by_day.items()}
    tiktok = {d: [r for r in rs if r["channel"] == "tiktok"] for d, rs in rows_by_day.items()}

    write_meta(meta)
    write_google(google)
    write_tiktok(tiktok)
    write_subscriptions(rows_by_day)
    write_finance_billing_seed(rows_by_day)

    n_days = (END_DATE - START_DATE).days + 1
    print("Synthetic marketing data generated (SYNTHETIC / ILLUSTRATIVE).")
    print(f"  date range      : {START_DATE} .. {END_DATE}  ({n_days} days)")
    print(f"  platforms       : meta, google, tiktok  (+ internal subscriptions)")
    print(f"  landing files   : {LANDING_DIR.relative_to(PROJECT_ROOT)}/<source>/load_date=.../")
    print(f"  finance seed    : seeds/finance_billing.csv")
    print(f"  INJECTED ISSUE  : TikTok double-counts '{DOUBLE_COUNT_CAMPAIGN}' "
          f"(x{DOUBLE_COUNT_FACTOR}) on "
          f"{', '.join(sorted(dd.isoformat() for dd in DOUBLE_COUNT_DATES))}")


if __name__ == "__main__":
    build()
