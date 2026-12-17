{# Mirrors of apc.py's small parsers. Each returns NULL where the Python returns None. #}

{% macro vv_number(expr) -%}
  (case
     when {{ expr }} is null or {{ expr }} = '' then null
     when nullif(regexp_replace({{ expr }}, '[^0-9.\-]', '', 'g'), '') ~ '^-?[0-9]*\.?[0-9]+$'
       then regexp_replace({{ expr }}, '[^0-9.\-]', '', 'g')::double precision
   end)
{%- endmacro %}

{% macro vv_date(expr) -%}
  (case
     when {{ expr }} ~ '^\d{4}-\d{2}-\d{2}' then left({{ expr }}, 10)
     when {{ expr }} ~ '^\d{1,2}/\d{1,2}/\d{4}'
       then to_char(make_date(split_part({{ expr }}, '/', 3)::int, split_part({{ expr }}, '/', 1)::int,
                              split_part(split_part({{ expr }}, '/', 2), ' ', 1)::int), 'YYYY-MM-DD')
   end)
{%- endmacro %}

{# apc._timestamp: ISO-8601 in UTC as Python's isoformat() writes it. #}
{% macro vv_timestamp(expr) -%}
  (case when {{ expr }} is not null and {{ expr }} <> '' then
     case when extract(microseconds from ({{ expr }})::timestamptz)::bigint % 1000000 = 0
       then to_char(({{ expr }})::timestamptz at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS') || '+00:00'
       else to_char(({{ expr }})::timestamptz at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US') || '+00:00'
     end
   end)
{%- endmacro %}

{# apc._vin: upper-case, trimmed, 11 to 17 characters without I, O or Q. NULL if invalid. #}
{% macro vv_vin(expr) -%}
  (case when upper(trim({{ expr }})) ~ '^[A-HJ-NPR-Z0-9]{11,17}$' then upper(trim({{ expr }})) end)
{%- endmacro %}

{# apc._km: odometer {value, unit} to km, rounded to 0.1 (Python rounds half to even). #}
{% macro vv_km(obj) -%}
  (case
     when upper(coalesce({{ obj }} ->> 'unit', '')) in ('MI', 'MILES')
       then round(({{ vv_number(obj ~ " ->> 'value'") }} * 1.609344)::numeric, 1)::double precision
     when upper(coalesce({{ obj }} ->> 'unit', '')) in ('KM', 'KILOMETERS')
       then round(({{ vv_number(obj ~ " ->> 'value'") }})::numeric, 1)::double precision
   end)
{%- endmacro %}

{% macro vv_is_ev(fuel) -%}
  (upper({{ fuel }}) in ('ELECTRIC', 'BEV', 'EV', 'BATTERY_ELECTRIC'))
{%- endmacro %}

{# measurement.is_pack_replacement over the repair order's operations: 1 or 0. #}
{% macro vv_pack_replaced(data) -%}
  (case when exists (
     select 1 from jsonb_array_elements(coalesce({{ data }} -> 'operations', '[]'::jsonb)) as op
     where trim(regexp_replace(lower(coalesce(op ->> 'description', '')), '[^a-z0-9]+', ' ', 'g'))
       ~ '^((replaced?|swap|swapped|exchanged?)( the)? (high voltage|hv|traction|drive|ev) battery( pack)?|(high voltage|hv|traction|drive|ev) battery( pack)? (replacement|replaced|swap|swapped|exchanged?))$'
   ) then 1 else 0 end)
{%- endmacro %}
