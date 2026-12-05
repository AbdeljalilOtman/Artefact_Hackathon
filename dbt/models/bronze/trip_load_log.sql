-- One month and GCS generation landed by the trip loader (I2 manifest).
{{ config(enabled=var('has_trips', false)) }}
select month, object, generation, crc32c, size, zip_file, parts, csv_rows, parquet_rows,
       try_cast(loaded_at_utc as timestamp) as loaded_at_utc
from read_json('{{ raw_path("trips/_manifest.jsonl") }}', format = 'newline_delimited',
               columns = {'month': 'VARCHAR', 'object': 'VARCHAR', 'generation': 'VARCHAR', 'crc32c': 'VARCHAR',
                          'size': 'BIGINT', 'zip_file': 'VARCHAR', 'parts': 'VARCHAR[]', 'csv_rows': 'BIGINT',
                          'parquet_rows': 'BIGINT', 'loaded_at_utc': 'VARCHAR'},
               ignore_errors = true)  -- a line cut by a crash is skipped, as read_jsonl does
