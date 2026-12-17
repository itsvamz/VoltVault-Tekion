-- A source row has one current value.
select source, source_ref from {{ source('ml', 'health_test') }} where active group by 1, 2 having count(*) > 1
union all
select source, source_ref from {{ source('ml', 'price_example') }} where active group by 1, 2 having count(*) > 1
