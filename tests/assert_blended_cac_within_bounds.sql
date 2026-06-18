-- CROSS-SOURCE RECONCILIATION (signature test #3):
--   "Is blended CAC inside a sane business range?"
--
-- Blended CAC = spend / actual new paid subs. A figure outside [$1, $500] almost
-- always means a data problem, not real economics: a spend spike (the injected
-- TikTok double-count), a divide-by-near-zero subs day, or a currency/units bug
-- that slipped through staging. This is the executive-facing guardrail.
--
-- WARN by default so the injected spike stays visible on the dashboard and to the
-- Claude assistant; `strict_reconciliation: true` makes it ERROR. Empty = pass.

{{ config(severity = ("error" if var("strict_reconciliation", false) else "warn")) }}

select
    channel,
    activity_date,
    spend_usd,
    new_paid_subscriptions,
    blended_cac_usd
from {{ ref('rpt_blended_cac') }}
-- only evaluate days that actually had subscriptions (CAC is defined there)
where new_paid_subscriptions > 0
  and (
        blended_cac_usd < {{ var('cac_floor_usd', 1.0) }}
        or blended_cac_usd > {{ var('cac_ceiling_usd', 500.0) }}
  )
order by blended_cac_usd desc
