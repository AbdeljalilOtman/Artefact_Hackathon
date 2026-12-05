-- One live station during one historical UTC hour: departures and arrivals, 0 when none (PRODUCT.md §9.1).
-- Zero hours are written only for loaded months in which the station had at least one trip, so no zeros are
-- invented for months before a station existed. History model (D24).
{{ config(enabled=var('has_trips', false), tags=['history']) }}
with months as (
    select distinct month from {{ ref('trip') }}
),
bounds as (
    select
        month,
        {{ ny_to_utc("strptime(month, '%Y%m')") }}                      as start_utc,
        {{ ny_to_utc("strptime(month, '%Y%m') + interval 1 month") }}   as end_utc
    from months
),
station_months as (
    select start_station_id as station_id, month from {{ ref('trip') }} where start_station_id is not null
    union
    select end_station_id, month from {{ ref('trip') }} where end_station_id is not null
),
grid as (
    select sm.station_id, sm.month,
           unnest(range(b.start_utc, b.end_utc, interval 1 hour)) as hour_utc
    from station_months sm join bounds b using (month)
),
departures as (
    select start_station_id as station_id, start_hour_utc as hour_utc, count(*) as n
    from {{ ref('trip') }} where start_station_id is not null group by all
),
arrivals as (
    select end_station_id as station_id, date_trunc('hour', ended_at_utc) as hour_utc, count(*) as n
    from {{ ref('trip') }} where end_station_id is not null group by all
)
select
    g.station_id,
    g.hour_utc,
    g.month,
    coalesce(d.n, 0)                        as departures,
    coalesce(a.n, 0)                        as arrivals,
    cast({{ to_ny('g.hour_utc') }} as date) as date_ny,
    hour({{ to_ny('g.hour_utc') }})         as hour_of_day_ny,
    isodow({{ to_ny('g.hour_utc') }})       as day_of_week_ny,
    g.hour_utc                              as weather_hour_utc
from grid g
left join departures d using (station_id, hour_utc)
left join arrivals a using (station_id, hour_utc)
