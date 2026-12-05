-- Typed trips: NY local times parsed and converted to UTC (D3), IDs kept as text, invalid rows flagged.
{{ config(enabled=var('has_trips', false)) }}
with typed as (
    select
        ride_id,
        rideable_type,
        member_casual,
        try_cast(started_at as timestamp)  as started_at_ny,
        try_cast(ended_at as timestamp)    as ended_at_ny,
        nullif(trim(start_station_id), '') as start_trip_station_id,
        nullif(trim(start_station_name), '') as start_station_name,
        nullif(trim(end_station_id), '')   as end_trip_station_id,
        nullif(trim(end_station_name), '') as end_station_name,
        try_cast(start_lat as double) as start_lat, try_cast(start_lng as double) as start_lon,
        try_cast(end_lat as double)   as end_lat,   try_cast(end_lng as double)   as end_lon,
        _month,
        _source_file
    from {{ ref('trips') }}
)
select
    *,
    {{ ny_to_utc('started_at_ny') }} as started_at_utc,
    {{ ny_to_utc('ended_at_ny') }}   as ended_at_utc,
    -- durations and checks in UTC: in NY local time a trip across a DST change is an hour off
    date_diff('second', {{ ny_to_utc('started_at_ny') }}, {{ ny_to_utc('ended_at_ny') }}) / 60.0 as duration_min,
    case
        when started_at_ny is null or ended_at_ny is null then 'unparseable timestamp'
        when {{ ny_to_utc('ended_at_ny') }} < {{ ny_to_utc('started_at_ny') }} then 'ended before started'
        when {{ ny_to_utc('ended_at_ny') }} - {{ ny_to_utc('started_at_ny') }} > interval 24 hours
            then 'duration over 24 hours'
    end as reject_reason
from typed
