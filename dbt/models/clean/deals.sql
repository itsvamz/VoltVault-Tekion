-- apc.map_deal, newest modified time per (dealer, deal) wins.
with mapped as (
  select
    dealer_id, raw_event_id, source, received_at, synthetic, data,
    nullif(trim(data ->> 'dealId'), '') as deal_id,
    {{ vv_timestamp("data ->> 'modifiedTime'") }} as modified_at,
    case upper(coalesce(data ->> 'dealType', '')) when 'RETAIL' then 'retail' when 'WHOLESALE' then 'wholesale' when 'TRADE_IN' then 'trade_in' end as deal_type,
    {{ vv_date("data ->> 'contractDate'") }} as date,
    {{ vv_vin("coalesce(data ->> 'vin', data -> 'vehicle' ->> 'vin')") }} as vin,
    coalesce(data -> 'tradeIn', '{}'::jsonb) as trade
  from {{ ref('stg_kept') }}
  where kind = 'deal'
),
valid as (
  select *, {{ vv_vin("trade ->> 'vin'") }} as trade_vin_ok, {{ vv_km("trade -> 'odometer'") }} as trade_km
  from mapped
  where deal_id is not null and modified_at is not null and deal_type is not null and date is not null and vin is not null
),
checked as (
  select * from valid
  where (coalesce(trade ->> 'vin', '') = '' or trade_vin_ok is not null)
    and not (jsonb_typeof(trade -> 'odometer') = 'object' and {{ vv_number("trade -> 'odometer' ->> 'value'") }} is not null and trade_km is null)
),
ranked as (
  select *, row_number() over (partition by dealer_id, deal_id order by modified_at desc, received_at, raw_event_id) as rn
  from checked
)
select dealer_id, deal_id, vin, date, deal_type,
       case when coalesce(trade ->> 'vin', '') <> '' then trade_vin_ok end as trade_vin,
       {{ vv_number("trade ->> 'acv'") }} as trade_acv,
       {{ vv_number("trade ->> 'allowance'") }} as trade_allowance,
       {{ vv_number("trade ->> 'reconCost'") }} as recon_cost,
       trade_km as trade_odometer_km,
       case when coalesce({{ vv_number("trade ->> 'year'") }}, 0) <> 0 then trunc({{ vv_number("trade ->> 'year'") }})::int end as trade_year,
       nullif(trim(trade ->> 'make'), '') as trade_make,
       nullif(trim(trade ->> 'model'), '') as trade_model,
       nullif(upper(coalesce(nullif(trade ->> 'fuelType', ''), trade -> 'vehicle' ->> 'fuelType', '')), '') as trade_fuel_type,
       case when deal_type in ('retail', 'wholesale') then {{ vv_number("data ->> 'salePrice'") }} end as disposal_price,
       {{ vv_number("data ->> 'salePrice'") }} as sale_price,
       modified_at, source, received_at, raw_event_id, synthetic,
       dealer_id || ':' || deal_id as key
from ranked where rn = 1
