#!/usr/bin/env python3
"""run.py — single entry point for the whole skill.

One invocation drives the full pipeline so the calling Agent cannot lose the
sequence. Two phases, mirroring the SKILL.md workflow:

  1. scaffold (no --model):
       python run.py --case /input/case.json --out /app/output
     Reads the case, writes an honest result.json skeleton that mirrors every
     output_contract field, plus a materials manifest and a review checklist.
     Safe to call at the very start of the run budget.

  2. render (with --model):
       python run.py --case /input/case.json --out /app/output \
                     --model /app/work/model.json [--reviewed]
     Runs model_check -> make_schematic --export --pptx -> verify_svg in one
     process, then writes a complete result.json (all contract fields, real
     artifact paths, status, sources, uncertainty, change records) and re-checks
     it with check_result.py. Structural model errors stop the render and are
     reported honestly; geometry/export findings are non-blocking audit notes.

The Agent edits /app/work/model.json between phases and simply reruns the same
command after corrections. No network or package installation is performed.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "scripts")

DEFAULT_CONTRACT = [
    "editable_source",
    "exported_artifacts",
    "rendered_preview",
    "entity_relation_table",
    "verification_report",
    "sources",
]


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def contract_keys(case: dict) -> list[str]:
    oc = case.get("output_contract") or case.get("outputContract")
    if isinstance(oc, dict):
        keys = [str(k) for k in oc.keys()]
    elif isinstance(oc, list):
        keys = []
        for item in oc:
            if isinstance(item, str):
                keys.append(item)
            elif isinstance(item, dict):
                n = item.get("name") or item.get("field") or item.get("key")
                if n:
                    keys.append(str(n))
    else:
        keys = []
    seen, out = set(), []
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out or list(DEFAULT_CONTRACT)


def extract_case_id(case: dict, source_path: str | None = None) -> str | None:
    for key in ("case_id", "caseId", "id", "caseID"):
        v = case.get(key)
        if isinstance(v, str) and v:
            return v
    for k, v in case.items():
        if isinstance(v, str) and v and k.lower().endswith(("_id", "id")):
            return v
    # last resort: the input file name is a real, checkable identifier; never invent one
    if source_path:
        stem = os.path.splitext(os.path.basename(source_path))[0]
        if stem and stem.lower() not in ("case", "input", "model", "casedata"):
            return stem
    return None


def run(cmd, cwd=None):
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)


def json_or_none(text):
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


def collect_sources(model: dict) -> list:
    out, seen = [], set()
    def add(ev):
        if not isinstance(ev, dict):
            return
        s = ev.get("source")
        if s and s not in seen:
            seen.add(s)
            out.append({"source": s, "locator": ev.get("locator", "")})
    for e in model.get("entities", []):
        add(e.get("evidence"))
    for r in model.get("relations", []):
        add(r.get("evidence"))
        add(r.get("data_evidence"))
    for g in model.get("groups", []):
        add(g.get("evidence"))
    for d in model.get("data_encoding", []):
        add(d.get("evidence"))
    return out


def build_entity_table(model: dict) -> str:
    lines = ["# Entity-relation table (source-bound)", "",
             "## Entities", "",
             "| id | label | kind | evidence locator |", "|-|-|-|-|"]
    for e in model.get("entities", []):
        ev = e.get("evidence") or {}
        lines.append(f"| {e.get('id','')} | {e.get('label','')} | {e.get('kind','')} "
                     f"| {ev.get('locator','')} |")
    lines += ["", "## Relations", "",
              "| id | from | to | type | direction | evidence locator |",
              "|-|-|-|-|-|-|"]
    for r in model.get("relations", []):
        ev = r.get("evidence") or {}
        lines.append(f"| {r.get('id','')} | {r.get('from','')} | {r.get('to','')} "
                     f"| {r.get('type','')} | {r.get('direction','')} | {ev.get('locator','')} |")
    return "\n".join(lines) + "\n"


def build_uncertainty(cid, mc_rep, verify_rep, artifacts_ok, model_uncertainties=None):
    """三类不确定性：material_missing / cannot_judge / run_failed 分别说明。"""
    out = []
    if cid is None:
        out.append({"category": "material_missing",
                    "note": "no explicit case identifier in input"})
    # 模型层标注的不确定性（如材料缺失、接口留空、方向未知）原样带入；
    # 未显式给 category 的归 cannot_judge，不丢弃 Agent 已标注的内容。
    for u in (model_uncertainties or []):
        if isinstance(u, dict):
            out.append({"category": u.get("category") or "cannot_judge",
                        "note": u.get("note") or u.get("detail") or u.get("reason") or str(u)})
        elif isinstance(u, str):
            out.append({"category": "cannot_judge", "note": u})
    for f in ((mc_rep or {}).get("findings") or []):
        if isinstance(f, dict) and f.get("severity") == "warn":
            out.append({"category": "cannot_judge",
                        "note": f"{f.get('code')}: {f.get('detail')}"})
    for ch in ((verify_rep or {}).get("checks") or []):
        if isinstance(ch, dict) and ch.get("status") == "warn":
            out.append({"category": "cannot_judge",
                        "note": f"{ch.get('check')}: {ch.get('detail')}"})
    if (verify_rep or {}).get("fail_count"):
        out.append({"category": "run_failed",
                    "note": "verify_svg reported failures; see verify.json checks"})
    if not artifacts_ok:
        out.append({"category": "run_failed",
                    "note": "one or more target artifacts (SVG/PNG/PDF) were not produced"})
    return out


def scaffold(args):
    """Phase 1: honest skeleton + manifest + checklist."""
    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    case_path = args.case
    case, input_problem = {}, None
    if not os.path.isfile(case_path):
        input_problem = f"input case not found at {case_path}"
    else:
        try:
            case = load_json(case_path)
            if not isinstance(case, dict):
                input_problem = "case file is not a JSON object"
                case = {}
        except (OSError, json.JSONDecodeError) as e:
            input_problem = f"case unreadable: {type(e).__name__}: {e}"

    keys = contract_keys(case)
    cid = extract_case_id(case, args.case)
    result = {"case_id": cid, "status": "running"}
    for k in keys:
        result.setdefault(k, None)
    result["sources"] = []
    # 三类不确定性：材料缺失 / 无法判断 / 运行失败，分别说明（不统称「不确定」）
    result["uncertainty"] = []
    if input_problem:
        result["uncertainty"].append({"category": "material_missing", "note": input_problem})
    if cid is None:
        result["uncertainty"].append({"category": "material_missing",
                                      "note": "no explicit case identifier in input"})
    null_reasons = {}
    for k in keys:
        null_reasons[k] = "not yet produced; fill model.json then rerun with --model"
    if input_problem:
        null_reasons["_input"] = input_problem
    result["null_reasons"] = null_reasons
    result["change_records"] = [
        {"time": now_iso(), "step": "scaffold", "action": "run.py scaffold",
         "detail": {"contract_fields": keys, "input_problem": input_problem}}]

    result_path = os.path.join(args.out, "result.json")
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    manifest = {"case": os.path.abspath(case_path), "contract_fields": keys,
                "case_id": cid, "input_problem": input_problem}
    with open(os.path.join(args.out, "materials.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    checklist = {"read_input": not input_problem,
                 "fill_model": False, "render": False, "verify": False,
                 "reviewed": False}
    with open(os.path.join(args.out, "review_checklist.json"), "w", encoding="utf-8") as f:
        json.dump(checklist, f, ensure_ascii=False, indent=2)

    print(json.dumps({"status": "scaffold_written", "result": os.path.abspath(result_path),
                      "case_id": cid, "contract_fields": keys,
                      "input_problem": input_problem}, ensure_ascii=False, indent=2))
    return 0 if input_problem is None else 2


def render(args):
    """Phase 2: model_check -> render+export -> verify -> result.json -> check."""
    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    model_path = args.model
    if not os.path.isfile(model_path):
        print(json.dumps({"status": "error", "reason": "model not found: %s" % model_path}))
        return 2

    py = sys.executable
    steps = {}

    # 1. structural validation (blocking on real errors)
    mc = run([py, os.path.join(SCRIPTS, "model_check.py"), model_path])
    steps["model_check"] = mc.returncode
    mc_rep = json_or_none(mc.stdout)
    if mc.returncode != 0:
        # write an honest blocked/failed result rather than a half figure
        case = {}
        try:
            case = load_json(args.case) if os.path.isfile(args.case) else {}
        except (OSError, json.JSONDecodeError):
            pass
        keys = contract_keys(case)
        result = {"case_id": extract_case_id(case, args.case), "status": "blocked"}
        for k in keys:
            result.setdefault(k, None)
        result["sources"] = []
        result["uncertainty"] = [{"category": "run_failed",
                                  "note": "model_check blocked rendering: " +
                                          (mc.stderr[-400:] or "validation errors")}]
        result["change_records"] = [{"time": now_iso(), "step": "render",
                                     "action": "blocked by model_check", "detail": mc_rep}]
        with open(os.path.join(args.out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(json.dumps({"status": "blocked", "model_check": mc_rep}, ensure_ascii=False, indent=2))
        return 1

    # 2. render + export + pptx in one call
    svg = os.path.join(args.out, "figure.svg")
    render_cmd = [py, os.path.join(SCRIPTS, "make_schematic.py"), model_path,
                  "-o", svg, "--export", "--pptx", "--dpi", str(args.dpi)]
    r = run(render_cmd)
    steps["make_schematic"] = r.returncode
    render_rep = json_or_none(r.stdout)
    if r.returncode != 0:
        print(json.dumps({"status": "render_failed", "detail": r.stderr[-800:]}))
        return 1

    # 3. read-back audit (non-blocking findings, still written for review)
    verify_path = os.path.join(args.out, "verify.json")
    v = run([py, os.path.join(SCRIPTS, "verify_svg.py"), model_path, svg,
             "--out", verify_path])
    steps["verify"] = v.returncode
    verify_rep = json_or_none(v.stdout)

    # 4. assemble result.json
    model = load_json(model_path)
    case = {}
    try:
        case = load_json(args.case) if os.path.isfile(args.case) else {}
    except (OSError, json.JSONDecodeError):
        pass
    keys = contract_keys(case)
    cid = extract_case_id(case, args.case)

    png = os.path.join(args.out, "figure_300dpi.png")
    pdf = os.path.join(args.out, "figure.pdf")
    pptx = os.path.join(args.out, "figure.pptx")
    ent_table = os.path.join(args.out, "entity-relation-table.md")
    with open(ent_table, "w", encoding="utf-8") as f:
        f.write(build_entity_table(model))

    artifacts = {"svg": "figure.svg", "png": "figure_300dpi.png", "pdf": "figure.pdf"}
    if os.path.isfile(pptx):
        artifacts["pptx"] = "figure.pptx"

    # map well-known contract fields to artifacts; leave the rest null-with-reason
    mapping = {
        "editable_source": "figure.svg",
        "editable_source_file": "figure.svg",
        "exported_artifacts": artifacts,
        "exports": artifacts,
        "rendered_preview": "figure_300dpi.png",
        "preview": "figure_300dpi.png",
        "entity_relation_table": "entity-relation-table.md",
        "verification_report": "verify.json",
        "render_report": "render.json",
        "sources": collect_sources(model),
    }

    warn_count = (verify_rep or {}).get("warn_count", 0)
    fail_count = (verify_rep or {}).get("fail_count", 0)
    all_ok = (fail_count == 0 and os.path.isfile(svg) and os.path.isfile(png)
              and os.path.isfile(pdf))
    status = "completed" if (all_ok and args.reviewed) else "partial"

    result = {"case_id": cid, "status": status}
    null_reasons = {}
    if cid is None:
        # honest: the input carries no identifier, and we do not invent one
        null_reasons["case_id"] = (
            "input %s has no case_id/caseId/id field; identifier intentionally left null"
            % os.path.basename(args.case or ""))
    for k in keys:
        if k in mapping:
            result[k] = mapping[k]
        else:
            result[k] = None
            null_reasons[k] = "not a standard artifact field; fill from review if the case requires it"
    result["sources"] = collect_sources(model)
    result["uncertainty"] = build_uncertainty(
        cid, mc_rep, verify_rep,
        artifacts_ok=(os.path.isfile(svg) and os.path.isfile(png)
                      and os.path.isfile(pdf)),
        model_uncertainties=model.get("uncertainties"))
    if status == "partial" and not args.reviewed:
        result["uncertainty"].append({"category": "cannot_judge",
                                      "note": "--reviewed not set; visual inspection against source not yet attested"})
    result["null_reasons"] = null_reasons
    result["change_records"] = [
        {"time": now_iso(), "step": "render", "action": "run.py full pipeline",
         "detail": {"steps": steps, "model": os.path.abspath(model_path),
                    "reviewed": bool(args.reviewed),
                    "verify": {"fails": fail_count, "warns": warn_count}}}]

    result_path = os.path.join(args.out, "result.json")
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    # 5. independent contract check
    cc = run([py, os.path.join(SCRIPTS, "check_result.py"),
              "--case", args.case, "--result", result_path])
    steps["check_result"] = cc.returncode

    print(json.dumps({
        "status": status, "result": os.path.abspath(result_path),
        "artifacts": artifacts,
        "verify": {"fails": fail_count, "warns": warn_count},
        "check_result": json_or_none(cc.stdout),
        "steps": steps}, ensure_ascii=False, indent=2))
    return 0 if (all_ok and cc.returncode == 0) else (1 if not all_ok else cc.returncode)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--model", default=None, help="figure model JSON; omit to scaffold only")
    ap.add_argument("--reviewed", action="store_true",
                    help="attest that the rendered PNG was visually reviewed against the source")
    ap.add_argument("--dpi", type=int, default=300)
    args = ap.parse_args()

    if args.model is None:
        sys.exit(scaffold(args))
    sys.exit(render(args))


if __name__ == "__main__":
    main()

