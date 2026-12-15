-- Odometer in miles is stored as km (x 1.609344, 0.1 km), as apc._km does.
select v.key, v.odometer_km, e.data -> 'odometer' as odometer
from {{ ref('vehicles') }} v
join {{ ref('stg_apc_events') }} e on e.raw_event_id = v.raw_event_id
where upper(e.data -> 'odometer' ->> 'unit') in ('MI', 'MILES')
  and abs(v.odometer_km - (e.data -> 'odometer' ->> 'value')::double precision * 1.609344) > 0.051
