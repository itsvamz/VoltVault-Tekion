-- EV-only storage (apc.keeps): no clean row may come from a non-EV record.
select 'vehicle' as what, v.key from {{ ref('vehicles') }} v
join {{ ref('stg_apc_events') }} e on e.raw_event_id = v.raw_event_id
where not coalesce({{ vv_is_ev('e.fuel') }}, false)
union all
select 'deal', d.key from {{ ref('deals') }} d
join {{ ref('stg_apc_events') }} e on e.raw_event_id = d.raw_event_id
where not (coalesce({{ vv_is_ev('e.fuel') }}, false) or coalesce({{ vv_is_ev('e.trade_fuel') }}, false))
