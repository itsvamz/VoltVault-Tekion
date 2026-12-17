-- A current dataset never holds a synthetic row.
select x.name from {{ source('ml', 'dataset_current') }} x
join {{ source('ml', 'dataset_member') }} m on m.dataset_version = x.dataset_version
left join {{ source('ml', 'health_test') }} h on h.id = m.health_test
left join {{ source('ml', 'price_example') }} p on p.id = m.price_example
where coalesce(h.synthetic, p.synthetic)
