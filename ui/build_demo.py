"""Build ui/recon-demo.html: a one-file, read-only page that shows saved CDISC-001 results.

It embeds counts, keys, labels and the three agent verdicts only. No lab values, no treatment columns, no data files.
Usage: python ui/build_demo.py --check-json check.json   (output of: python -m clinical_recon.cdisc check)
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "evaluation" / "agent_runs"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-json", required=True)
    ap.add_argument("--out", default=str(ROOT / "ui" / "recon-demo.html"))
    a = ap.parse_args(argv)
    env = json.loads(Path(a.check_json).read_text(encoding="utf-8"))
    data = {
        "case_id": env["case_id"], "study": env["study"], "run_id": env["run_id"], "tool_version": env["tool_version"],
        "executed_utc": env["executed_utc"], "overall_status": env["overall_status"], "rows_read": env["rows_read"],
        "evidence_files": [{"role": e["role"], "file": e["file"], "sha256": e["sha256"]} for e in env["evidence_files"]],
        "checks": [{k: c[k] for k in ("id", "title", "status", "counts", "details")} for c in env["checks"]],
        "reviewer": json.loads((RUNS / "CDISC-001__reviewer.json").read_text(encoding="utf-8")),
        "verifier": json.loads((RUNS / "CDISC-001__verifier.json").read_text(encoding="utf-8")),
    }
    text = json.dumps(data, indent=1)
    if re.search(r"TRT[PA]|PLACEBO|XANOMELINE|mg/dL|mmol", text):
        raise SystemExit("refusing to embed: treatment or result-value text found")
    tpl = (ROOT / "ui" / "recon-demo.template.html").read_text(encoding="utf-8")
    Path(a.out).write_text(tpl.replace("__DATA__", text), encoding="utf-8")
    print(a.out)


if __name__ == "__main__":
    main()
