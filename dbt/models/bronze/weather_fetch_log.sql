-- One request to Open-Meteo, errors included (I3 manifest).
{{ config(enabled=var('has_weather', false)) }}
select try_cast(fetched_at_utc as timestamp) as fetched_at_utc, api, url, http_status, bytes, sha256, file, error
from read_json('{{ raw_path("weather/_manifest.jsonl") }}', format = 'newline_delimited',
               columns = {'fetched_at_utc': 'VARCHAR', 'api': 'VARCHAR', 'url': 'VARCHAR', 'http_status': 'INTEGER',
                          'bytes': 'BIGINT', 'sha256': 'VARCHAR', 'file': 'VARCHAR', 'error': 'VARCHAR'},
               ignore_errors = true)  -- a line cut by a crash is skipped, as read_jsonl does
