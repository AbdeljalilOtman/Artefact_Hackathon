-- LB-03: every currently empty station has an ongoing interval, hence a start time and a duration.
select station_id from {{ ref('live_board') }}
where rental_state = 'EMPTY' and (empty_since_utc is null or empty_minutes is null)
