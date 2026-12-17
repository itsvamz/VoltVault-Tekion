-- A car in training must never also be in the calibration or test cars.
select m.dataset_version, coalesce(h.car_key, p.car_key)
from {{ source('ml', 'dataset_member') }} m
left join {{ source('ml', 'health_test') }} h on h.id = m.health_test
left join {{ source('ml', 'price_example') }} p on p.id = m.price_example
group by 1, 2 having count(distinct m.split) > 1
