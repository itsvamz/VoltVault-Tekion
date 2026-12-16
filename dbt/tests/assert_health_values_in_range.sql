-- A battery health percentage is above 0 and at most 100 (charge level is never health).
select key, value from {{ ref('battery_readings') }} where value <= 0 or value > 100 or unit <> '%'
