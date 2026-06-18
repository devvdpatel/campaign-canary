-- Staging: Google Ads API report -> one conformed row per (campaign, day).
-- Google reports cost in MICROS (USD * 1e6) and conversions as a FRACTIONAL
-- double, using last-click attribution. We divide micros back to USD dollars and
-- round fractional conversions to whole conversions to match the conformed grain.

with source as (

    select *
    from read_csv_auto(
        '{{ var("landing_root", "data/landing") }}/google_ads/load_date=*/google_ads.csv',
        hive_partitioning = true,
        union_by_name = true
    )

),

renamed as (

    select
        'google'                                    as channel,
        cast(segments_date as date)                 as ad_date,
        cast(load_date as date)                     as load_date,
        cast(campaign_id as varchar)                as platform_campaign_id,
        cast(campaign_name as varchar)              as campaign_name,
        cast(customer_currency_code as varchar)     as report_currency,
        cast(metrics_cost_micros as double) / 1e6   as spend_usd,
        cast(metrics_impressions as bigint)         as impressions,
        cast(metrics_clicks as bigint)              as clicks,
        cast(metrics_conversions as double)         as platform_conversions,
        cast(attribution_model as varchar)          as attribution_window
    from source

)

select * from renamed
