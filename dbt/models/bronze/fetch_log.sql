-- One fetch attempt by the collector, errors included (I1).
select
    try_cast(fetched_at_utc as timestamp) as fetched_at_utc,
    feed, url, http_status, outcome, last_updated, ttl, version, bytes, sha256, file, error
from read_json('{{ raw_path("gbfs/_fetch_log.jsonl") }}', format = 'newline_delimited',
               columns = {'fetched_at_utc': 'VARCHAR', 'feed': 'VARCHAR', 'url': 'VARCHAR',
                          'http_status': 'INTEGER', 'outcome': 'VARCHAR', 'last_updated': 'BIGINT',
                          'ttl': 'INTEGER', 'version': 'VARCHAR', 'bytes': 'BIGINT', 'sha256': 'VARCHAR',
                          'file': 'VARCHAR', 'error': 'VARCHAR'},
               ignore_errors = true)
