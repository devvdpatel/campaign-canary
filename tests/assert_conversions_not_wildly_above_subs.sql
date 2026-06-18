-- CROSS-SOURCE RECONCILIATION (signature test #2):
--   "Are platform-claimed conversions plausibly close to ACTUAL paid subs?"
--
-- Every ad platform over-reports conversions versus the internal billing system
-- (view-through credit, cross-platform double-attribution, fraud). Some gap is
-- normal and expected. This test flags only EGREGIOUS over-claiming: a
-- (channel, day) where the platform's claimed conversions exceed actual new paid
-- subscriptions by more than `conversion_inflation_multiple` (default 5x). That
-- signals a reporting bug or pixel issue rather than ordinary attribution drift.
--
-- The injected TikTok double-count inflates claimed conversions on the affected
-- days, pushing TikTok over the multiple and surfacing the discrepancy.
--
-- WARN by default; `strict_reconciliation: true` makes it ERROR. Empty = pass.

{{ config(severity = ("error" if var("strict_reconciliation", false) else "warn")) }}

with claimed as (
    select
        channel,
        ad_date as activity_date,
        sum(platform_conversions) as claimed_conversions
    from {{ ref('fct_ad_performance') }}
    group by 1, 2
),

actual as (
    select
        channel,
        subscription_date as activity_date,
        new_paid_subscriptions as actual_subs
    from {{ ref('fct_subscription_attribution') }}
)

select
    c.channel,
    c.activity_date,
    c.claimed_conversions,
    a.actual_subs,
    round(c.claimed_conversions / nullif(a.actual_subs, 0), 2) as inflation_ratio
from claimed c
join actual a
    on c.channel = a.channel and c.activity_date = a.activity_date
-- only flag when actual subs are non-trivial (avoid divide-by-tiny noise)
where a.actual_subs >= 5
  and c.claimed_conversions > a.actual_subs * {{ var('conversion_inflation_multiple', 5.0) }}
order by inflation_ratio desc
