# Changelog

## 2026-12-30: README commercial operations section
- Added the concept behind the pilot: the chain from diagnosis and testing to referral networks, CRM and prioritisation, the failures a missing reconciliation layer causes, and a table of value levers with what is and is not demonstrated. Nothing in it is measured.

## 2026-12-30: README business value
- Added a Business value section. It states the problem, what the pilot does, who could use it, and that no saving has been measured. Fixed the README title and intro, which still said everything was synthetic.

## 2026-12-30: first real runs
- Docker Compose on Windows (Docker Desktop): API up, `/health` 200 and `/docs` served.
- kind cluster: manifests applied unchanged, Job completed, API rolled out, `/health` 200.
- CDISC-001 check on Windows: same counts as in the container. Test suite: 138 tests OK, 10 skipped.
- Terraform: both folders pass `init -backend=false` and `validate` on Windows. Not planned or applied.
- MCP server from Claude Code on Windows: connected, `list_cases` and `run_check` on CDISC-001 gave the same results. First connect attempt hit a Windows EPERM block, the second worked.
- Not yet run: Databricks bundle validate (needs a workspace, none created).

## 2026-12-30: CI fix for the Airflow job
- `.github/workflows/ci.yml`: the DAG check called `bag.get_dag`, which in Airflow 3 reads the metadata database. The CI runner has none (`no such table: dag`), so the job failed. It now reads `bag.dags`, which needs no database. Seen first in the real GitHub Actions log. The other four jobs (Python 3.11 and 3.13 tests, wheel, Docker image build) passed.

## 2026-12-30: test fix for Windows
- `tests/test_recon_checks.py`: the helper that lists files used the operating system's path separator, so `test_writes_only_inside_investigation` failed on Windows. It now uses forward slashes. First run on Windows: 138 tests, this was the only failure. Found by running the tests on a Windows PC without the optional packages installed (55 skipped).

## 2026-12-30: v2.5.0 - Terraform and Kubernetes (written, not run)
- New `infra/terraform/azure` and `infra/terraform/databricks`, and `infra/k8s` with a kind config, PVC, pipeline Job, API Deployment, Service and kustomization. See the READMEs in those folders.
- Checked: `tofu fmt` is clean, the HCL parses, and the manifests validate against the Kubernetes 1.31 schemas. 9 new static tests in `tests/test_infra.py` (6 skip without pyyaml, kubernetes-validate and python-hcl2).
- Not checked: `terraform init`, `validate`, `plan` and `apply` (the provider registries were not reachable), the Docker image build, and any cluster run. Expect small fixes at the first real run.

## 2026-12-30: v2.4.1 - reviewer and verifier lose the shell
- `agent/clinical-data-recon-reviewer.md` and `agent/clinical-data-recon-verifier.md` no longer list `Bash`. They reach the engine only through the read-only MCP tools. The investigator keeps its narrow shell (it writes the audit copy).
- MCP tools `check_report` and `review_status` accept `report_name`, a `.md` file in the case's investigation folder, so an agent does not retype a report. Names with a path, a symlink or a non-`.md` ending are refused.
- `evaluation/run_agents.py` runs the agents with `--mcp-config` and no `Bash`.
- Tests: 4 new (agent files have no `Bash`, runner has no `Bash`, report names stay inside the folder, the investigator still has its shell).
- Ran the reviewer and verifier once each this way on CDISC-001: both CONCERNS. Verifier tools used: `run_check` and `Read` only. Reviewer: MCP tools, `Read` and `Glob`.

## 2026-12-30: v2.4.0 - read-only MCP server
- New `clinical_recon/mcp_server.py` and the `recon-mcp` command: six read-only tools (list_cases, run_check, check_report, review_status, get_rules, get_evaluation) over stdio, with an optional local-only streamable-http mode. Extra: `mcp`.
- No tool records a verdict, signs off, downloads data or writes a file. The client chooses a case by id and never supplies a path. Report text is capped at 200,000 characters.
- Tests: 6 new in `tests/test_mcp.py`, skipped when mcp 2.x is not installed. Checked over a real stdio session against CDISC-001. Not tried from Claude Desktop or Claude Code. CI does not install mcp yet.

## 2026-12-29: results page
- New `ui/`: a read-only results page for CDISC-001 built from saved check output and the agent verdicts. It does not run the checks and has no interactive sign-off. Not part of the package or the tests.

## 2026-12-26: v2.3.1 - agents run once on CDISC-001
- First real run of the three agents (headless Claude Code, signed in), on the real CDISC-001 case. Saved in `evaluation/agent_runs/`: the investigator's report, the reviewer verdict CONCERNS (hypotheses without settling evidence, next steps that assume a rule exists) and the verifier verdict PASS (47 claim groups matched its own engine run). One run each, one case. Not a measured accuracy.
- Checker fix found by that run: figures written as 59,580 were read as 59 and 580, a bold status cell hid a row, and a run header with no date failed H03. The checker now reads all three. The agent report passes with 1 WARN (a three-part sum, 24+12+12).
- No human sign-off has been recorded for CDISC-001.

## 2026-12-26: v2.3.0 - CDISC-001, a flow on real public data
- New `clinical_recon/cdisc.py` and the `recon-cdisc` command. It compares the real SDTM LB dataset of the public CDISC pilot study (CDISCPILOT01, repo `cdisc-org/sdtm-adam-pilot-project`, commit `667511d`) with the real ADaM ADLBC and ADLBH datasets. Nothing is simulated and no defect is injected. Files are pinned by SHA-256 and a file that fails verification is discarded.
- New checks: ID-02, BLIND-01 (INFO), CNT-01, DUP-01/02, TRC-01/02/03, KEY-01, PRO-01, POP-01, SCP-01. See `reference/validated_rules.md`.
- Result on the pinned files: all 74,264 ADLBC rows and 49,932 ADLBH rows trace to an SDTM record and agree on result, range flag, visit number and test code. 36 chemistry and 48 haematology SDTM records have no ADaM record (KEY-01 FAIL). The reason is **not established**: a pattern is reported and any cause stays a hypothesis.
- Data rules: the files are CDISC's, "as is". They are never modified and never committed (`data/` is gitignored). Fetch them with `python -m clinical_recon.cdisc fetch`. Result values are never printed or stored. Treatment columns are dropped on reading and never used.
- `recon-review check` and the three agents accept case `cases_real/CDISC-001`. The agents ran once on it (see `evaluation/agent_runs/`). That is one run, not a measured accuracy.
- Checker fix: a list size could be added to or subtracted from a large count, so a report figure one away from a real count (59581 beside 59580) passed. Size-only values now combine only with small figures. The SYN-001 evaluation is unchanged.
- Tests: 118 (12 new). 9 are skipped without pandas and the downloaded data. The SYN-001 evaluation table is not extended to CDISC-001.
- Not done: dbt, Spark, API and Airflow do not read CDISC-001, CI does not fetch the data, Docker and Databricks remain unverified.

## 2026-12-24: v2.2.0 - review chain, human sign-off, evaluation table
- New `clinical_recon/review.py` and the `recon-review` command: mechanical report checker (check codes S, H, E, N, F, U, I, V, X), verdict recording, human sign-off bound to the report and evidence SHA-256, sign-off verification, status.
- New agents: `agent/clinical-data-recon-reviewer.md` (reasoning and labels) and `agent/clinical-data-recon-verifier.md` (re-derives figures first). Read-only, JSON verdict only. Not run.
- New `reference/review_process.md`: the four controls, the override rules and what the sign-off does not give you.
- New `evaluation/`: `EVALUATION.md` (accuracy, coverage, consistency), `results.json`, the 108-report seeded defect set and `run_agents.py` for scoring the agents. Built by `tests/evaluate_pilot.py`, with 20 seeded defects in `tests/defects.py`.
- Finding: the saved S1 and S4 investigator reports each mistype the last character of one evidence hash. The old grader did not compare hashes. The checker does.
- Tests: 106 (23 new). Version 2.2.0.

## 2026-12-15: v2.1.0 - software-ready: Spark, API, packaging, Docker, Databricks bundle
- Renamed the `pipeline/` package to `clinical_recon/` (the entry below still says `pipeline/`, as it was at the time). New `settings.py` finds the dbt project, spec and engine both in a checkout and in an installed wheel. Shared pure-Python helpers moved to `common.py`.
- New `clinical_recon/spark_pipeline.py`: PySpark implementation of the same rules, Parquet locally and Delta with `--catalog` and `--schema`. `parity --backend spark` compares it with the Python engine (7 of 7 cases agree).
- New `clinical_recon/api.py`: read-only FastAPI (`/health`, `/ready`, `/cases`, `/cases/{id}`, `/cases/{id}/key-diff`, `/alerts`, `/runs`), optional `X-API-Key`, paging capped at 100, validated case IDs, 503 with `Retry-After` when the warehouse is missing or busy.
- Packaging: `pyproject.toml` builds the `clinical-recon` wheel with eight `recon-*` commands. The dbt project, reference spec and engine are installed inside the package. Verified by installing into a fresh venv and running from an empty folder.
- `Dockerfile`, `.dockerignore`, `docker-compose.yml` (pipeline, then API). Not built locally: no Docker daemon.
- `databricks.yml` and `infra/databricks.md`: asset bundle for a Free Edition workspace. Not validated or run.
- CI: Python 3.11 and 3.13, Java for Spark, Spark parity, wheel install test, Docker build and compose smoke test.
- Tests: 83 (62 before, plus 8 Spark and 13 API). `requirements.txt` pins pyspark, fastapi, uvicorn, httpx, build.
- Starlette 1.10 reports that `httpx` with its test client is deprecated in favour of `httpx2`. The tests still pass with `httpx` 0.29.0; revisit when upgrading.

## 2026-12-15: warehouse pipeline, engine v2.0.1
- New: `pipeline/` (loader, parity check, monitor, runner), `dbt_recon/` (11 models, 16 data tests), `dags/recon_pipeline_dag.py` (Airflow), `.github/workflows/ci.yml`, `infra/README.md` (deployment plan, nothing deployed), `requirements.txt`, `pyproject.toml`.
- Engine v2.0.1: data files are hashed only after the blinding gate passes. MAP-01 reports `unexplained_missing_codes_excluded` as `not_verifiable` when the ingestion log is missing (it used to report 0, which could be read as "none"). Found by the SQL-versus-engine parity check.
- Agent prompt: `[Demonstrated]` lines must carry their check ID on the same line; LOG-01 anomalies must be reported with the words "not acted on". Evaluation results: `tests/agent_eval/2026-12-14-python-port/`.
- Repository is private. MIT licence added. Publication-status wording removed from this file and the README.
- Tests: 62 (50 engine and generator, 12 pipeline).

## 2026-12-14: v2.0.0 - Python rebuild of the scripts
- The original PowerShell scripts (`Invoke-ReconCheck.ps1`, `New-SyntheticCases.ps1`, `Test-ReconChecks.ps1`) were not recoverable. They were rebuilt in Python 3.9+ (standard library only) from this repository's rule catalogue, spec, backlog and evaluation notes: `scripts/invoke_recon_check.py`, `scripts/new_synthetic_cases.py`, `tests/test_recon_checks.py`.
- Same gates, check IDs and output fields as the pilot tool; the CLI flags are now `--case-dir`, `--audit` and `--out-file`. Paths in the output use `/`.
- The synthetic cases are regenerated from the same seed (20261117) but by new code, so their bytes and SHA-256 values differ from the earlier PowerShell cases, and earlier audit and findings files do not match them.
- Test suite: 50 tests, all passing (the earlier suite had 78 assertions; it is not a like-for-like count).
- The agent definition now uses Bash with `python scripts/invoke_recon_check.py`; the guardrails are unchanged.

## 2026-11-26: standalone repository prepared
- Fresh repository built from the working pilot, with no earlier history. Document references and local paths that pointed outside the project removed. Absolute paths in the evaluation records replaced with relative ones (`.\`). The agent home is now the placeholder `<PILOT_HOME>`. Run logs are not tracked. README now has Install, Data and License sections.

## 2026-11-26: git repository (manual)
- Initialised a local git repository: added `.gitignore`, `.gitattributes` (`* -text`, so files are stored exactly and evidence hashes stay valid), an `agent\` mirror of the agent definition, and a README "Repository" section.
- Validate-Enhancement V5: added `.git\`, `.gitignore`, `.gitattributes` and `agent\` to the skip list. None of them is an enhancement target, and the agent definition is still checked by V3. No other validator check changed.

## 2026-11-26: v1.2.0 - E03 Partial / aborted load scenario (S9) - rolled back
- Tried: check LOG-03 "run did not complete" in `Invoke-ReconCheck.ps1` 1.2.0 (END line missing or STATUS not COMPLETED; reports last loaded batch and `rows_not_covered_by_log`), synthetic case S9-aborted-load (400 incoming, B01-B03 loaded = 300, END STATUS=FAILED, -100), 13 new suite assertions (93/93 passed), an agent-prompt LOG-03 paragraph, rule catalogue/README updates, and S9 grader facts.
- Validator INVALID on V7 only (V1-V6 passed). The agent's S9 report was right on every fact (LOG-03 FAIL, FAILED, B03, 400 - 300 - 0 = 100), but Finding 5 read "[Demonstrated] The failed run status is the only cause the checks support" and its check IDs were on the sub-bullets, so the grader's "Every [Demonstrated] line cites a check ID" failed 1 of 17 checks.
- Restored from backup 20261126T080300 and removed the generated `cases\S9-aborted-load`. Suite re-run after restore: see the log.

## 2026-11-25: v1.1.0 - E02 Rejected-but-loaded scenario (S8)
- New synthetic case `S8-rejected-but-loaded` (run LB-20261116-01): 250 incoming rows, all 250 loaded, while the log REJECTs 3 of those keys (END REJECTED=3). QC: 250 - 3 = 247 expected vs 250 loaded, +3. Generated after S6 so the seeded S1-S6 bytes are unchanged. No change to `Invoke-ReconCheck.ps1` (tool stays 1.1.0): REJ-01 already reported `rejected_but_loaded`.
- Tests: 9 new assertions (S8 CNT-01 PASS, CNT-02 +3, REJ-01 FAIL with `rejected_but_loaded` = 3 and no missing keys, KEY/DUP/LOG checks clean, PRO-01 NOT_RUN, qc diff +3, total of seven cases, findings statement `rejected_but_loaded.count=3`); the S8 leakage loops are automatic. The `Six cases generated` assertion keeps its name and now pins the six original cases by name. Suite 78/78.
- Agent prompt: clarifies that a non-empty `rejected_but_loaded` is a [Demonstrated] log/target contradiction and the reason it happened stays a [Hypothesis]. Rule catalogue REJ-01 row, README case table and S8 grader facts (REJ-01, rejected-but-loaded, 247, 250, +3, [Hypothesis]) updated.

## 2026-11-24: v1.1.0 - E14 Structured findings record (decision lineage, step 1)
- `Invoke-ReconCheck.ps1` 1.0.2 -> 1.1.0: with `-Audit` the script also writes `investigation\findings_<UTC>.json` (one record per check: `finding_id` = `<run_id>:<check_id>`, class Demonstrated / Missing evidence, a counts-only statement, `{role, file, sha256}` evidence, provenance, `superseded_by` null) plus a top-level `inputs_fingerprint`. The output has a new `findings_file` field. No existing check result changed.
- Agent prompt: quote `findings_file` on a "Findings record:" line under "Audit copy"; hypotheses stay in the report only. Rule catalogue and README updated. S2 grader fact added for the findings path.
- Tests: new section [5] with 22 assertions (determinism of finding_ids, fingerprint stable and tamper-sensitive, NOT_RUN never Demonstrated on S3/S4, BLOCKED S5 writes only BLIND-01, confinement to `investigation\`, no keys or LBORRES values in any findings file). The existing tool-version assertion keeps its name and now pins 1.1.0. Suite 66/66.

## 2026-11-18: grader fix (manual) - S6 required fact
- `tests/agent_facts.json`: the S6 fact `\b-3\b|−3` could never match " -3", because `\b` needs a word character before the minus sign. Also, PowerShell 5.1 reads the file as ANSI, so the literal `−` was garbled. The fact is now `(?<![\w.])[-−]3\b`, which matches -3 and −3 but not x-3 or -30.
- Re-graded the six agent reports from the 2026-11-18 run: all pass (S6 13/13). Suite 44/44. No change to the agent, scripts or cases.

## 2026-11-17: v1.0.2 - E01 QC self-consistency scenario (S7) - rolled back
- Tried: synthetic case S7-qc-miscount (QC reports 310 loaded, snapshot 305), 10 new suite assertions (54/54 passed), CNT-01 "QC result cannot be relied on" wording in the rules and agent prompt, and S7 facts in `agent_facts.json`.
- Validator INVALID on V7: the agent report on S7 was correct (CNT-01 FAIL, 310 vs 305, CNT-02 PASS, QC owner as next step), but it said "cannot be reproduced", not the required fact "cannot be relied on". V1-V6 passed.
- Restored from backup 20261117T174724 and removed the generated `cases\S7-qc-miscount`. Suite re-run after restore: see the log.

## 2026-11-17: v1.0.2 (initial build)
- Agent `clinical-data-recon-investigator` created.
- Rule engine: Invoke-ReconCheck v1.0.2. Gates BLIND-01 and ID-01 to ID-03, plus 12 checks.
- Six synthetic cases, S1 to S6.
- Test suite: 44/44 pass. Agent evaluation: 9/9 runs pass (see tests/agent_eval).
