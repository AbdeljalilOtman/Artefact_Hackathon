-- One valid trip, linked to live stations through station_id_map (D2, D3). History model (D24).
{{ config(enabled=var('has_trips', false), tags=['history']) }}
with stg as (
    select * from {{ ref('stg_trips') }} where reject_reason is null and ride_id is not null
),
dup_ids as (  -- April and June had none; a hash lookup is far cheaper than sorting 11M rows
    select ride_id from stg group by ride_id having count(*) > 1
),
valid as (
    select * from stg where ride_id not in (select ride_id from dup_ids)
    union all
    select * from stg where ride_id in (select ride_id from dup_ids)
    qualify row_number() over (partition by ride_id order by _source_file) = 1
)
select
    v.ride_id,
    v.rideable_type,
    v.member_casual,
    v.started_at_utc,
    v.started_at_ny,
    v.ended_at_utc,
    v.ended_at_ny,
    date_trunc('hour', v.started_at_utc)  as start_hour_utc,
    round(v.duration_min, 2)              as duration_min,
    ms.station_id                         as start_station_id,
    me.station_id                         as end_station_id,
    v.start_trip_station_id,
    v.end_trip_station_id,
    ms.station_id is not null and ms.station_id = me.station_id as is_round_trip,
    v._month                              as month
from valid v
left join {{ ref('station_id_map') }} ms on ms.trip_station_id = v.start_trip_station_id
left join {{ ref('station_id_map') }} me on me.trip_station_id = v.end_trip_station_id
