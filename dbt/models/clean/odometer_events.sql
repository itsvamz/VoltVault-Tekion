-- Odometer readings from inventory updates and repair orders (apc.map_inventory and
-- map_repair_order). The worker writes one for every version it applies, keyed by id, and
-- the newest modified time per id wins.
with rows as (
  select dealer_id, vin || ':' || left(modified_at, 10) || ':inventory' as id, vin, left(modified_at, 10) as date, odometer_km as km,
         modified_at, source, received_at, raw_event_id, synthetic
  from {{ ref('inventory_versions') }} where odometer_km is not null
  union all
  select dealer_id, vin || ':' || date || ':repair_order', vin, date, odometer_km, modified_at, source, received_at, raw_event_id, synthetic
  from {{ ref('repair_order_versions') }} where odometer_km is not null
),
ranked as (
  select *, row_number() over (partition by dealer_id, id order by modified_at desc, received_at, raw_event_id) as rn from rows
)
select dealer_id, id, vin, date, km, modified_at, source, received_at, raw_event_id, synthetic, dealer_id || ':' || id as key
from ranked where rn = 1
