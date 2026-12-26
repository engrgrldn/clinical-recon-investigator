#!/usr/bin/env python3
"""CDISC-001: reconcile the REAL CDISC pilot study lab data, SDTM LB against its ADaM lab datasets.

Real data only. Nothing is simulated, injected or altered. The files are public CDISC pilot study data
(CDISCPILOT01) downloaded at a pinned commit and checked against pinned SHA-256 values. Read the CDISC terms
of use (printed by `fetch`, saved next to the data) before you publish anything built on them.

  recon-cdisc fetch --dest data/cdisc               download the pinned files and verify them
  recon-cdisc check --data-dir data/cdisc           run the checks, print the findings as JSON

Question answered: does every analysis record in ADLBC (chemistry) and ADLBH (haematology) trace back to the
SDTM LB record it came from, with the same standardised result and normal-range flag, and which SDTM lab
records have no analysis record?

What it never does
  - Writes to the source files, or to anything but the folder you name with --dest.
  - Prints or stores a lab result. Results are compared in memory. The output has counts, key names and labels.
  - Keeps the treatment columns (TRTP, TRTPN, TRTA, TRTAN). The XPT reader parses the whole file, the columns are
    dropped straight away and are never printed, stored or compared.
Needs pandas (pip install "clinical-recon[cdisc]").
"""
import argparse
import datetime as dt
import hashlib
import json
import shutil
import sys
import urllib.request
from pathlib import Path

TOOL_VERSION = "1.0.0"
CASE_ID = "CDISC-001"
SPEC_REF = "CDISC-001/1.0 (SDTM LB to ADaM ADLBC and ADLBH, keys USUBJID and LBSEQ)"
REPO = "cdisc-org/sdtm-adam-pilot-project"
COMMIT = "667511d4b183871d74392ba691c935c38d431d39"
BASE = "updated-pilot-submission-package/900172/m5/datasets/cdiscpilot01"
# role: (path in the repository, SHA-256 at the pinned commit)
FILES = {
    "sdtm_lb": (f"{BASE}/tabulations/sdtm/lb.xpt", "47394de7c6484bdf3d5b15c5fe580ca49125707475e6352d30afd5d75c2d7830"),
    "sdtm_dm": (f"{BASE}/tabulations/sdtm/dm.xpt", "7327baea97fd532d02385248da0c7240402e770099507e2c3a88e2ac706c02a6"),
    "adam_adlbc": (f"{BASE}/analysis/adam/datasets/adlbc.xpt", "b9f6b5106965b5e2e3b33062a18710b58ceecc0c8cf1e54271849653037998ea"),
    "adam_adlbh": (f"{BASE}/analysis/adam/datasets/adlbh.xpt", "de568850f5585266844abe6eb7ef0290ea130d90c3f023efcb9f13c2a586455b"),
    "adam_define": (f"{BASE}/analysis/adam/datasets/define.xml", "7e6d580e0839564f6f119c4ba7e15963d3cf7cd0c88e9f3d7da5ad396221b1cd"),
    "cdisc_terms": ("README.md", "11addb7d2bed754cc0440b546a097df864f184b37ecabf45a3e1516869896e5c"),
}
# SDTM category -> the ADaM dataset that should cover it (role)
PAIRS = [("CHEMISTRY", "adam_adlbc"), ("HEMATOLOGY", "adam_adlbh")]
LB_COLS = ["USUBJID", "LBSEQ", "LBCAT", "LBTESTCD", "VISITNUM", "VISIT", "LBSTRESN", "LBNRIND"]
ADAM_COLS = ["USUBJID", "LBSEQ", "PARAMCD", "AVISIT", "VISITNUM", "LBSTRESN", "LBNRIND"]
TREATMENT_COLS = ["TRTP", "TRTPN", "TRTA", "TRTAN"]
KEY_ADAM = ["USUBJID", "PARAMCD", "AVISIT", "LBSEQ"]  # DomainKeys in the ADaM define.xml
KEY_SRC = ["USUBJID", "LBSEQ"]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(dest, from_dir=None):
    """Download the pinned files into dest and verify them. Never overwrites a file that fails verification silently."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for role, (rel, pin) in FILES.items():
        target = dest / Path(rel).name
        if target.exists() and sha256_file(target) == pin:
            out.append((role, target.name, "already present, hash verified"))
            continue
        tmp = target.with_suffix(target.suffix + ".part")
        if from_dir:
            shutil.copyfile(Path(from_dir) / rel, tmp)
        else:
            url = f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{rel.replace(' ', '%20')}"
            with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:
                shutil.copyfileobj(r, f)
        if sha256_file(tmp) != pin:
            tmp.unlink()
            raise RuntimeError(f"{target.name}: SHA-256 differs from the pinned value. The file was discarded.")
        tmp.replace(target)
        out.append((role, target.name, "downloaded, hash verified"))
    return out


def _read(path, cols):
    import pandas as pd
    df = pd.read_sas(str(path), format="xport", encoding="utf-8")
    df = df.drop(columns=[c for c in TREATMENT_COLS if c in df.columns])
    df = df[cols].copy()
    for c in df.columns:
        if df[c].dtype == object or str(df[c].dtype).startswith("str"):
            df[c] = df[c].astype(str).str.strip()
    return df


def _same(a, b):
    """True where two numeric series are equal, treating a missing value on both sides as equal."""
    return (a == b) | (a.isna() & b.isna())


def _vc(series, top=None):
    s = series.value_counts().sort_index()
    return {str(k): int(v) for k, v in (s.items() if top is None else s.head(top).items())}


def _check(cid, title, status, counts=None, details=None):
    return {"id": cid, "title": title, "status": status, "counts": counts or {}, "details": details or {}}


def run_check(data_dir):
    """Run every check and return one envelope shaped like the SYN-001 engine output."""
    data_dir = Path(data_dir)
    evidence, ok = [], True
    for role, (rel, pin) in FILES.items():
        p = data_dir / Path(rel).name
        present = p.exists()
        sha = sha256_file(p) if present else None
        ok = ok and present and sha == pin
        evidence.append({"role": role, "file": p.name, "sha256": sha, "pinned_sha256": pin, "present": present})
    env = {"case_id": CASE_ID, "study": "CDISCPILOT01", "run_id": f"CDISCPILOT01@{COMMIT[:7]}", "spec_ref": SPEC_REF,
           "tool_version": TOOL_VERSION,
           "executed_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "qc_result": None, "rows_read": 0, "evidence_files": evidence,
           "notes": ["Real public data. Nothing simulated or altered. Results are compared in memory and never output.",
                     "Treatment columns are dropped on reading and never printed, stored or compared."]}
    mism = [e["file"] for e in evidence if e["sha256"] != e["pinned_sha256"]]
    env["checks"] = [_check("ID-02", "Evidence files match the pinned SHA-256 values", "PASS" if ok else "FAIL",
                            {"files": len(evidence), "mismatched_or_missing": len(mism)},
                            {"files": mism})]
    if not ok:
        env["overall_status"] = "COMPARISON_NOT_ESTABLISHED"
        return env

    lb = _read(data_dir / "lb.xpt", LB_COLS)
    dm = _read(data_dir / "dm.xpt", ["USUBJID"])
    adam = {role: _read(data_dir / f"{role.split('_')[1]}.xpt", ADAM_COLS) for _, role in PAIRS}
    env["rows_read"] = int(len(lb) + len(dm) + sum(len(d) for d in adam.values()))
    out = env["checks"]
    out.append(_check("BLIND-01", "Treatment columns are not used", "INFO",
                      {"treatment_columns_dropped": len(TREATMENT_COLS)},
                      {"note": "The ADaM files carry treatment columns. They were dropped on reading and never used."}))

    cats = _vc(lb["LBCAT"].replace("", "(blank)"))
    out.append(_check("CNT-01", "Record and subject counts", "INFO",
                      {"sdtm_lb_rows": len(lb), "sdtm_lb_subjects": int(lb["USUBJID"].nunique()),
                       **{f"{r}_rows": len(d) for r, d in adam.items()},
                       **{f"{r}_subjects": int(d["USUBJID"].nunique()) for r, d in adam.items()}},
                      {"sdtm_lb_rows_by_category": cats}))

    dup_src = int(lb.duplicated(KEY_SRC).sum())
    out.append(_check("DUP-01", "SDTM LB key (USUBJID, LBSEQ) is unique", "PASS" if dup_src == 0 else "FAIL",
                      {"duplicate_keys": dup_src}))
    dup_adam = {r: int(d.duplicated(KEY_ADAM).sum()) for r, d in adam.items()}
    out.append(_check("DUP-02", "ADaM key (USUBJID, PARAMCD, AVISIT, LBSEQ) is unique", "PASS" if not any(dup_adam.values()) else "FAIL",
                      dup_adam))

    trc1, trc2, struct, key_missing, pattern = {}, {}, {}, {}, {}
    for cat, role in PAIRS:
        d = adam[role]
        lbc = lb[lb["LBCAT"] == cat]
        m = d.merge(lb, on=KEY_SRC, how="left", suffixes=("_a", "_l"), indicator=True)
        orphan = int((m["_merge"] != "both").sum())
        both = m[m["_merge"] == "both"]
        trc1[role] = {"adam_rows": len(d), "traced_to_sdtm": int(len(both)), "orphans": orphan,
                      "traced_to_other_category": int((both["LBCAT"] != cat).sum())}
        base_param = both["PARAMCD"].str.lstrip("_")
        trc2[role] = {"compared": int(len(both)),
                      "result_differs": int((~_same(both["LBSTRESN_a"], both["LBSTRESN_l"])).sum()),
                      "range_flag_differs": int((both["LBNRIND_a"].fillna("") != both["LBNRIND_l"].fillna("")).sum()),
                      "visit_number_differs": int((both["VISITNUM_a"] != both["VISITNUM_l"]).sum()),
                      "test_code_differs": int((base_param != both["LBTESTCD"]).sum())}
        base = d[~d["PARAMCD"].str.startswith("_")]
        derived = d[d["PARAMCD"].str.startswith("_")]
        use = base.groupby(KEY_SRC).size()
        reused = base[base.duplicated(KEY_SRC, keep=False)]
        struct[role] = {"rows": len(d), "parameter_rows": len(base), "underscore_parameter_rows": len(derived),
                        "distinct_source_records": int(len(use)), "source_records_used_twice": int((use > 1).sum()),
                        "rows_for_reused_records": len(reused)}
        struct[role + "_reused_by_visit"] = _vc(reused["AVISIT"].str.strip())
        miss = lbc.merge(d[KEY_SRC].drop_duplicates(), on=KEY_SRC, how="left", indicator=True)
        miss = miss[miss["_merge"] == "left_only"]
        key_missing[role] = {"sdtm_records_in_category": len(lbc), "without_adam_record": len(miss)}
        pattern[role] = {"subjects": int(miss["USUBJID"].nunique()), "tests": int(miss["LBTESTCD"].nunique()),
                         "records_per_test_min": int(miss["LBTESTCD"].value_counts().min()) if len(miss) else 0,
                         "records_per_test_max": int(miss["LBTESTCD"].value_counts().max()) if len(miss) else 0,
                         "result_missing": int(miss["LBSTRESN"].isna().sum()),
                         "by_visit": _vc(miss["VISIT"]), "by_test": _vc(miss["LBTESTCD"])}
    out.append(_check("TRC-01", "Every ADaM record traces to an SDTM LB record in the right category",
                      "PASS" if all(v["orphans"] == 0 and v["traced_to_other_category"] == 0 for v in trc1.values()) else "FAIL",
                      {f"{r}_{k}": v for r, c in trc1.items() for k, v in c.items()}))
    out.append(_check("TRC-02", "Traced records agree on standardised result, range flag, visit number and test code",
                      "PASS" if all(not any(v for k, v in c.items() if k != "compared") for c in trc2.values()) else "FAIL",
                      {f"{r}_{k}": v for r, c in trc2.items() for k, v in c.items()}))
    flat = {f"{r}_{k}": v for r, c in struct.items() if isinstance(c, dict) and not r.endswith("_by_visit")
            for k, v in c.items()}
    out.append(_check("TRC-03", "How ADaM rows relate to SDTM records (structure, not a cause)", "INFO", flat,
                      {k: v for k, v in struct.items() if k.endswith("_reused_by_visit")}))
    total_missing = sum(v["without_adam_record"] for v in key_missing.values())
    out.append(_check("KEY-01", "SDTM lab records in a covered category with no ADaM record",
                      "PASS" if total_missing == 0 else "FAIL",
                      {f"{r}_{k}": v for r, c in key_missing.items() for k, v in c.items()}))
    out.append(_check("PRO-01", "Pattern of the SDTM records with no ADaM record", "INFO" if total_missing else "NOT_RUN",
                      {f"{r}_{k}": v for r, c in pattern.items() for k, v in c.items() if not isinstance(v, dict)},
                      {r + "_" + k: v for r, c in pattern.items() for k, v in c.items() if isinstance(v, dict)}))

    lb_sub, dm_sub = set(lb["USUBJID"]), set(dm["USUBJID"])
    adam_sub = set().union(*[set(d["USUBJID"]) for d in adam.values()])
    out.append(_check("POP-01", "Subject populations", "INFO",
                      {"dm_subjects": len(dm_sub), "lb_subjects": len(lb_sub), "adam_subjects": len(adam_sub),
                       "adam_not_in_lb": len(adam_sub - lb_sub), "lb_not_in_any_adam": len(lb_sub - adam_sub),
                       "lb_subjects_not_in_dm": len(lb_sub - dm_sub), "dm_subjects_without_lb": len(dm_sub - lb_sub)}))
    covered = {c for c, _ in PAIRS}
    unc = lb[~lb["LBCAT"].isin(covered)]
    out.append(_check("SCP-01", "SDTM lab records in categories with no ADaM lab dataset in scope", "INFO",
                      {"records": len(unc), "records_in_scope_categories": int(len(lb) - len(unc))},
                      {"by_category": _vc(unc["LBCAT"].replace("", "(blank)")),
                       "note": "ADLBHY is a Hy's law dataset with no LBSEQ, so it cannot be traced by key and is not used."}))
    env["overall_status"] = "COMPLETED"
    return env


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--dest", default="data/cdisc")
    f.add_argument("--from-dir", help="a local clone of the CDISC repository at the pinned commit, instead of downloading")
    c = sub.add_parser("check")
    c.add_argument("--data-dir", default="data/cdisc")
    c.add_argument("--case-dir", help="case folder, for example cases_real/CDISC-001. Needed with --audit")
    c.add_argument("--audit", action="store_true", help="also write a timestamped copy to <case-dir>/investigation/")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "fetch":
            for role, name, how in fetch(a.dest, a.from_dir):
                print(f"{role:<12} {name:<14} {how}")
            terms = Path(a.dest) / "README.md"
            print(f"\nCDISC terms of use are in {terms}. Read them. The data must not be modified, and any distribution needs attribution to CDISC.")
            print(f"Source: https://github.com/{REPO} at commit {COMMIT}")
            return 0
        env = run_check(a.data_dir)
        if a.audit:
            if not a.case_dir:
                raise RuntimeError("--audit needs --case-dir")
            folder = Path(a.case_dir) / "investigation"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"cdisc_check_{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
            env["audit_copy"] = path.as_posix()
            with open(path, "x", encoding="utf-8") as fh:
                json.dump(env, fh, indent=2)
        print(json.dumps(env, indent=2))
        return 0
    except (RuntimeError, OSError, ImportError, KeyError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
