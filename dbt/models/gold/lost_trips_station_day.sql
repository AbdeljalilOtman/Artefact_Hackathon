-- One NYC station on today's New York date: estimated unmet departures within the observed window (LT-01),
-- with scored, unscored, unknown and covered seconds published next to it (D9, DQ-02).
-- Observed window = from max(New York midnight, collection start) to the calculation time.
with day as (
    select
        cast({{ to_ny(calc_time()) }} as date)                                         as date_ny,
        {{ ny_to_utc("cast(cast(" ~ to_ny(calc_time()) ~ " as date) as timestamp)") }}  as day_start_utc
),
obs_window as (
    select
        d.date_ny,
        greatest(d.day_start_utc, (select min(snapshot_at_utc) from {{ ref('station_snapshot') }})) as window_start_utc,
        {{ calc_time() }} as window_end_utc
    from day d
),
stations as (
    select station_id, name from {{ ref('dim_station') }} where is_nyc
),
covered as (
    select i.station_id,
           sum(greatest(0, date_diff('second',
               greatest(i.period_start_utc, w.window_start_utc),
               least(coalesce(i.period_end_utc, w.window_end_utc), w.window_end_utc)))) as covered_seconds
    from {{ ref('station_interval') }} i cross join obs_window w
    where i.condition = 'rental' and i.state <> 'UNKNOWN'
    group by i.station_id
),
loss as (
    select station_id,
           sum(empty_seconds) filter (where is_scored)      as scored_empty_seconds,
           sum(empty_seconds) filter (where not is_scored)  as unscored_empty_seconds,
           sum(estimated_unmet_departures)                  as estimated_unmet_departures
    from {{ ref('lost_trips_segment') }}
    group by station_id
),
calc as (
    select
        s.station_id,
        s.name,
        w.date_ny,
        coalesce(l.scored_empty_seconds, 0)   as scored_empty_seconds,
        coalesce(l.unscored_empty_seconds, 0) as unscored_empty_seconds,
        coalesce(c.covered_seconds, 0)        as covered_seconds,
        greatest(0, date_diff('second', w.window_start_utc, w.window_end_utc)) as expected_seconds,
        l.estimated_unmet_departures
    from stations s
    cross join obs_window w
    left join loss l using (station_id)
    left join covered c using (station_id)
)
select
    station_id,
    name,
    date_ny,
    case
        when scored_empty_seconds > 0 then round(estimated_unmet_departures, 3)
        when unscored_empty_seconds > 0 then null   -- estimate unavailable: no baseline
        else 0
    end                                                              as estimated_unmet_departures,
    scored_empty_seconds,
    unscored_empty_seconds,
    greatest(0, expected_seconds - covered_seconds)                 as unknown_seconds,
    covered_seconds,
    expected_seconds,
    case
        when scored_empty_seconds + unscored_empty_seconds = 0 then 'no empty time observed'
        when unscored_empty_seconds = 0 then 'complete'
        when scored_empty_seconds = 0 then 'unavailable'
        else 'partial'
    end                                                              as estimate_status,
{% if var('has_trips', false) %}
    (select any_value(baseline_version) from {{ ref('demand_profile') }}) as baseline_version,
{% else %}
    cast(null as varchar) as baseline_version,
{% endif %}
    '{{ var("run_id") }}' as run_id
from calc
