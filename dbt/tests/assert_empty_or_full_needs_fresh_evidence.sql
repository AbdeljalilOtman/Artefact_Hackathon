-- PRODUCT.md §3.1 (LB-01, LB-02): a closed or stale station is never "empty" or "full".
select station_id, rental_state, return_state, report_age_s
from {{ ref('live_board') }}
where (rental_state = 'EMPTY' or return_state = 'FULL')
  and (report_age_s is null or report_age_s > {{ var('max_station_report_age_seconds') }} + {{ var('max_feed_age_seconds') }})
