# Bulk connector: measured speed

All files are synthetic. Measured on 17 Dec 2026 on one Apple laptop (8 cores, 8 GB memory), with PostgreSQL 17.5 and MinIO in local Docker. **Nothing here was measured on Vercel, Neon or Backblaze B2**, where the network and a smaller machine will make it slower.

## One file of 1,000,000 rows

From the bucket to scored cars: download, every check, clean Parquet back to the bucket, upserts, ledger, scoring and the report. Fresh database each time.

| Run | Seconds | Rows a second | Peak memory |
| --- | --- | --- | --- |
| 1 | 27.0 | 37,010 | 260 MB |
| 2 | 17.6 | 56,754 | 269 MB |
| 3 | 18.8 | 53,107 | 308 MB |

Target: under 60 s. Met in all three. About two thirds of the time is the database and the scoring; the checks take about 4 s.

The file is a whole service history: 890,000 rows are petrol, diesel or hybrid cars and are skipped. 22,808 battery readings were found and 22,808 were stored.

A 50,000-row file took 2.8 s (one run).

## Ten files of 1,000,000 rows at once

Ten processes, two threads each, one database.

| Measure | Result |
| --- | --- |
| Total time | 78.7 s for 10,000,000 rows |
| Each file | 70.3 to 71.7 s |
| Peak memory, each | 134 to 156 MB |
| Runs finished | 10 of 10 |
| Readings expected, stored | 228,080, 228,080 |

Nothing was lost. The ten files hold the same rows under different dealer names, so each has its own cars in the database.

## The same file twice

A file that was already loaded is recognised by its SHA-256 and adds nothing. A different file that repeats old rows adds only the new readings.

## When to grow

| When | Do this | State |
| --- | --- | --- |
| A file over about 5,000,000 rows, or over 300 MB | Run the same loader in GitHub Actions or a bigger worker. It is plain Python and takes a file from the same bucket | Not built. The 5,000,000 figure is an estimate, not a measurement |
| Live events wait more than 5 minutes | Put Kafka in front of the event inbox | Redpanda was tested earlier, see `docs/scale.md` |

## Run it again

```
DATABASE_URL=<local PostgreSQL> .venv/bin/python -m scripts.synth.load_local data/synthetic/network_1m.csv.gz
DATABASE_URL=<local PostgreSQL> INGEST_THREADS=2 .venv/bin/python -m scripts.synth.load_local <ten files> --side-by-side
```

The script refuses a database that is not on this machine.
