-- Staging: TikTok Marketing API report -> one conformed row per (campaign, day).
-- TikTok reports spend in LOCAL currency (EUR here) with an fx_rate_to_usd column,
-- conversions as an integer 'conversion', using a 28-day-click attribution window.
-- We convert local spend to USD via the supplied fx rate.
--
-- NOTE: this is the source that carries the DOCUMENTED injected discrepancy —
-- the campaign 'tt_summer_pluto' is double-counted for 2026-06-13..15. We do NOT
-- "fix" it in staging on purpose: staging should faithfully reflect what the
-- platform reported, and the cross-source reconciliation tests + anomaly monitor
-- are what surface the discrepancy downstream.

with source as (

    select *
    from read_csv_auto(
        '{{ var("landing_root", "data/landing") }}/tiktok_ads/load_date=*/tiktok_reporting.csv',
        hive_partitioning = true,
        union_by_name = true
    )

),

renamed as (

    select
        'tiktok'                                            as channel,
        cast(stat_time_day as date)                         as ad_date,
        cast(load_date as date)                             as load_date,
        cast(campaign_id as varchar)                        as platform_campaign_id,
        cast(campaign_name as varchar)                      as campaign_name,
        cast(currency as varchar)                           as report_currency,
        cast(fx_rate_to_usd as double)                      as fx_rate_to_usd,
        cast(spend_local as double) * cast(fx_rate_to_usd as double) as spend_usd,
        cast(impressions as bigint)                         as impressions,
        cast(clicks as bigint)                              as clicks,
        cast(conversion as double)                          as platform_conversions,
        cast(attribution_window as varchar)                 as attribution_window
    from source

)

select * from renamed
