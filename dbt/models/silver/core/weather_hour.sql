-- One UTC hour in New York: before the current hour the latest archive fetch, from it on the latest forecast (D16).
{{ config(enabled=var('has_weather', false)) }}
with ranked as (
    select *,
        case when hour_utc < date_trunc('hour', {{ calc_time() }}) then 'archive' else 'forecast' end as wanted
    from {{ ref('stg_weather_hourly') }}
),
picked as (
    select * from ranked
    where source = wanted
    qualify row_number() over (partition by hour_utc order by fetched_at_utc desc) = 1
)
select
    hour_utc,
    {{ to_ny('hour_utc') }}                                   as hour_ny,
    cast({{ to_ny('hour_utc') }} as date)                     as date_ny,
    hour({{ to_ny('hour_utc') }})                             as hour_of_day_ny,
    isodow({{ to_ny('hour_utc') }})                           as day_of_week_ny,
    temperature_c, precipitation_mm, rain_mm, snowfall_cm, wind_speed_kmh, weather_code,
    coalesce(precipitation_mm, 0) >= {{ var('wet_hour_threshold_mm') }} as is_wet,
    source,
    fetched_at_utc
from picked
