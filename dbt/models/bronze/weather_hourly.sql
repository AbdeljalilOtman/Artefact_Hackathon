-- One hour inside one Open-Meteo response; every response is kept, provisional ones included (I3).
{{ config(enabled=var('has_weather', false)) }}
select
    regexp_extract(_source_file, '/weather/(archive|forecast)/', 1)                        as api,
    strptime(regexp_extract(_source_file, '/(\d{8}T\d{6})\d*Z\.json\.gz$', 1), '%Y%m%dT%H%M%S') as fetched_at_utc,
    unnest(hourly.time)            as time,
    unnest(hourly.temperature_2m)  as temperature_2m,
    unnest(hourly.precipitation)   as precipitation,
    unnest(hourly.rain)            as rain,
    unnest(hourly.snowfall)        as snowfall,
    unnest(hourly.wind_speed_10m)  as wind_speed_10m,
    unnest(hourly.weather_code)    as weather_code,
    _source_file
from (
    select filename as _source_file, hourly
    from read_json('{{ raw_path("weather/*/*/*.json.gz") }}',
                   columns = {'hourly': 'STRUCT("time" VARCHAR[], temperature_2m DOUBLE[], precipitation DOUBLE[], rain DOUBLE[], snowfall DOUBLE[], wind_speed_10m DOUBLE[], weather_code INTEGER[])'},
                   filename = true)
)
