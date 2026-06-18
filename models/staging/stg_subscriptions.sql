-- Staging: internal "subscriptions" source of truth -> one row per (channel, day).
-- This is the deduped billing system's count of ACTUAL new paid subscriptions, by
-- acquisition channel. It is the denominator for blended CAC and the truth that
-- platform-reported conversions are reconciled against.

with source as (

    select *
    from read_csv_auto(
        '{{ var("landing_root", "data/landing") }}/subscriptions/load_date=*/subscriptions.csv',
        hive_partitioning = true,
        union_by_name = true
    )

),

renamed as (

    select
        cast(subscription_date as date)             as subscription_date,
        cast(load_date as date)                     as load_date,
        cast(acquisition_channel as varchar)        as channel,
        cast(new_paid_subscriptions as bigint)      as new_paid_subscriptions,
        cast(product as varchar)                    as product,
        cast(source_system as varchar)              as source_system
    from source

)

select * from renamed
