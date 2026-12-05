-- One piece of an empty rental period of a NYC station today, cut at UTC hour boundaries (= New York hour
-- boundaries, which include New York midnight), with the expected departure rate of that local hour (D9):
--   estimated_unmet_departures = expected_departures_per_hour * empty_seconds / 3600
-- A piece whose station has no usable baseline for that hour is "unscored": counted, never estimated.
with day as (
    select
        cast({{ to_ny(calc_time()) }} as date)                                         as date_ny,
        {{ ny_to_utc("cast(cast(" ~ to_ny(calc_time()) ~ " as date) as timestamp)") }}  as day_start_utc
),
empties as (
    select
        i.station_id,
        i.period_start_utc,
        i.start_unknown,
        greatest(i.period_start_utc, d.day_start_utc)                       as seg_from,
        least(coalesce(i.period_end_utc, {{ calc_time() }}), {{ calc_time() }}) as seg_to,
        d.date_ny
    from {{ ref('station_interval') }} i cross join day d
    where i.condition = 'rental' and i.state = 'EMPTY'
),
pieces as (
    select *, unnest(range(date_trunc('hour', seg_from), seg_to, interval 1 hour)) as hour_utc
    from empties
    where seg_to > seg_from
),
cut as (
    select
        station_id, period_start_utc, start_unknown, date_ny, hour_utc,
        greatest(seg_from, hour_utc)                    as piece_start_utc,
        least(seg_to, hour_utc + interval 1 hour)       as piece_end_utc
    from pieces
),
timed as (
    select *,
        date_diff('second', piece_start_utc, piece_end_utc) as empty_seconds,
        isodow({{ to_ny('hour_utc') }})                      as day_of_week_ny,
        hour({{ to_ny('hour_utc') }})                        as hour_of_day_ny
    from cut
)
select
    t.station_id,
    t.date_ny,
    t.period_start_utc,
    t.piece_start_utc,
    t.piece_end_utc,
    t.empty_seconds,
    t.day_of_week_ny,
    t.hour_of_day_ny,
    t.start_unknown,
{% if var('has_trips', false) %}
    case when dp.is_usable then dp.avg_departures_per_hour end                   as expected_departures_per_hour,
    coalesce(dp.is_usable, false)                                                as is_scored,
    case when dp.is_usable then dp.avg_departures_per_hour * t.empty_seconds / 3600.0 end
                                                                                 as estimated_unmet_departures,
    dp.sample_hours                                                              as baseline_sample_hours,
{% else %}
    cast(null as double)  as expected_departures_per_hour,
    false                 as is_scored,
    cast(null as double)  as estimated_unmet_departures,
    cast(null as bigint)  as baseline_sample_hours,
{% endif %}
    '{{ var("run_id") }}' as run_id
from timed t
{% if var('has_trips', false) %}
left join {{ ref('demand_profile') }} dp
    on dp.station_id = t.station_id
   and dp.day_of_week_ny = t.day_of_week_ny
   and dp.hour_of_day_ny = t.hour_of_day_ny
{% endif %}
where t.empty_seconds > 0
