"""Locate runtime assets (dbt project, reference spec, engine script).

Works from a source checkout and from an installed wheel. Lookup order for each asset folder:
  1. $RECON_HOME/<name>
  2. ./<name>                       (running from the repository root)
  3. <repo root>/<name>             (source checkout, running from anywhere)
  4. <installed package>/<name>     (wheel: dbt_recon, reference and scripts are packaged here)
"""
import os
from pathlib import Path

PKG = Path(__file__).resolve().parent
SPEC_FILE = "recon_spec_SYN001_LB_v1.0.json"


def asset(name):
    candidates = []
    if os.environ.get("RECON_HOME"):
        candidates.append(Path(os.environ["RECON_HOME"]) / name)
    candidates += [Path.cwd() / name, PKG.parent / name, PKG / name]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(f"cannot find '{name}'. Set RECON_HOME to the repository folder. Tried: "
                            + ", ".join(str(c) for c in candidates))


def dbt_project_dir():
    return asset("dbt_recon")


def spec_path():
    return asset("reference") / SPEC_FILE


def engine_script():
    return asset("scripts") / "invoke_recon_check.py"
