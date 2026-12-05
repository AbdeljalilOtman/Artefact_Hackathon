-- One quality or freshness measure at one publication (DQ-01, FRESH-*). Columns: ARCHITECTURE.md I4.
with board as (select * from {{ ref('live_board') }}),
measures as (
    select 'DQ-01' as measure_id, 'Fresh usable station coverage' as label,
           count(*) filter (where rental_state <> 'UNKNOWN')::double as numerator,
           count(*)::double as denominator,
           max(snapshot_at_utc) as source_time_utc
    from board
    union all
    select 'DQ-02', 'Observation time coverage today (covered / expected station-seconds)',
           sum(covered_seconds)::double, sum(expected_seconds)::double, max({{ calc_time() }})
    from {{ ref('lost_trips_station_day') }}
    union all
    select 'DQ-04', 'Currently empty stations with a usable baseline',
           count(*) filter (where baseline_available)::double, count(*)::double, max(snapshot_at_utc)
    from board where rental_state = 'EMPTY'
    union all
    select 'LT-01', 'Estimated lost trips today, scored stations only (partial when some are unscored)',
           sum(estimated_unmet_departures), null, max({{ calc_time() }})
    from {{ ref('lost_trips_station_day') }}
    union all
    {% if var('has_trips', false) %}
    select 'DQ-03', 'Historical trips whose start station links to a live station',
           count(start_station_id)::double, count(*)::double, max(started_at_utc)
    from {{ ref('trip') }}
    {% else %}
    select 'DQ-03', 'Trip history not landed yet', null, null, null
    {% endif %}
    union all
    select 'FRESH-gbfs', 'Age of the latest live snapshot (s)',
           date_diff('second', max(snapshot_at_utc), {{ calc_time() }}), null, max(snapshot_at_utc)
    from {{ ref('station_snapshot') }}
    union all
    select 'FRESH-collector', 'Seconds since the collector last succeeded',
           date_diff('second', max(fetched_at_utc), {{ calc_time() }}), null, max(fetched_at_utc)
    from {{ ref('fetch_log') }} where feed = 'station_status' and outcome in ('new', 'unchanged')
    union all
    select 'COLLECTION-start', 'Earliest snapshot in the live window', null, null, min(snapshot_at_utc)
    from {{ ref('station_snapshot') }}
    union all
    {% if var('has_weather', false) %}
    select 'FRESH-weather', 'Seconds since the last successful weather fetch',
           date_diff('second', max(fetched_at_utc), {{ calc_time() }}), null, max(fetched_at_utc)
    from {{ ref('weather_fetch_log') }} where error is null
    {% else %}
    select 'FRESH-weather', 'Weather not landed yet', null, null, null
    {% endif %}
    union all
    {% if var('has_trips', false) %}
    select 'FRESH-trips', 'Trip months landed / requested',
           count(distinct month)::double, {{ var('trip_months_requested', 0) }}, max(loaded_at_utc)
    from {{ ref('trip_load_log') }}
    {% else %}
    select 'FRESH-trips', 'Trip history not landed yet', 0, {{ var('trip_months_requested', 0) }}, null
    {% endif %}
)
select
    measure_id, label, numerator, denominator,
    case when measure_id like 'DQ-%' or measure_id = 'FRESH-trips'
         then numerator / nullif(denominator, 0) else numerator end as value,  -- denominator 0 -> null (N/A)
    source_time_utc,
    '{{ var("run_id") }}' as run_id
from measures
