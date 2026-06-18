-- CROSS-SOURCE RECONCILIATION (signature test #1):
--   "Does the spend each platform REPORTS match what finance was BILLED?"
--
-- For each (platform, day) we compare the spend the platform self-reports (summed
-- across its campaigns in fct_ad_performance) against the finance_billing seed —
-- the system of record. A mismatch beyond `spend_recon_tolerance` means the
-- platform's numbers and the invoice disagree: exactly the kind of discrepancy a
-- Marketing Data Ops analyst must "identify, investigate, and resolve."
--
-- The injected TikTok double-count (tt_summer_pluto, 2026-06-13..15) makes
-- reported spend ~2x the billed spend on those days, so this test flags them.
--
-- Severity is dynamic: WARN by default (CI stays green, anomaly stays visible to
-- the monitor / assistant / dashboard); set `strict_reconciliation: true` to ERROR
-- and block the merge. Empty result = pass.

{{ config(severity = ("error" if var("strict_reconciliation", false) else "warn")) }}

with reported as (
    select
        channel as platform,
        ad_date as activity_date,
        sum(spend_usd) as reported_spend_usd
    from {{ ref('fct_ad_performance') }}
    group by 1, 2
),

billed as (
    select
        platform,
        cast(billing_date as date) as activity_date,
        sum(billed_spend_usd) as billed_spend_usd
    from {{ ref('finance_billing') }}
    group by 1, 2
),

compared as (
    select
        coalesce(r.platform, b.platform)             as platform,
        coalesce(r.activity_date, b.activity_date)   as activity_date,
        coalesce(r.reported_spend_usd, 0)            as reported_spend_usd,
        coalesce(b.billed_spend_usd, 0)              as billed_spend_usd,
        abs(coalesce(r.reported_spend_usd, 0) - coalesce(b.billed_spend_usd, 0)) as abs_diff_usd,
        abs(coalesce(r.reported_spend_usd, 0) - coalesce(b.billed_spend_usd, 0))
            / nullif(coalesce(b.billed_spend_usd, 0), 0) as pct_diff
    from reported r
    full outer join billed b
        on r.platform = b.platform and r.activity_date = b.activity_date
)

select *
from compared
-- flag a day only when BOTH the relative gap exceeds tolerance AND the absolute
-- gap is material (> $1), so floating-point dust never trips the test
where pct_diff > {{ var('spend_recon_tolerance', 0.01) }}
  and abs_diff_usd > 1.0
order by activity_date, platform
