-- One live station, with its region and the NYC scope rule (D1, D6, D15).
with regions as (
    select region_id, name as region_name
    from {{ ref('gbfs_system_regions') }}
    qualify row_number() over (partition by region_id order by last_updated desc) = 1
),
seen as (
    select station_id, min(snapshot_at_utc) as first_seen_utc, max(snapshot_at_utc) as last_seen_utc
    from {{ ref('stg_station_status') }}
    group by all
)
select
    i.station_id,
    i.short_name,
    i.name,
    i.lat,
    i.lon,
    i.capacity,
    i.region_id,
    r.region_name,
    case
        when r.region_name in ('JC District', 'Hoboken District', 'testzone', 'IC HQ') then false
        when r.region_name is null and (i.short_name like 'HB%' or i.short_name like 'JC%') then false
        else true
    end as is_nyc,
    s.first_seen_utc,
    s.last_seen_utc
from {{ ref('stg_station_information') }} i
left join regions r using (region_id)
left join seen s using (station_id)
