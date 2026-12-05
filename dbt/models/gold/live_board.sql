-- One monitored NYC station at one publication (LB-01..03, LT-02). Columns: ARCHITECTURE.md I4.
-- A station is UNKNOWN when it is missing from the newest feed snapshot, that snapshot is older than
-- max_feed_age_seconds, or the collector has not succeeded for max_collection_age_seconds (D5): it is never
-- shown as "empty".
with latest as (
    select * from {{ ref('station_snapshot') }}
    qualify row_number() over (partition by station_id order by snapshot_at_utc desc) = 1
),
newest_feed as (
    select max(snapshot_at_utc) as newest_snapshot_utc from {{ ref('station_snapshot') }}
),
collector as (
    select max(fetched_at_utc) as last_ok_fetch_utc
    from {{ ref('fetch_log') }}
    where feed = 'station_status' and outcome in ('new', 'unchanged')
),
ongoing as (
    select * from {{ ref('station_interval') }} where is_ongoing
),
lost_today as (
    select station_id, estimated_unmet_departures, estimate_status from {{ ref('lost_trips_station_day') }}
),
{% if var('has_trips', false) %}
baseline_now as (
    -- the station's usual departures for the current New York weekday and hour (LT-02)
    select station_id, avg_departures_per_hour, is_usable, sample_hours
    from {{ ref('demand_profile') }}
    where day_of_week_ny = isodow({{ to_ny(calc_time()) }})
      and hour_of_day_ny = hour({{ to_ny(calc_time()) }})
),
{% endif %}
board as (
    select
        d.station_id, d.name, d.lat, d.lon, d.capacity,
        l.bikes_available, l.ebikes_available, l.docks_available, l.bikes_disabled, l.docks_disabled,
        l.snapshot_at_utc is not null
            and l.snapshot_at_utc = nf.newest_snapshot_utc
            and date_diff('second', l.snapshot_at_utc, {{ calc_time() }}) <= {{ var('max_feed_age_seconds') }}
            and date_diff('second', c.last_ok_fetch_utc, {{ calc_time() }}) <= {{ var('max_collection_age_seconds') }}
            as evidence_ok,
        l.rental_state as snap_rental_state,
        l.return_state as snap_return_state,
        l.last_reported_utc,
        l.snapshot_at_utc
    from {{ ref('dim_station') }} d
    left join latest l using (station_id)
    cross join collector c
    cross join newest_feed nf
    where d.is_nyc
),
states as (
    select *,
        case when evidence_ok then snap_rental_state else 'UNKNOWN' end as rental_state,
        case when evidence_ok then snap_return_state else 'UNKNOWN' end as return_state
    from board
)
select
    s.station_id, s.name, s.lat, s.lon, s.capacity,
    s.bikes_available, s.ebikes_available, s.docks_available, s.bikes_disabled, s.docks_disabled,
    s.rental_state, s.return_state,
    case when s.rental_state = 'EMPTY' then r.period_start_utc end   as empty_since_utc,
    case when s.return_state = 'FULL'  then f.period_start_utc end   as full_since_utc,
    case when s.rental_state = 'EMPTY' then r.duration_min end       as empty_minutes,
    case when s.return_state = 'FULL'  then f.duration_min end       as full_minutes,
    coalesce(case when s.rental_state = 'EMPTY' then r.start_unknown end, false)
        or coalesce(case when s.return_state = 'FULL' then f.start_unknown end, false) as start_unknown,
{% if var('has_trips', false) %}
    case when b.is_usable then b.avg_departures_per_hour end as expected_departures_per_hour,
    coalesce(b.is_usable, false)                             as baseline_available,
    b.sample_hours                                           as baseline_sample_hours,
{% else %}
    cast(null as double)  as expected_departures_per_hour,
    false                 as baseline_available,
    cast(null as bigint)  as baseline_sample_hours,
{% endif %}
    lt.estimated_unmet_departures as estimated_lost_trips_today,
    lt.estimate_status            as lost_trips_estimate_status,
    case
        when s.rental_state = 'UNKNOWN' or s.return_state = 'UNKNOWN'           then 'verify data'
        when s.rental_state in ('INACTIVE', 'RENTALS_DISABLED')
             or s.return_state = 'RETURNS_DISABLED'                              then 'service restricted'
        when s.rental_state = 'EMPTY'                                            then 'review replenishment'
        when s.return_state = 'FULL'                                             then 'review bike removal'
        when coalesce(s.bikes_disabled, 0) + coalesce(s.docks_disabled, 0)
                 >= {{ var('maintenance_min_disabled_share') }} * nullif(s.capacity, 0)
                                                                                 then 'review maintenance'
    end as action_label,
    s.last_reported_utc,
    date_diff('second', s.last_reported_utc, {{ calc_time() }}) as report_age_s,
    s.snapshot_at_utc,
    '{{ var("run_id") }}' as run_id
from states s
left join ongoing r on r.station_id = s.station_id and r.condition = 'rental' and r.state = s.rental_state
left join ongoing f on f.station_id = s.station_id and f.condition = 'return' and f.state = s.return_state
left join lost_today lt on lt.station_id = s.station_id
{% if var('has_trips', false) %}
left join baseline_now b on b.station_id = s.station_id
{% endif %}
