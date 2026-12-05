-- One station inside one station_information file (I1).
select
    s ->> 'station_id'                     as station_id,
    s ->> 'short_name'                     as short_name,
    s ->> 'name'                           as name,
    try_cast(s ->> 'lat' as double)        as lat,
    try_cast(s ->> 'lon' as double)        as lon,
    try_cast(s ->> 'capacity' as integer)  as capacity,
    s ->> 'region_id'                      as region_id,
    last_updated,
    s                                      as station_json,
    _source_file
from (
    select filename as _source_file, last_updated, unnest(json_extract(data, '$.stations[*]')) as s
    from read_json('{{ raw_path("gbfs/station_information/*/*.json.gz") }}',
                   columns = {'last_updated': 'BIGINT', 'data': 'JSON'}, filename = true)
)
