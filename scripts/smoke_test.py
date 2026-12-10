#!/usr/bin/env python3
"""smoke_test.py - end-to-end self-check: model -> render -> verify -> export.

Runs the full pipeline on every bundled example and fails (exit 1) if any step
fails. This is the "does it still work after a change" gate for maintainers and
documents the exact call sequence used at runtime.

Usage:
  python smoke_test.py [--examples DIR] [--work DIR]
Exit: 0 = all examples pass; 1 = at least one step failed.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=300)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--examples", default=os.path.join(SKILL, "examples"))
    ap.add_argument("--work", default=None, help="scratch dir (default: temp)")
    args = ap.parse_args()

    work = args.work or os.path.join(os.getcwd(), "smoke_work")
    os.makedirs(work, exist_ok=True)

    models = []
    for root, _, files in os.walk(args.examples):
        for f in files:
            if f == "model.json":
                models.append(os.path.join(root, f))

    results = []
    for m in sorted(models):
        case = os.path.basename(os.path.dirname(m))
        wd = os.path.join(work, case)
        os.makedirs(wd, exist_ok=True)
        svg = os.path.join(wd, "figure.svg")
        steps = {}

        r = run([sys.executable, os.path.join(HERE, "model_check.py"), m])
        steps["model_check"] = r.returncode
        if r.returncode != 0:
            results.append({"case": case, "steps": steps, "status": "FAIL",
                            "error": r.stderr[-400:]})
            continue

        # --export produces PNG/PDF in the same run (chart models render PNG/PDF
        # natively via matplotlib; schematic models invoke the export chain).
        r = run([sys.executable, os.path.join(HERE, "make_schematic.py"),
                 m, "-o", svg, "--export"])
        steps["make_schematic"] = r.returncode
        if r.returncode != 0:
            results.append({"case": case, "steps": steps, "status": "FAIL",
                            "error": r.stderr[-400:]})
            continue

        vpath = os.path.join(wd, "verify.json")
        r = run([sys.executable, os.path.join(HERE, "verify_svg.py"),
                 m, svg, "--out", vpath])
        steps["verify"] = r.returncode
        if os.path.isfile(vpath):
            vrep = json.load(open(vpath, encoding="utf-8"))
            steps["verify_fails"] = vrep.get("fail_count", 0)

        png = os.path.splitext(svg)[0] + "_300dpi.png"
        pdf = os.path.splitext(svg)[0] + ".pdf"
        steps["png"] = 1 if os.path.isfile(png) else 0
        steps["pdf"] = 1 if os.path.isfile(pdf) else 0

        ok = (all(steps.get(k, 0) == 0 for k in
                  ("model_check", "make_schematic", "verify"))
              and steps.get("verify_fails", 0) == 0
              and steps.get("png") == 1 and steps.get("pdf") == 1)
        results.append({"case": case, "steps": steps,
                        "status": "OK" if ok else "FAIL"})

    failed = [r for r in results if r["status"] != "OK"]
    print(json.dumps({"smoke": "apparatus-technical-route", "cases": results,
                      "failed": len(failed)}, ensure_ascii=False, indent=2))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
