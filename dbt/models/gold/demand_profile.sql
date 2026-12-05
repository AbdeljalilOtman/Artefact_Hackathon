-- One station x New York weekday x local hour: usual departures per hour, from the baseline months only
-- (cold months, D8), zero hours included. A rate is usable with at least baseline_min_sample_hours samples.
-- Weather groups (PRODUCT.md §9.1 step 5) are not used yet: the broad station/weekday/hour baseline applies.
-- History model (D24).
{{ config(enabled=var('has_trips', false), tags=['history']) }}
{% set months = var('baseline_months') %}
with base as (
    select * from {{ ref('station_hour') }}
    where cast(right(month, 2) as integer) in ({{ months | join(', ') }})
),
version as (
    select 'cold-months:' || string_agg(distinct month, ',' order by month) as baseline_version from base
)
select
    b.station_id,
    b.day_of_week_ny,
    b.hour_of_day_ny,
    round(avg(b.departures), 4)  as avg_departures_per_hour,
    round(avg(b.arrivals), 4)    as avg_arrivals_per_hour,
    count(*)                     as sample_hours,
    sum(b.departures)            as total_departures,
    count(*) >= {{ var('baseline_min_sample_hours') }} as is_usable,
    any_value(v.baseline_version) as baseline_version
from base b cross join version v
group by b.station_id, b.day_of_week_ny, b.hour_of_day_ny
