-- A VIN is 17 characters without I, O or Q. Keys are hashes or row numbers.
select id from {{ source('ml', 'health_test') }}
where concat_ws(' ', car_key, source_ref, extra::text) ~ '\m(?=[A-HJ-NPR-Z0-9]*[0-9])(?=[A-HJ-NPR-Z0-9]*[A-Z])[A-HJ-NPR-Z0-9]{17}\M'
union all
select id from {{ source('ml', 'price_example') }}
where concat_ws(' ', car_key, source_ref, extra::text) ~ '\m(?=[A-HJ-NPR-Z0-9]*[0-9])(?=[A-HJ-NPR-Z0-9]*[A-Z])[A-HJ-NPR-Z0-9]{17}\M'
