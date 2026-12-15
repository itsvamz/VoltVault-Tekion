-- One row per stored APC event with its data, kind and EV decision (apc.keeps).
with raw as (
  select id as raw_event_id, dealer_id, source, type, received_at,
         payload::jsonb as payload
  from {{ source('platform', 'raw_events') }}
  where type in ('inventory.updated', 'repairOrder.closed', 'deal.closed')
)
select
  raw_event_id, dealer_id, source, received_at,
  case type when 'inventory.updated' then 'inventory' when 'repairOrder.closed' then 'repair_order' else 'deal' end as kind,
  coalesce(payload -> 'data', '{}'::jsonb) as data,
  coalesce((payload ->> 'synthetic')::boolean, false) as synthetic,
  coalesce(payload -> 'data' ->> 'fuelType', payload -> 'data' -> 'vehicle' ->> 'fuelType') as fuel,
  coalesce(payload -> 'data' -> 'tradeIn' ->> 'fuelType', payload -> 'data' -> 'tradeIn' -> 'vehicle' ->> 'fuelType') as trade_fuel
from raw
