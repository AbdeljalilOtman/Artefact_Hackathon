-- Typed station_status rows with snapshot and report times in UTC (D3, D18).
select
    station_id,
    to_timestamp(last_updated)::timestamptz at time zone 'UTC'                       as snapshot_at_utc,
    case when last_reported >= epoch(TIMESTAMP '{{ var("min_valid_last_reported") }}')
         then to_timestamp(last_reported)::timestamptz at time zone 'UTC' end          as last_reported_utc,
    num_bikes_available                                                              as bikes_available,
    num_ebikes_available                                                             as ebikes_available,
    num_bikes_available - coalesce(num_ebikes_available, 0)                          as classic_available,
    num_docks_available                                                              as docks_available,
    num_bikes_disabled                                                               as bikes_disabled,
    num_docks_disabled                                                               as docks_disabled,
    is_installed = 1                                                                 as is_installed,
    is_renting = 1                                                                   as is_renting,
    is_returning = 1                                                                 as is_returning,
    _source_file
from {{ ref('gbfs_station_status') }}
