-- Every used electric car in the published listing files is loaded or listed as a reject.
with expected(source, n) as (values ('autoscout24-2025-11', 4128), ('germany-used-cars-2023', 5967)),
kept as (select source, count(*) n from {{ source('ml', 'price_example') }} where active group by 1),
dropped as (select source, count(*) n from {{ source('ml', 'reject') }} group by 1)
select e.source from expected e join kept k using (source) left join dropped d using (source)
where k.n + coalesce(d.n, 0) <> e.n
