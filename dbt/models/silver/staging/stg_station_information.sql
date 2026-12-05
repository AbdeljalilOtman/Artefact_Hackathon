-- The latest version of each station (from the most recent station_information file that lists it).
select station_id, short_name, trim(name) as name, lat, lon, capacity, region_id,
       to_timestamp(last_updated)::timestamptz at time zone 'UTC' as info_updated_at_utc
from {{ ref('gbfs_station_information') }}
qualify row_number() over (partition by station_id order by last_updated desc) = 1
