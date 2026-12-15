-- Every mappable repair-order version (apc.map_repair_order); service_visits keeps the newest.
with mapped as (
  select
    dealer_id, raw_event_id, source, received_at, synthetic, data,
    {{ vv_vin("coalesce(data ->> 'vin', data -> 'vehicle' ->> 'vin')") }} as vin,
    nullif(trim(data ->> 'repairOrderId'), '') as ro_id,
    {{ vv_timestamp("data ->> 'modifiedTime'") }} as modified_at,
    {{ vv_date("coalesce(nullif(data ->> 'closedDate', ''), data ->> 'openedDate')") }} as date,
    data -> 'odometer' as odometer,
    {{ vv_km("data -> 'odometer'") }} as odometer_km
  from {{ ref('stg_kept') }}
  where kind = 'repair_order'
),
valid as (
  select * from mapped
  where vin is not null and ro_id is not null and modified_at is not null and date is not null
    and not (jsonb_typeof(odometer) = 'object' and {{ vv_number("odometer ->> 'value'") }} is not null and odometer_km is null)
)
select * from valid
