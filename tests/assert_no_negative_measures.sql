-- Data-quality singular test: no negative spend, impressions, clicks, conversions,
-- or subscriptions anywhere in the conformed facts. A negative measure is always a
-- bug (bad parse, sign flip, currency conversion error). Empty result = pass.

with ad as (
    select 'fct_ad_performance' as model, channel, ad_date as activity_date,
           spend_usd, impressions, clicks, platform_conversions, 0 as new_paid_subscriptions
    from {{ ref('fct_ad_performance') }}
),

subs as (
    select 'fct_subscription_attribution' as model, channel, subscription_date as activity_date,
           0 as spend_usd, 0 as impressions, 0 as clicks, 0 as platform_conversions,
           new_paid_subscriptions
    from {{ ref('fct_subscription_attribution') }}
),

unioned as (
    select * from ad
    union all
    select * from subs
)

select *
from unioned
where spend_usd < 0
   or impressions < 0
   or clicks < 0
   or platform_conversions < 0
   or new_paid_subscriptions < 0
