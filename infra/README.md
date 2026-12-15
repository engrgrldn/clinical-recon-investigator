# Cloud deployment plan (not deployed)

Nothing in this repository has been deployed to a cloud. No cloud account was available, so this file
states the intended design and what would have to change. It is a plan, not a result.

## Target shape

| Concern | Local (built and tested) | Cloud (planned) |
|---|---|---|
| Warehouse | DuckDB file | Snowflake, BigQuery or Databricks SQL. dbt target changes in `dbt_recon/profiles.yml`; the adapter package changes in `requirements.txt` |
| Storage for transfer files and logs | `cases/` folder | Object storage (S3, GCS or ADLS), loaded by an ingest job |
| Orchestration | Airflow 3.1.5, `dags test` | Managed Airflow (MWAA, Cloud Composer) or a small self-hosted deployment |
| Secrets | none needed | The platform's secret store, referenced from Airflow connections. Never in the repository |
| CI | GitHub Actions on DuckDB | The same, plus a deploy job that runs `dbt build` against a dev schema |
| Alerts | `ops.alerts`, `logs/airflow_failures.jsonl` | The failure callback posts to Slack or e-mail |

## What would change in the code

1. `clinical_recon/ingest.py` writes with the DuckDB API. A warehouse port needs a loader per platform (stage the file, then `COPY` or `INSERT`), keeping the same rules: gate first, hash instead of value, replace a case's rows in one transaction.
2. `dbt_recon/tests/assert_no_result_values_stored.sql` reads `information_schema.columns`. Snowflake upper-cases identifiers, so the comparison needs adjusting.
3. `clinical_recon/parity.py` and `clinical_recon/monitor.py` open DuckDB directly and would read through the warehouse connection instead.
4. Row-level security and access to the raw schema would be set by the platform, not by this repository.

Databricks specifically: see [databricks.md](databricks.md) for the bundle and the Spark job (also not run).

## Steps once an account exists

1. Create a dev database and schemas `raw`, `staging`, `intermediate`, `marts`, `ops`.
2. Add a `dev` target to `dbt_recon/profiles.yml` with credentials from environment variables.
3. Run `dbt build --target dev` and compare `marts.fct_reconciliation` with the DuckDB result using `clinical_recon/parity.py` logic.
4. Deploy the DAG, set `RECON_HOME`, `RECON_PYTHON` and the warehouse variables, and trigger one run.
5. Add the failure notification and a cost note (warehouse size, auto-suspend, Airflow environment size).

## Cost

Everything above is sized for about 4,000 rows. The warehouse and the orchestrator should be set to the smallest tier with auto-suspend, and torn down after a demonstration.
