-- One line of a monthly trip CSV, every column as text (I2). Read from the lossless Parquet copy of the zip.
{{ config(enabled=var('has_trips', false)) }}
select *, regexp_extract(filename, 'month=(\d{6})', 1) as _month
from read_parquet('{{ raw_path("trips/parquet/*/*.parquet") }}', filename = true, union_by_name = true)
