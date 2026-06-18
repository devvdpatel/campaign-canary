-- Dimension: one row per acquisition channel (ad platform) with display metadata
-- and the attribution window that platform reports on. Small, static-ish lookup.

with channels as (
    select distinct channel from {{ ref('stg_meta') }}
    union
    select distinct channel from {{ ref('stg_google') }}
    union
    select distinct channel from {{ ref('stg_tiktok') }}
)

select
    channel                                         as channel,
    {{ dbt_utils.generate_surrogate_key(['channel']) }} as channel_key,
    case channel
        when 'meta'   then 'Meta (Facebook / Instagram)'
        when 'google' then 'Google Ads (Search / YouTube)'
        when 'tiktok' then 'TikTok Ads'
        -- fallback for any future channel: capitalize the first letter
        else upper(substr(channel, 1, 1)) || substr(channel, 2)
    end                                             as channel_display_name,
    case channel
        when 'meta'   then '7d_click'
        when 'google' then 'LAST_CLICK'
        when 'tiktok' then '28d_click'
    end                                             as native_attribution_window,
    case channel
        when 'meta'   then 'USD'
        when 'google' then 'USD'
        when 'tiktok' then 'EUR'
    end                                             as native_report_currency
from channels
