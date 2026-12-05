-- LT-01: a station's daily estimate is the sum of its hourly pieces, and empty time never exceeds the window.
select d.station_id
from {{ ref('lost_trips_station_day') }} d
left join (
    select station_id, sum(estimated_unmet_departures) as est, sum(empty_seconds) as secs
    from {{ ref('lost_trips_segment') }} group by station_id
) s using (station_id)
where (d.scored_empty_seconds > 0 and abs(d.estimated_unmet_departures - s.est) > 0.01)
   or d.scored_empty_seconds + d.unscored_empty_seconds > d.expected_seconds + 1
