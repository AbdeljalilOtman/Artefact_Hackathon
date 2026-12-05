-- Trip rows that fail validation, kept with their reason instead of being dropped silently. History model.
-- A duplicated ride_id keeps its first row (by file) in silver.trip; the extra copies land here.
{{ config(enabled=var('has_trips', false), tags=['history']) }}
with stg as (
    select * from {{ ref('stg_trips') }}
),
dup_ids as (
    select ride_id from stg where reject_reason is null and ride_id is not null
    group by ride_id having count(*) > 1
),
dup_extra as (
    select * exclude (reject_reason), 'duplicate ride_id' as reject_reason
    from stg
    where reject_reason is null and ride_id in (select ride_id from dup_ids)
    qualify row_number() over (partition by ride_id order by _source_file) > 1
)
select * exclude (reject_reason), coalesce(reject_reason, 'missing ride_id') as reject_reason
from stg
where reject_reason is not null or ride_id is null
union all
select * from dup_extra
