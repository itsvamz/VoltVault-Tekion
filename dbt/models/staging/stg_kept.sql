-- EV-only storage: an event is kept when its record (or, for a deal, the car sold or the
-- trade-in) is an EV. Records that do not say go to the error list in Python; here they
-- are simply not kept.
select *
from {{ ref('stg_apc_events') }}
where case kind
        when 'deal' then coalesce({{ vv_is_ev('fuel') }}, false) or coalesce({{ vv_is_ev('trade_fuel') }}, false)
        else coalesce({{ vv_is_ev('fuel') }}, false)
      end
