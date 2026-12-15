-- Every mappable inventory version (apc.map_inventory); vehicles keeps the newest.
with mapped as (
  select
    dealer_id, raw_event_id, source, received_at, synthetic,
    {{ vv_vin("data ->> 'vin'") }} as vin,
    data ->> 'vin' as vin_raw,
    data ->> 'stockNumber' as stock_raw,
    {{ vv_number("data ->> 'year'") }} as year_n,
    nullif(trim(data ->> 'make'), '') as make,
    nullif(trim(data ->> 'model'), '') as model,
    data ->> 'trim' as trim,
    {{ vv_number("data ->> 'batteryCapacityKwh'") }} as pack_kwh,
    data ->> 'batteryChemistry' as chemistry,
    {{ vv_date("data ->> 'inServiceDate'") }} as in_service,
    data -> 'odometer' as odometer,
    {{ vv_km("data -> 'odometer'") }} as odometer_km,
    {{ vv_number("data ->> 'acv'") }} as acv,
    nullif(upper(coalesce(data ->> 'fuelType', '')), '') as fuel_type,
    data ->> 'status' as status,
    {{ vv_timestamp("data ->> 'modifiedTime'") }} as modified_at
  from {{ ref('stg_kept') }}
  where kind = 'inventory'
),
valid as (
  select * from mapped
  where vin is not null and coalesce(year_n, 0) <> 0 and make is not null and model is not null and modified_at is not null
    -- an odometer value without a known unit is unmappable (apc._km)
    and not (jsonb_typeof(odometer) = 'object' and {{ vv_number("odometer ->> 'value'") }} is not null and odometer_km is null)
)
select * from valid
