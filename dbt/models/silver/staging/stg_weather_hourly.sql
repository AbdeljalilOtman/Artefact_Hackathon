-- Typed hourly weather rows from every response, labelled archive or forecast, with the fetch time.
{{ config(enabled=var('has_weather', false)) }}
select
    strptime("time", '%Y-%m-%dT%H:%M') as hour_utc,
    api                                as source,
    fetched_at_utc,
    temperature_2m                     as temperature_c,
    precipitation                      as precipitation_mm,
    rain                               as rain_mm,
    snowfall                           as snowfall_cm,
    wind_speed_10m                     as wind_speed_kmh,
    weather_code,
    _source_file
from {{ ref('weather_hourly') }}
