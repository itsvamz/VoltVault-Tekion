-- The stated age and the registration year describe the same car, within a year and a half.
select id from {{ source('ml', 'health_test') }}
where active and registration_year is not null and age_years is not null
  and abs(extract(year from test_date) + (extract(doy from test_date) / 366.0) - age_years - (registration_year + 0.5)) > 1.5
