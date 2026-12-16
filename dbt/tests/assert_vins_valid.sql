-- Every stored VIN is upper-case, 11 to 17 characters, without I, O or Q (apc._vin).
select key, vin from {{ ref('vehicles') }} where vin !~ '^[A-HJ-NPR-Z0-9]{11,17}$'
union all select key, vin from {{ ref('deals') }} where vin !~ '^[A-HJ-NPR-Z0-9]{11,17}$'
union all select key, trade_vin from {{ ref('deals') }} where trade_vin is not null and trade_vin !~ '^[A-HJ-NPR-Z0-9]{11,17}$'
