-- Every dealer row says whose records made it, or it could not be deleted on withdrawal.
select h.id from {{ source('ml', 'health_test') }} h join {{ source('ml', 'source') }} s on s.id = h.source
where s.allowed_use = 'agreement' and coalesce(jsonb_array_length(h.extra -> 'dealers'), 0) = 0
union all
select p.id from {{ source('ml', 'price_example') }} p join {{ source('ml', 'source') }} s on s.id = p.source
where s.allowed_use = 'agreement' and coalesce(jsonb_array_length(p.extra -> 'dealers'), 0) = 0
