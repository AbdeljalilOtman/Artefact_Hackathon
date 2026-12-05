-- DQ-03 (M5 done-when): at least 97% of valid historical trips start at a linked live station (D2).
{{ config(enabled=var('has_trips', false), tags=['history']) }}
select count(start_station_id) * 1.0 / count(*) as coverage
from {{ ref('trip') }}
having count(start_station_id) * 1.0 / count(*) < 0.97
