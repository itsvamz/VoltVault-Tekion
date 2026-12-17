-- apc.map_repair_order (the visit), newest modified time per (dealer, repair order) wins.
with ranked as (
  select *, row_number() over (partition by dealer_id, ro_id order by modified_at desc, received_at, raw_event_id) as rn
  from {{ ref('repair_order_versions') }}
)
select dealer_id, ro_id, vin, date,
       (select coalesce(jsonb_agg(op ->> 'opCode' order by i), '[]'::jsonb)::text
          from jsonb_array_elements(coalesce(data -> 'operations', '[]'::jsonb)) with ordinality as o(op, i)
         where coalesce(op ->> 'opCode', '') <> '') as op_codes,
       (select r.value from {{ ref('battery_readings') }} r
         where r.dealer_id = ranked.dealer_id and r.repair_order_id = ranked.ro_id order by r.report_index limit 1) as battery_result,
       odometer_km, {{ vv_pack_replaced('data') }} as pack_replaced, modified_at, source, received_at, raw_event_id, synthetic,
       dealer_id || ':' || ro_id as key
from ranked where rn = 1
