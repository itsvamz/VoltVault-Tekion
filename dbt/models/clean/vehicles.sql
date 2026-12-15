-- apc.map_inventory, newest modified time per (dealer, VIN) wins (worker.upsert).
with ranked as (
  select *, row_number() over (partition by dealer_id, vin order by modified_at desc, received_at, raw_event_id) as rn
  from {{ ref('inventory_versions') }}
)
select dealer_id, vin, coalesce(nullif(stock_raw, ''), right(vin, 6)) as stock, year_n::int as year, make, model, trim, pack_kwh,
       chemistry, in_service, odometer_km, acv, fuel_type, status, modified_at, source, received_at, raw_event_id, synthetic,
       dealer_id || ':' || vin as key
from ranked where rn = 1
