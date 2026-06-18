# 🐤 CampaignCanary

**A production-shaped Marketing Data Operations pipeline** — ingests multi-platform paid-media performance data (Meta / Google / TikTok), conforms it with **dbt**, and **catches spend/conversion discrepancies and anomalies before they reach reporting**. Themed around streaming subscriber-acquisition marketing (Pluto TV / Paramount+).

> ⚠️ **All ad data in this repo is SYNTHETIC / illustrative**, produced by a documented generator (`ingestion/generate_synthetic_ads.py`) — it is **not** a real ad account. This is a portfolio project that demonstrates the data-operations workflow without privileged platform access.

The name says the thesis: like a canary in a coal mine, the pipeline's job is to **detect bad campaign data early** — a spend feed that disagrees with finance billing, a CAC that spikes overnight, a source that goes stale.

---

## What this demonstrates → the role it maps to

This was built to mirror a **Marketing Data Operations Analyst** brief (monitor/maintain/troubleshoot marketing data pipelines).

| Capability shown here | Where | Maps to |
|---|---|---|
| Multi-source paid-media ingestion (Meta/Google/TikTok, divergent schemas & attribution windows) | `ingestion/` | *"ingest…performance data from paid media platforms such as Meta, Google, and TikTok"* |
| SQL transformation logic across reporting layers (dbt staging → marts star schema) | `models/` | *"write and maintain SQL-based queries and transformation logic…across reporting layers"* |
| **Cross-source reconciliation** — platform spend vs. finance billing, conversions vs. internal subs | `tests/` | *"identification, investigation, and resolution of data discrepancies across marketing platform data sources"* |
| **Anomaly & latency monitor** — rolling z-score spikes/drops, freshness, null-rate jumps → `alerts` | `monitoring/` | *"monitor pipelines for anomalies, failures, and latency"* |
| Python data-quality checks & automation | `monitoring/`, `ingestion/` | *"develop…Python scripts to support data quality checks…and operational automation"* |
| GitHub + CI (build + all tests on every push) | `.github/workflows/` | *"GitHub for version control…CI/CD; automated testing"* |
| **AI-assisted triage** — a Claude assistant that explains anomalies in plain English | `assistant/` | *"AI-assisted workflows leveraging tools like Claude…accelerating data investigations"* |
| Documentation — design doc, auto-published dbt docs, runbook | `DESIGN.md`, dbt docs | *"maintain clear documentation of pipelines, data definitions, and troubleshooting"* |
| **(Roadmap)** BigQuery warehouse · Apache Airflow orchestration · Tableau dashboard | see *Roadmap* | GCP/BigQuery · Airflow · Tableau (all named in the brief) |

📐 Full design rationale, architecture, and phased build plan: **[`DESIGN.md`](DESIGN.md)**.

---

## Architecture

```
  INGEST (Python, synthetic)        each platform reports its OWN schema/attribution/currency
  Meta · Google · TikTok  +  internal "subscriptions" source of truth   -> data/landing/<src>/load_date=*/
        v
  dbt STAGING (views)  ->  dbt MARTS (tables, DuckDB)
     stg_meta/google/tiktok/subscriptions  ->  dim_channel, dim_campaign,
                                               fct_ad_performance, fct_subscription_attribution,
                                               rpt_blended_cac
        |-- DATA-QUALITY TESTS (dbt generic + dbt_expectations)
        +-- CROSS-SOURCE RECONCILIATION (singular tests: spend vs billing, conversions vs subs, CAC bounds)
        v
  ANOMALY & LATENCY MONITOR (Python)   ->  main_monitoring.alerts
        v
  REPORTING (Streamlit)   +   CLAUDE TRIAGE ASSISTANT  ("why did TikTok CAC spike on Jun 13?")
```

## Repo structure

```
ingestion/    synthetic Meta/Google/TikTok + subscriptions generator
models/       dbt staging (views) + marts (star schema, tables)
seeds/        finance_billing.csv — the billing "source of truth" for reconciliation
tests/        singular reconciliation & data-quality tests (the signature pieces)
monitoring/   anomaly_monitor.py — writes main_monitoring.alerts
assistant/    Claude read-only triage assistant (anthropic tool-use loop)
reporting/    streamlit_app.py — CAC / spend-vs-subs / data-quality scorecard
DESIGN.md     thesis, architecture, phased build plan
```

## Quickstart (VS Code integrated terminal, from the project root)

```bash
# 1) main environment (dbt + generator + monitor + assistant)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2) generate the synthetic landing data (deterministic)
.venv/bin/python ingestion/generate_synthetic_ads.py

# 3) build + test the warehouse (DuckDB)
export DBT_PROFILES_DIR=.
.venv/bin/dbt deps
.venv/bin/dbt build            # 10 models, ~86 tests; reconciliation tests WARN on the injected discrepancy

# 4) run the anomaly/latency monitor
.venv/bin/python monitoring/anomaly_monitor.py

# 5) (optional) Claude triage assistant — needs an API key
cp .env.example .env           # paste your ANTHROPIC_API_KEY
.venv/bin/python -m assistant.cli

# 6) dashboard — SEPARATE venv (Streamlit/dbt have conflicting protobuf pins)
python3 -m venv .venv-streamlit
.venv-streamlit/bin/pip install -r reporting/requirements-streamlit.txt
.venv-streamlit/bin/streamlit run reporting/streamlit_app.py
```

## The built-in discrepancy (the demo)

The generator injects one documented data-quality fault: **TikTok double-counts the campaign `tt_summer_pluto` for 2026-06-13…15**. Watch it flow through the system:
- the **reconciliation test** (`assert_platform_spend_reconciles_to_billing`) flags TikTok's reported spend diverging from finance billing (WARN by default; set `--vars 'strict_reconciliation: true'` to make it *block the merge*);
- the **monitor** raises a TikTok spend spike + CAC spike on 2026-06-13;
- the **Claude assistant** can be asked *"why did TikTok CAC spike on June 13?"* and walks the reported-vs-billed spend to localize the root cause.

## Roadmap (continuation)

- **BigQuery** warehouse target (dbt profile is pre-stubbed in `profiles.yml`) + Google's public GA4 sample as a real anchor.
- **Apache Airflow** DAG orchestrating ingest → load → `dbt build` → monitor → refresh, with intentional failure modes to practice diagnosing DAG failures.
- **Tableau Public** dashboard (the Streamlit view is the local interim).

---
*Synthetic data only. Built with dbt, DuckDB, Python, and the Anthropic Claude API.*
