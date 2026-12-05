-- One continuous period a NYC station spent in one rental or return state ("gaps and islands", D4, D5, D17).
-- An observation is held for at most max_hold_seconds; a longer gap breaks the period, and the next one is
-- marked start_unknown. A change is timed with the station's own last_reported when it falls between the
-- two snapshots (M0 review R4), otherwise with the snapshot that first showed it.
{% set hold = var('max_hold_seconds') %}
with obs as (
    select s.station_id, 'rental' as condition, s.snapshot_at_utc, s.last_reported_utc, s.rental_state as state
    from {{ ref('station_snapshot') }} s join {{ ref('dim_station') }} d using (station_id)
    where d.is_nyc
    union all
    select s.station_id, 'return', s.snapshot_at_utc, s.last_reported_utc, s.return_state
    from {{ ref('station_snapshot') }} s join {{ ref('dim_station') }} d using (station_id)
    where d.is_nyc
),
o as (
    select *,
        lag(snapshot_at_utc) over w  as prev_at,
        lag(state) over w            as prev_state,
        lead(snapshot_at_utc) over w as next_at
    from obs
    window w as (partition by station_id, condition order by snapshot_at_utc)
),
m as (
    select *,
        prev_at is null or date_diff('second', prev_at, snapshot_at_utc) > {{ hold }} as after_gap
    from o
),
g as (
    select *,
        sum(case when after_gap or state <> prev_state then 1 else 0 end)
            over (partition by station_id, condition order by snapshot_at_utc rows unbounded preceding) as period_no
    from m
),
p as (
    select
        station_id, condition, period_no,
        any_value(state)                              as state,
        min(snapshot_at_utc)                          as first_obs_utc,
        max(snapshot_at_utc)                          as last_obs_utc,
        count(*)                                      as n_snapshots,
        arg_min_null(after_gap, snapshot_at_utc)           as start_unknown,
        arg_min_null(prev_at, snapshot_at_utc)             as prev_obs_utc,
        arg_min_null(last_reported_utc, snapshot_at_utc)   as first_last_reported_utc,
        arg_max_null(next_at, snapshot_at_utc)             as next_obs_utc
    from g
    group by all
),
starts as (
    select *,
        case
            when not start_unknown and first_last_reported_utc > prev_obs_utc
                 and first_last_reported_utc <= first_obs_utc then first_last_reported_utc
            else first_obs_utc
        end as period_start_utc
    from p
),
ends as (
    select *,
        lead(period_start_utc) over (partition by station_id, condition order by period_no) as next_start_utc,
        lead(start_unknown)    over (partition by station_id, condition order by period_no) as next_after_gap
    from starts
)
select
    station_id,
    condition,
    period_start_utc,
    state,
    case
        when next_start_utc is not null and not next_after_gap then next_start_utc
        when next_obs_utc is not null or date_diff('second', last_obs_utc, {{ calc_time() }}) > {{ var('max_feed_age_seconds') }}
            then last_obs_utc + interval {{ hold }} seconds
    end                                                                       as period_end_utc,
    round(date_diff('second', period_start_utc, coalesce(period_end_utc, {{ calc_time() }})) / 60.0, 1) as duration_min,
    period_end_utc is null                                                    as is_ongoing,
    start_unknown,
    n_snapshots,
    first_obs_utc,
    last_obs_utc
from ends
