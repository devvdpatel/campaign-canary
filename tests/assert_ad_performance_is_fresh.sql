-- Data-quality / latency singular test: the conformed ad-performance fact must be
-- "fresh" — its most recent ad_date should be within `freshness_max_lag_days` of
-- the newest date present in any source. Catches a platform feed that silently
-- stopped landing (a latency / pipeline-stall failure mode the JD calls out).
--
-- Note: this is a *relative* freshness check (newest source date vs each channel's
-- newest date), so it works on the static synthetic dataset without depending on
-- today's wall-clock. Empty result = pass.

{% set max_lag = var('freshness_max_lag_days', 2) %}

with per_channel as (
    select channel, max(ad_date) as last_ad_date
    from {{ ref('fct_ad_performance') }}
    group by 1
),

overall as (
    select max(ad_date) as newest_source_date
    from {{ ref('fct_ad_performance') }}
)

select
    p.channel,
    p.last_ad_date,
    o.newest_source_date,
    date_diff('day', p.last_ad_date, o.newest_source_date) as lag_days
from per_channel p
cross join overall o
where date_diff('day', p.last_ad_date, o.newest_source_date) > {{ max_lag }}
