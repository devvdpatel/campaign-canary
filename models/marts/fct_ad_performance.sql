-- Fact: conformed daily ad performance across all platforms.
-- Grain: one row per (channel, campaign, ad_date). Spend is normalized to USD in
-- staging; here we union the three platforms into a single fact and attach the
-- campaign + channel surrogate keys. This is the table BI tools and the blended-
-- CAC report build on.

with unioned as (
    select channel, ad_date, platform_campaign_id, spend_usd, impressions, clicks,
           platform_conversions, attribution_window
    from {{ ref('stg_meta') }}
    union all
    select channel, ad_date, platform_campaign_id, spend_usd, impressions, clicks,
           platform_conversions, attribution_window
    from {{ ref('stg_google') }}
    union all
    select channel, ad_date, platform_campaign_id, spend_usd, impressions, clicks,
           platform_conversions, attribution_window
    from {{ ref('stg_tiktok') }}
)

select
    {{ dbt_utils.generate_surrogate_key(['u.channel', 'u.platform_campaign_id', 'u.ad_date']) }} as ad_performance_key,
    {{ dbt_utils.generate_surrogate_key(['u.channel', 'u.platform_campaign_id']) }}               as campaign_key,
    {{ dbt_utils.generate_surrogate_key(['u.channel']) }}                                          as channel_key,
    u.channel,
    u.platform_campaign_id,
    u.ad_date,
    u.attribution_window,
    round(u.spend_usd, 2)               as spend_usd,
    u.impressions,
    u.clicks,
    u.platform_conversions,
    -- convenience efficiency metrics (null-safe)
    case when u.impressions > 0 then round(u.clicks::double / u.impressions, 4) end as ctr,
    case when u.clicks > 0 then round(u.spend_usd / u.clicks, 2) end                as cpc,
    case when u.platform_conversions > 0 then round(u.spend_usd / u.platform_conversions, 2) end as platform_cpa
from unioned u
