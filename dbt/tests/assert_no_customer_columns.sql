-- No customer contact column in any clean model (apc.PII_KEYS and PII_PREFIXES).
select table_name, column_name
from information_schema.columns
where table_schema = '{{ target.schema }}'
  and table_name in ('vehicles', 'service_visits', 'battery_readings', 'deals', 'odometer_events')
  and (lower(replace(column_name, '_', '')) in ('customer', 'customers', 'buyer', 'cobuyer', 'owner', 'contact', 'name', 'fullname',
       'firstname', 'lastname', 'phone', 'phonenumber', 'mobile', 'cell', 'email', 'emailaddress', 'address', 'address1', 'address2',
       'street', 'streetaddress', 'city', 'zip', 'zipcode', 'postalcode')
       or lower(column_name) like 'customer%' or lower(column_name) like 'buyer%' or lower(column_name) like 'cobuyer%' or lower(column_name) like 'owner%')
