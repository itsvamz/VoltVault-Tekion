-- Diagnostic tool reports on repair orders (apc.map_repair_order). Technician-note
-- readings need the LLM extractor and stay in the Python worker.
with ro as (
  select
    dealer_id, raw_event_id, source, received_at, synthetic, data,
    {{ vv_vin("coalesce(data ->> 'vin', data -> 'vehicle' ->> 'vin')") }} as vin,
    nullif(trim(data ->> 'repairOrderId'), '') as ro_id,
    {{ vv_timestamp("data ->> 'modifiedTime'") }} as modified_at,
    {{ vv_date("coalesce(nullif(data ->> 'closedDate', ''), data ->> 'openedDate')") }} as closed,
    data -> 'odometer' as odometer,
    {{ vv_km("data -> 'odometer'") }} as odometer_km
  from {{ ref('stg_kept') }}
  where kind = 'repair_order'
),
latest as (
  select *, row_number() over (partition by dealer_id, ro_id order by modified_at desc, received_at, raw_event_id) as rn
  from ro
  where vin is not null and ro_id is not null and modified_at is not null and closed is not null
    and not (jsonb_typeof(odometer) = 'object' and {{ vv_number("odometer ->> 'value'") }} is not null and odometer_km is null)
),
reports as (
  select l.*, rep, (i - 1) as report_index,
         upper(coalesce(rep ->> 'measurementType', '')) as mtype,
         {{ vv_number("rep ->> 'value'") }} as value,
         trim(coalesce(rep ->> 'unit', '')) as unit
  from latest l, jsonb_array_elements(coalesce(l.data -> 'diagnosticReports', '[]'::jsonb)) with ordinality as x(rep, i)
  where l.rn = 1
)
select dealer_id, ro_id || ':tool:' || report_index as id, vin,
       coalesce({{ vv_date("rep ->> 'testedAt'") }}, closed) as date,
       value, '%' as unit, 'diagnostic_test' as kind, 'health' as measurement, rep ->> 'tool' as tool,
       'tool report' as confirmed_by, ro_id as repair_order_id, 'confirmed' as state, modified_at,
       source, received_at, raw_event_id, synthetic, report_index,
       dealer_id || ':' || ro_id || ':tool:' || report_index as key
from reports
where mtype in ('SOH', 'STATE_OF_HEALTH', 'HEALTH', 'CAPACITY_RETENTION')
  and value is not null and unit = '%' and value > 0 and value <= 100
