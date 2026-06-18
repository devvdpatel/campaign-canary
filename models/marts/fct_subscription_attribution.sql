-- Fact: actual new paid subscriptions per (channel, day) from the internal source
-- of truth. This is the conversion DENOMINATOR for blended CAC and the figure
-- platform-reported conversions are reconciled against.
-- Grain: one row per (channel, subscription_date).

with subs as (
    select
        channel,
        subscription_date,
        sum(new_paid_subscriptions) as new_paid_subscriptions
    from {{ ref('stg_subscriptions') }}
    group by 1, 2
)

select
    {{ dbt_utils.generate_surrogate_key(['channel', 'subscription_date']) }} as subscription_attribution_key,
    {{ dbt_utils.generate_surrogate_key(['channel']) }}                       as channel_key,
    channel,
    subscription_date,
    new_paid_subscriptions
from subs
