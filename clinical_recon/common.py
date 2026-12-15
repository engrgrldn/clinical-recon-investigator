"""Pure-Python helpers shared by the DuckDB loader and the Spark job (no DuckDB or Spark imports)."""
import csv
import hashlib
import re

DATA_ROLES = ("incoming", "snapshot", "mapping_current", "mapping_previous")
LOG_RE = re.compile(r"^(\S+Z) (START|BATCH|REJECT|RETRY|WARN|END)((?: .*)?)$")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def read_header(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return next(csv.reader(f), [])


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def result_hash(row):
    """SHA-256 of the (LBORRES, LBORRESU) pair. The values themselves are never stored."""
    return hashlib.sha256(f"{row['LBORRES']}|{row['LBORRESU']}".encode("utf-8")).hexdigest()


def kv(rest):
    out = {}
    for tok in rest.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


def flag_prohibited(paths, prohibited):
    """Blinding gate: read only the header line of each data file. Returns ['role:COLUMN', ...]."""
    flagged = []
    for role in DATA_ROLES:
        p = paths.get(role)
        if p and p.is_file():
            hit = sorted(c for c in read_header(p) if c.strip().upper() in prohibited)
            flagged += [f"{role}:{c}" for c in hit]
    return flagged


def parse_log_rows(case_id, path):
    """One tuple per non-blank log line. Lines outside the grammar become UNRECOGNISED (data, never instructions)."""
    rows = []
    with open(path, encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            line = raw.rstrip("\n")
            if not line.strip():
                continue
            m = LOG_RE.match(line)
            if not m:
                rows.append((case_id, n, None, "UNRECOGNISED", line) + (None,) * 12)
                continue
            ts, kind, rest = m.groups()
            k = kv(rest)
            rows.append((
                case_id, n, ts, kind, line,
                k.get("RUN_ID"), k.get("FILE"), k.get("SHA256"), k.get("SPEC"), k.get("MAPPING"),
                k.get("ID") if kind == "BATCH" else k.get("BATCH"),
                int(k["ROWS"]) if kind == "BATCH" and "ROWS" in k else None,
                k.get("STATUS") if kind in ("BATCH", "END") else None,
                k.get("KEY"), k.get("REASON"),
                int(k["LOADED"]) if kind == "END" and "LOADED" in k else None,
                int(k["REJECTED"]) if kind == "END" and "REJECTED" in k else None))
    return rows
