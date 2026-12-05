{#- Path to a file or glob under data/raw (docs/ARCHITECTURE.md §6). DATA_DIR is relative to the repo root. -#}
{% macro raw_path(rel) -%}
{{ env_var('DATA_DIR', 'data') }}/raw/{{ rel }}
{%- endmacro %}

{#- Calculation time of this build, as a UTC timestamp literal. Every live table uses the same instant. -#}
{% macro calc_time() -%}
TIMESTAMP '{{ run_started_at.strftime("%Y-%m-%d %H:%M:%S") }}'
{%- endmacro %}

{#- UTC timestamp -> New York local timestamp (D3). -#}
{% macro to_ny(col) -%}
timezone('{{ var("business_timezone") }}', ({{ col }}) AT TIME ZONE 'UTC')
{%- endmacro %}

{#- New York local timestamp -> UTC timestamp (D3). -#}
{% macro ny_to_utc(col) -%}
timezone('UTC', timezone('{{ var("business_timezone") }}', {{ col }}))
{%- endmacro %}
