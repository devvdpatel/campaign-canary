-- Staging: Meta Ads "Insights" export -> one conformed row per (campaign, day).
-- Meta reports spend in USD and uses a 7-day-click attribution window.
-- Responsibilities: read the partitioned landing CSVs, rename to snake_case,
-- cast types, tag the channel + attribution window. No business logic here.

with source as (

    select *
    from read_csv_auto(
        '{{ var("landing_root", "data/landing") }}/meta_ads/load_date=*/meta_insights.csv',
        hive_partitioning = true,
        union_by_name = true
    )

),

renamed as (

    select
        'meta'                                  as channel,
        cast(date_start as date)                as ad_date,
        cast(load_date as date)                 as load_date,
        cast(campaign_id as varchar)            as platform_campaign_id,
        cast(campaign_name as varchar)          as campaign_name,
        cast(account_currency as varchar)       as report_currency,
        cast(spend as double)                   as spend_usd,
        cast(impressions as bigint)             as impressions,
        cast(inline_link_clicks as bigint)      as clicks,
        cast(conversions as double)             as platform_conversions,
        cast(attribution_setting as varchar)    as attribution_window
    from source

)

select * from renamed
