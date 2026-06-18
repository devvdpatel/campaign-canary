-- Dimension: one row per campaign across all platforms. Each platform names
-- campaigns its own way; we key on (channel, platform_campaign_id) and surface a
-- conformed campaign name + the product it promotes (parsed from the name).

with all_campaigns as (
    select channel, platform_campaign_id, campaign_name from {{ ref('stg_meta') }}
    union
    select channel, platform_campaign_id, campaign_name from {{ ref('stg_google') }}
    union
    select channel, platform_campaign_id, campaign_name from {{ ref('stg_tiktok') }}
),

deduped as (
    -- one row per (channel, campaign); a campaign name is stable across days
    select
        channel,
        platform_campaign_id,
        max(campaign_name) as campaign_name
    from all_campaigns
    group by 1, 2
)

select
    {{ dbt_utils.generate_surrogate_key(['channel', 'platform_campaign_id']) }} as campaign_key,
    {{ dbt_utils.generate_surrogate_key(['channel']) }}                          as channel_key,
    channel,
    platform_campaign_id,
    campaign_name,
    -- derive the promoted product from the conformed campaign name
    case
        when lower(campaign_name) like '%pluto%'      then 'Pluto TV'
        when lower(campaign_name) like '%paramount%'  then 'Paramount+'
        else 'Other'
    end as product
from deduped
