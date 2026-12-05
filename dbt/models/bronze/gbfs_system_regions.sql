-- One region inside one system_regions file (I1).
select
    r ->> 'region_id' as region_id,
    r ->> 'name'      as name,
    last_updated,
    _source_file
from (
    select filename as _source_file, last_updated, unnest(json_extract(data, '$.regions[*]')) as r
    from read_json('{{ raw_path("gbfs/system_regions/*/*.json.gz") }}',
                   columns = {'last_updated': 'BIGINT', 'data': 'JSON'}, filename = true)
)
