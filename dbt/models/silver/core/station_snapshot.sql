-- One station observed in one feed snapshot, with independent rental and return states (D4, D5, D17).
-- Rebuilt every cycle from the live window (default 24 h before the calculation time).
with s as (
    select distinct on (station_id, snapshot_at_utc) *
    from {{ ref('stg_station_status') }}
    where snapshot_at_utc >= {{ calc_time() }} - interval {{ var('live_window_hours') }} hours
    order by station_id, snapshot_at_utc, _source_file
),
flags as (
    select
        *,
        date_diff('second', last_reported_utc, snapshot_at_utc) as report_age_s,
        last_reported_utc is not null
            and date_diff('second', last_reported_utc, snapshot_at_utc) <= {{ var('max_station_report_age_seconds') }}
            as is_report_fresh
    from s
)
select
    station_id,
    snapshot_at_utc,
    last_reported_utc,
    report_age_s,
    bikes_available, ebikes_available, classic_available,
    docks_available, bikes_disabled, docks_disabled,
    is_installed, is_renting, is_returning,
    is_report_fresh,
    case
        when not is_report_fresh or is_installed is null or bikes_available is null then 'UNKNOWN'
        when not is_installed then 'INACTIVE'
        when not is_renting   then 'RENTALS_DISABLED'
        when bikes_available = 0 then 'EMPTY'
        else 'AVAILABLE'
    end as rental_state,
    case
        when not is_report_fresh or is_installed is null or docks_available is null then 'UNKNOWN'
        when not is_installed  then 'INACTIVE'
        when not is_returning  then 'RETURNS_DISABLED'
        when docks_available = 0 then 'FULL'
        else 'AVAILABLE'
    end as return_state
from flags
