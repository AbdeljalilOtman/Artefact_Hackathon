-- One station inside one station_status file (I1). Incremental: a file already loaded is never loaded again;
-- after the first build only the last two date partitions are read (hive pruning on dt).
{{ config(materialized='incremental') }}

with files as (
    select filename as _source_file, last_updated, ttl, version, data
    from read_json(
        '{{ raw_path("gbfs/station_status/*/*.json.gz") }}',
        columns = {'last_updated': 'BIGINT', 'ttl': 'INTEGER', 'version': 'VARCHAR', 'data': 'JSON'},
        filename = true, hive_partitioning = true, hive_types = {'dt': 'VARCHAR'}
    )
    {% if is_incremental() %}
    where dt >= strftime(current_date - 1, '%Y-%m-%d')
      and filename not in (select distinct _source_file from {{ this }})
    {% endif %}
),

stations as (
    select _source_file, last_updated, ttl, version,
           unnest(json_extract(data, '$.stations[*]')) as s
    from files
)

select
    s ->> 'station_id'                                as station_id,
    last_updated,
    ttl,
    version,
    try_cast(s ->> 'num_bikes_available' as integer)  as num_bikes_available,
    try_cast(s ->> 'num_ebikes_available' as integer) as num_ebikes_available,
    try_cast(s ->> 'num_bikes_disabled' as integer)   as num_bikes_disabled,
    try_cast(s ->> 'num_docks_available' as integer)  as num_docks_available,
    try_cast(s ->> 'num_docks_disabled' as integer)   as num_docks_disabled,
    try_cast(s ->> 'is_installed' as integer)         as is_installed,
    try_cast(s ->> 'is_renting' as integer)           as is_renting,
    try_cast(s ->> 'is_returning' as integer)         as is_returning,
    try_cast(s ->> 'last_reported' as bigint)         as last_reported,
    s                                                 as station_json,
    _source_file,
    current_timestamp at time zone 'UTC'              as _loaded_at  -- naive UTC, like every *_utc column
from stations
