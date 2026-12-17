-- The published file has 2,742 BEV and 429 PHEV rows. Each is loaded or listed as a reject.
select count(*) from {{ source('ml', 'health_test') }} where source = 'zenodo-22643868' and active
having count(*) + (select count(*) from {{ source('ml', 'reject') }} where source = 'zenodo-22643868') <> 3171
