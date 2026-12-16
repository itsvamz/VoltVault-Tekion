-- Every row from an open source points to a stored original.
select h.id from {{ source('ml', 'health_test') }} h join {{ source('ml', 'source') }} s on s.id = h.source
where s.allowed_use = 'train' and not h.synthetic and h.raw_object is null
