-- Report: blended Customer Acquisition Cost (CAC) per channel/day.
--   blended CAC = total ad spend (USD) / actual new paid subscriptions
-- Spend comes from the conformed ad-performance fact; subscriptions from the
-- internal source-of-truth fact. We also compute a 7-day rolling CAC to smooth
-- daily noise (the view most marketing leads actually watch).
--
-- This is the table the Streamlit/Tableau dashboards and the Claude triage
-- assistant read first. The injected TikTok discrepancy shows up here as a CAC
-- spike on the TikTok channel for 2026-06-13..15 (inflated spend, same subs).

with spend_by_day as (
    select
        channel,
        ad_date as activity_date,
        sum(spend_usd)            as spend_usd,
        sum(impressions)          as impressions,
        sum(clicks)               as clicks,
        sum(platform_conversions) as platform_conversions
    from {{ ref('fct_ad_performance') }}
    group by 1, 2
),

subs_by_day as (
    select
        channel,
        subscription_date as activity_date,
        new_paid_subscriptions
    from {{ ref('fct_subscription_attribution') }}
),

joined as (
    select
        coalesce(s.channel, b.channel)             as channel,
        coalesce(s.activity_date, b.activity_date) as activity_date,
        coalesce(s.spend_usd, 0)                   as spend_usd,
        coalesce(s.impressions, 0)                 as impressions,
        coalesce(s.clicks, 0)                      as clicks,
        coalesce(s.platform_conversions, 0)        as platform_conversions,
        coalesce(b.new_paid_subscriptions, 0)      as new_paid_subscriptions
    from spend_by_day s
    full outer join subs_by_day b
        on s.channel = b.channel and s.activity_date = b.activity_date
)

select
    {{ dbt_utils.generate_surrogate_key(['channel', 'activity_date']) }} as blended_cac_key,
    {{ dbt_utils.generate_surrogate_key(['channel']) }}                   as channel_key,
    channel,
    activity_date,
    round(spend_usd, 2)                                          as spend_usd,
    impressions,
    clicks,
    platform_conversions,
    new_paid_subscriptions,
    -- blended CAC (null when there were zero real subs that day)
    case when new_paid_subscriptions > 0
         then round(spend_usd / new_paid_subscriptions, 2) end   as blended_cac_usd,
    -- 7-day rolling CAC = rolling spend / rolling subs (smooths daily noise)
    round(
        sum(spend_usd) over w
        / nullif(sum(new_paid_subscriptions) over w, 0)
    , 2)                                                         as rolling_7d_cac_usd
from joined
window w as (
    partition by channel order by activity_date
    rows between 6 preceding and current row
)
