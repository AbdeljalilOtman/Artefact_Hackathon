-- Each station of the newest station_information file: a station removed from the feed leaves the board
-- instead of staying "verify data" forever and pulling DQ-01 and DQ-02 down.
select station_id, short_name, trim(name) as name, lat, lon, capacity, region_id,
       to_timestamp(last_updated)::timestamptz at time zone 'UTC' as info_updated_at_utc
from {{ ref('gbfs_station_information') }}
where last_updated = (select max(last_updated) from {{ ref('gbfs_station_information') }})
qualify row_number() over (partition by station_id order by last_updated desc) = 1
