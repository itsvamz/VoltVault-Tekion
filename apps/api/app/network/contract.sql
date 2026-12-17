-- The data contract, run by DuckDB in this order (docs/finals/SCHEMA.md lists the rules).
-- In:  src (every column as text, row_number), variables today, uploader, noise_*.
-- Out: ev (all electric rows, with fixes), bad (rejected rows), dup (repeat copies),
--      clean_ro and clean_reading.
-- Each statement ends with a line holding only "--;".

CREATE OR REPLACE MACRO noise(s) AS CASE s WHEN 'lab_test' THEN getvariable('noise_lab') WHEN 'scan_tool' THEN getvariable('noise_scan') ELSE getvariable('noise_dash') END;
--;
CREATE OR REPLACE TABLE ev AS
SELECT row_number,
  nullif(trim(dealer_id), '') AS dealer_id, nullif(trim(ro_id), '') AS ro_id, upper(nullif(trim(vin), '')) AS vin,
  nullif(trim(open_date), '') AS open_text, try_cast(nullif(trim(open_date), '') AS DATE) AS open_date,
  nullif(trim(close_date), '') AS close_text, try_cast(nullif(trim(close_date), '') AS DATE) AS close_date,
  nullif(trim(odometer), '') AS odometer_text, try_cast(nullif(trim(odometer), '') AS DOUBLE) AS odometer_raw,
  upper(coalesce(trim(odometer_unit), '')) AS unit, op_codes,
  nullif(trim(make), '') AS make, nullif(trim(model), '') AS model,
  try_cast(model_year AS INTEGER) AS model_year, try_cast(pack_kwh AS DOUBLE) AS pack_kwh,
  try_cast(nullif(trim(in_service), '') AS DATE) AS in_service,
  nullif(trim(tested_at), '') AS tested_text, try_cast(nullif(trim(tested_at), '') AS TIMESTAMP) AS tested_at,
  CASE upper(coalesce(trim(test_type), '')) WHEN 'LAB' THEN 'lab_test' WHEN 'SCAN_TOOL' THEN 'scan_tool' WHEN 'DASHBOARD' THEN 'dashboard' END AS source,
  nullif(trim(tool), '') AS tool, nullif(trim(label), '') AS label,
  nullif(trim(health), '') AS health_text, try_cast(nullif(trim(health), '') AS DOUBLE) AS health,
  NULL::DOUBLE AS miles, FALSE AS unit_fixed, FALSE AS reading_repeat
FROM src WHERE upper(trim(fuel_type)) = 'ELECTRIC';
--;
CREATE OR REPLACE TABLE bad (row_number BIGINT PRIMARY KEY, reason VARCHAR, detail VARCHAR);
--;
CREATE OR REPLACE TABLE dup (row_number BIGINT PRIMARY KEY, reason VARCHAR);
--;
CREATE OR REPLACE VIEW good AS
SELECT * FROM ev WHERE row_number NOT IN (SELECT row_number FROM bad) AND row_number NOT IN (SELECT row_number FROM dup);
--;
-- 1. Required fields, types, ranges and dates.
INSERT INTO bad
SELECT row_number, reason, detail FROM (
  SELECT row_number, CASE
    WHEN dealer_id IS NULL OR ro_id IS NULL OR vin IS NULL OR close_text IS NULL OR odometer_text IS NULL THEN 'missing_field'
    WHEN dealer_id <> getvariable('uploader') AND NOT starts_with(dealer_id, 'synth-') THEN 'wrong_dealer'
    WHEN NOT regexp_full_match(vin, '[A-HJ-NPR-Z0-9]{17}') THEN 'bad_vin'
    WHEN close_date IS NULL OR (open_text IS NOT NULL AND open_date IS NULL) OR odometer_raw IS NULL OR NOT isfinite(odometer_raw) OR unit NOT IN ('MI', 'KM', '')
      OR (health_text IS NOT NULL AND (health IS NULL OR NOT isfinite(health) OR source IS NULL OR tested_at IS NULL)) THEN 'bad_type'
    WHEN greatest(close_date, coalesce(open_date, close_date), coalesce(tested_at::DATE, close_date)) > getvariable('today') THEN 'future_date'
    WHEN open_date > close_date THEN 'date_order'
    WHEN odometer_raw < 0 OR odometer_raw > 1000000 THEN 'odometer_range'
    WHEN health IS NOT NULL AND regexp_matches(upper(coalesce(label, '')), '\b(SOC|CHARGE)\b') THEN 'charge_not_health'
    END AS reason,
    CASE
      WHEN dealer_id IS NULL THEN 'dealer is blank' WHEN ro_id IS NULL THEN 'repair order is blank' WHEN vin IS NULL THEN 'VIN is blank'
      WHEN close_text IS NULL THEN 'close date is blank' WHEN odometer_text IS NULL THEN 'odometer is blank'
      WHEN label IS NOT NULL AND regexp_matches(upper(label), '\b(SOC|CHARGE)\b') THEN 'the tool calls this value ' || label
      ELSE 'VIN ' || vin || ', closed ' || close_text || ', odometer ' || odometer_text END AS detail
  FROM ev)
WHERE reason IS NOT NULL;
--;
-- 2. The same repair order twice, then the same reading twice (the repair order stays).
INSERT INTO dup
SELECT row_number, 'duplicate_ro' FROM (SELECT row_number, row_number() OVER (PARTITION BY dealer_id, ro_id ORDER BY row_number) AS copy FROM good) WHERE copy > 1;
--;
UPDATE ev SET reading_repeat = TRUE WHERE row_number IN (
  SELECT row_number FROM (SELECT row_number, row_number() OVER (PARTITION BY vin, tested_at, source ORDER BY row_number) AS copy FROM good WHERE health IS NOT NULL) WHERE copy > 1);
--;
-- 3. Charge percent in the health field: one car's values climb within a day, as while charging.
INSERT INTO bad
SELECT g.row_number, 'charge_not_health', 'values climb from ' || d.low || ' to ' || d.high || ' within one day'
FROM good g JOIN (
  SELECT vin, tested_at::DATE AS day, min(health) AS low, max(health) AS high
  FROM good WHERE health IS NOT NULL GROUP BY ALL
  HAVING count(*) > 1 AND arg_max(health, tested_at) - arg_min(health, tested_at) > 5) d ON g.vin = d.vin AND g.tested_at::DATE = d.day
WHERE g.health IS NOT NULL;
--;
INSERT INTO bad SELECT row_number, 'health_range', 'health ' || health || '%' FROM good WHERE health IS NOT NULL AND NOT health BETWEEN 40 AND 105;
--;
-- 4. A dealer whose file is mostly junk is not trusted at all. Before the checks that compare
--    rows of one car, so junk cannot make another dealer's rows look wrong.
INSERT INTO bad
SELECT g.row_number, 'untrusted_dealer', 'most rows of ' || g.dealer_id || ' failed'
FROM good g WHERE g.dealer_id IN (
  SELECT e.dealer_id FROM ev e LEFT JOIN bad b USING (row_number) WHERE e.dealer_id IS NOT NULL
  GROUP BY 1 HAVING count(*) >= 20 AND count(b.row_number) >= 0.5 * count(*));
--;
-- 5. Miles. A blank unit is settled per dealer, from the spread of yearly distance: the unit that
--    puts the dealer's cars closest to every other dealer's.
UPDATE ev SET miles = CASE unit WHEN 'KM' THEN odometer_raw / 1.609344 ELSE odometer_raw END;
--;
CREATE OR REPLACE TABLE pace AS
SELECT dealer_id, unit = '' AS blank, median(miles * 365.25 / date_diff('day', in_service, close_date)) AS yearly
FROM good WHERE date_diff('day', in_service, close_date) > 180 GROUP BY ALL;
--;
UPDATE ev SET miles = odometer_raw / 1.609344, unit_fixed = TRUE WHERE unit = '' AND dealer_id IN (
  SELECT dealer_id FROM pace, (SELECT median(yearly) AS known FROM pace WHERE NOT blank)
  WHERE blank AND known IS NOT NULL AND abs(ln(yearly / 1.609344 / known)) < abs(ln(yearly / known)));
--;
-- 6. One odometer sent in km as miles: 1.61 times where the car's other visits say it should be.
CREATE OR REPLACE TABLE fixes AS
WITH v AS (
  SELECT row_number, unit, miles, miles / 1.609344 AS conv, close_date AS d, in_service,
    lag(miles) OVER car AS m1, lag(close_date) OVER car AS d1, lag(miles, 2) OVER car AS m2, lag(close_date, 2) OVER car AS d2,
    lead(miles) OVER car AS nm, lead(close_date) OVER car AS nd
  FROM good WINDOW car AS (PARTITION BY vin ORDER BY close_date, row_number)
), w AS ( -- when the visit before went down, it is the suspect, so measure from the one before that
  SELECT *, CASE WHEN m2 > m1 THEN m2 ELSE m1 END AS pm, CASE WHEN m2 > m1 THEN d2 ELSE d1 END AS pd,
    CASE WHEN m2 > m1 THEN NULL ELSE m2 END AS pm2, CASE WHEN m2 > m1 THEN NULL ELSE d2 END AS pd2 FROM v
), e AS (
  SELECT *, CASE
      WHEN pm IS NOT NULL AND nm >= pm THEN pm + (nm - pm) * date_diff('day', pd, d) / greatest(1, date_diff('day', pd, nd))
      WHEN pm IS NOT NULL THEN pm + date_diff('day', pd, d) * (CASE WHEN pm > pm2 AND pd > pd2 THEN (pm - pm2) / date_diff('day', pd2, pd) ELSE pm / greatest(90, date_diff('day', in_service, pd)) END)
      WHEN nm IS NOT NULL THEN nm * greatest(1, date_diff('day', in_service, d)) / greatest(1, date_diff('day', in_service, nd))
    END AS expected
  FROM w)
SELECT row_number, conv FROM e
WHERE unit = 'MI' AND expected > 0
  AND (pm IS NULL OR conv >= pm * 0.995) AND (nm IS NULL OR conv <= nm * 1.005 OR nm < pm)
  AND miles > expected * 1.2 AND abs(conv - expected) < 0.35 * abs(miles - expected);
--;
UPDATE ev SET miles = fixes.conv, unit_fixed = TRUE FROM fixes WHERE ev.row_number = fixes.row_number;
--;
-- 7. Mileage never goes down for a VIN. Of a car's visits that disagree, hold the one that
--    disagrees with the most others. When two disagree only with each other, hold the later one.
--    Run until no car disagrees (ingest.run_contract).
INSERT INTO bad
WITH g AS (SELECT row_number, vin, miles AS m, close_date AS d FROM good),
pairs AS ( -- a is the earlier visit and shows more miles than b
  SELECT a.vin, a.row_number AS arow, b.row_number AS brow, a.m AS am, b.m AS bm
  FROM g a JOIN g b ON a.vin = b.vin AND (a.d, a.row_number) < (b.d, b.row_number) AND a.m > b.m + 2),
sides AS (SELECT vin, arow AS row_number, FALSE AS later, am, bm FROM pairs UNION ALL SELECT vin, brow, TRUE, am, bm FROM pairs),
votes AS (SELECT vin, row_number, count(*) AS n, bool_or(later) AS later, max(am) AS high, min(bm) AS low FROM sides GROUP BY ALL)
SELECT DISTINCT ON (vin) row_number, 'odometer_drop', 'went from ' || round(high) || ' to ' || round(low) || ' miles'
FROM votes ORDER BY vin, n DESC, later DESC, row_number DESC;
--;
-- 8. Health cannot rise by more than the two readings' noise allows. Blame the value further
--    from a car of that age (100 less 1.64 points a year, the Zenodo cars' average).
INSERT INTO bad
WITH w AS (
  SELECT row_number, health AS h, source, abs(health - (100 - 1.64 * date_diff('day', in_service, close_date) / 365.25)) AS off,
    lag(row_number) OVER car AS prow, lag(health) OVER car AS ph, lag(source) OVER car AS ps,
    lag(abs(health - (100 - 1.64 * date_diff('day', in_service, close_date) / 365.25))) OVER car AS poff
  FROM good WHERE health IS NOT NULL AND NOT reading_repeat WINDOW car AS (PARTITION BY vin ORDER BY tested_at, row_number))
SELECT DISTINCT ON (blamed) blamed, 'health_jump', 'health rose from ' || ph || '% to ' || h || '%'
FROM (SELECT *, CASE WHEN poff > off THEN prow ELSE row_number END AS blamed FROM w WHERE h - ph > 3 * sqrt(noise(source) ^ 2 + noise(ps) ^ 2));
--;
CREATE OR REPLACE TABLE clean_ro AS
SELECT row_number, dealer_id, ro_id, vin, open_date, close_date, round(miles, 1) AS odometer, 'MI' AS odometer_unit, op_codes,
  health IS NOT NULL AS has_battery_check, 'bulk_export' AS source, make, model, model_year, pack_kwh, in_service, unit_fixed
FROM good;
--;
CREATE OR REPLACE TABLE clean_reading AS
SELECT row_number, dealer_id, ro_id, vin, tested_at AS measured_at, least(health, 100) AS health_pct, source, label AS method, tool,
  CASE source WHEN 'lab_test' THEN 'A' WHEN 'scan_tool' THEN 'B' ELSE 'C' END AS evidence_grade
FROM good WHERE health IS NOT NULL AND NOT reading_repeat;
--;
