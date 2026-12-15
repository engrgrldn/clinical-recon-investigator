"""Airflow DAG: clinical lab reconciliation pipeline (synthetic study SYN-001).

    generate_synthetic_cases -> ingest -> dbt_build -> parity -> monitor

Each task runs one command of this repository through RECON_PYTHON (default: `python`), so
Airflow itself needs no dbt or DuckDB dependencies.

Environment
  RECON_HOME    repository root (default: the folder above dags/)
  RECON_PYTHON  interpreter that has duckdb and dbt-duckdb installed (default: python)
  RECON_DB      warehouse file (default: warehouse/recon.duckdb under RECON_HOME)

Retry policy: ingest is idempotent (it replaces a case's rows in one transaction), so it is
retried. dbt build, parity and monitor fail deterministically on bad data and are not retried.
Failures are appended to logs/airflow_failures.jsonl and the task fails visibly in the UI.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

HOME = Path(os.environ.get("RECON_HOME", Path(__file__).resolve().parents[1]))
PY = os.environ.get("RECON_PYTHON", "python")
DB = os.environ.get("RECON_DB", str(HOME / "warehouse" / "recon.duckdb"))
CASES = str(HOME / "cases")


def record_failure(context):
    """Append one JSON line per failed task. Replace with Slack, e-mail or PagerDuty in production."""
    ti = context["task_instance"]
    line = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "dag": ti.dag_id,
            "task": ti.task_id, "run_id": context.get("run_id"), "try": ti.try_number}
    log = HOME / "logs" / "airflow_failures.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


with DAG(
    dag_id="recon_pipeline",
    description="Ingest, model, cross-check and monitor lab-data reconciliation cases",
    schedule="@daily",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "data-engineering", "retries": 0, "on_failure_callback": record_failure},
    tags=["clinical", "synthetic", "dbt", "duckdb"],
) as dag:
    generate = BashOperator(
        task_id="generate_synthetic_cases",
        bash_command=f'cd "{HOME}" && "{PY}" scripts/new_synthetic_cases.py --out "{CASES}"',
        doc_md="Demo only. In production the transfer files and logs arrive from the source system.",
    )
    ingest = BashOperator(
        task_id="ingest",
        bash_command=f'cd "{HOME}" && "{PY}" -m clinical_recon.ingest --cases-dir "{CASES}" --db "{DB}"',
        retries=2, retry_delay=timedelta(seconds=30),
    )
    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=(f'cd "{HOME}" && "{PY}" -c "import sys; from dbt.cli.main import cli; sys.exit(cli())" '
                      f'build --project-dir dbt_recon --profiles-dir dbt_recon'),
        env={"RECON_DB": DB}, append_env=True,
    )
    parity = BashOperator(
        task_id="parity",
        bash_command=f'cd "{HOME}" && "{PY}" -m clinical_recon.parity --cases-dir "{CASES}" --db "{DB}"',
    )
    monitor = BashOperator(
        task_id="monitor",
        bash_command=f'cd "{HOME}" && "{PY}" -m clinical_recon.monitor --cases-dir "{CASES}" --db "{DB}"',
    )
    generate >> ingest >> dbt_build >> parity >> monitor

if __name__ == "__main__":
    dag.test()
