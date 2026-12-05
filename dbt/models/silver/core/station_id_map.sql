-- One station ID seen in the trip files, mapped to one live station (D2): short_name first, then the exact
-- name (only when one live station has it), then the nearest live station within link_max_distance_m.
-- History model: rebuilt only after a trip load (D24).
{{ config(enabled=var('has_trips', false), tags=['history']) }}
with ids as (
    select start_trip_station_id as trip_station_id, start_station_name as station_name,
           start_lat as lat, start_lon as lon, started_at_ny as at_ny
    from {{ ref('stg_trips') }}
    where reject_reason is null and start_trip_station_id is not null
    union all
    select end_trip_station_id, end_station_name, end_lat, end_lon, started_at_ny
    from {{ ref('stg_trips') }}
    where reject_reason is null and end_trip_station_id is not null
),
trip_stations as (
    select
        trip_station_id,
        mode(station_name)  as trip_station_name,
        median(lat)         as trip_lat,
        median(lon)         as trip_lon,
        count(*)            as n_trips,
        min(at_ny)          as first_trip_ny,
        max(at_ny)          as last_trip_ny
    from ids
    group by trip_station_id
),
live as (
    select station_id, short_name, name, lat, lon from {{ ref('dim_station') }}
),
by_short_name as (
    select t.trip_station_id, l.station_id, 'short_name' as match_method
    from trip_stations t join live l on l.short_name = t.trip_station_id
),
unique_names as (
    select name, any_value(station_id) as station_id from live group by name having count(*) = 1
),
by_name as (
    select t.trip_station_id, n.station_id, 'name' as match_method
    from trip_stations t join unique_names n on n.name = t.trip_station_name
    where t.trip_station_id not in (select trip_station_id from by_short_name)
),
left_over as (
    select * from trip_stations
    where trip_station_id not in (select trip_station_id from by_short_name)
      and trip_station_id not in (select trip_station_id from by_name)
      and trip_lat is not null
),
by_nearest as (
    select trip_station_id, station_id, 'nearest' as match_method
    from (
        select t.trip_station_id, l.station_id,
               {{ distance_m('t.trip_lat', 't.trip_lon', 'l.lat', 'l.lon') }} as d
        from left_over t cross join live l
        qualify row_number() over (partition by t.trip_station_id order by d) = 1
    )
    where d <= {{ var('link_max_distance_m') }}
),
matched as (
    select * from by_short_name union all select * from by_name union all select * from by_nearest
)
select
    t.trip_station_id,
    t.trip_station_name,
    t.trip_lat,
    t.trip_lon,
    m.station_id,
    coalesce(m.match_method, 'unmatched') as match_method,
    round({{ distance_m('t.trip_lat', 't.trip_lon', 'l.lat', 'l.lon') }}, 1) as match_distance_m,
    t.n_trips,
    t.first_trip_ny,
    t.last_trip_ny
from trip_stations t
left join matched m using (trip_station_id)
left join live l on l.station_id = m.station_id
