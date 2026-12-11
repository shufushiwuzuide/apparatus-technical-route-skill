#!/usr/bin/env python3
"""schematic_lib.py - shared utilities for the relationship-schematic skill.

Pure standard library. Provides:
  - symbol library loading (symbols/symbols.json)
  - figure-model loading + validation (entities / relations / containment)
  - deterministic text width estimation (no font files required)
  - id sanitisation and geometry helpers

Used by make_schematic.py, verify_svg.py, model_check.py, edit_svg.py.
"""
from __future__ import annotations

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SYMBOLS_PATH = os.path.join(HERE, "..", "symbols", "symbols.json")

RELATION_TYPES_RANKED = {
    "activates", "inhibits", "modifies", "transports", "indirect", "precedes",
    "material_flow", "energy_flow", "information_flow", "recycle",
    "waste_flow", "controls", "measures", "depends_on"
}
APPARATUS_CLASSES = {
    "component", "utility", "process", "input", "output", "waste",
    "sensor", "controller", "decision", "milestone", "sample", "other"
}
# figure03 uses biological sources; these entity kinds and shapes keep that case
# renderable without forcing biological entities into apparatus classes.
BIO_CLASSES = {
    "protein", "gene", "receptor", "complex", "small_molecule",
    "compartment", "cell", "family", "process"
}
ENTITY_KINDS = APPARATUS_CLASSES | BIO_CLASSES
STEP_RE = re.compile(r"^(\d+)([A-Za-z]?)$")

# Shared rendering constants: single source of truth for make_schematic.py,
# verify_svg.py and edit_svg.py so they cannot drift apart.
GENERATOR = "apparatus-technical-route make_schematic 1.0"
FONT_STACK = "Helvetica, Arial, 'DejaVu Sans', sans-serif"
C_TEXT = "#1F2933"
C_SUB = "#6B7280"
C_EDGE = "#1F2933"
C_GROUP_LABEL = "#4B5563"
F_TITLE = 19.0
F_LABEL = 15.0
F_SUB = 10.5
F_ELABEL = 11.5
F_LEGEND = 12.5
F_GLABEL = 11.5
PAD_X, PAD_Y = 16.0, 11.0
RANK_VGAP = 108.0
NODE_HGAP = 46.0
LANE_HGAP = 220.0
MARGIN = 44.0
NODE_MAX_W = 260.0
ARROW_SHORTEN = 11.0


# ---------------------------------------------------------------- utilities

def load_symbols(path: str | None = None) -> dict:
    p = path or SYMBOLS_PATH
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def sanitize_id(raw: str) -> str:
    """Make an arbitrary model id safe for use as an XML id / file-safe token."""
    s = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(raw)).strip("-")
    return s or "x"


def est_char_width(ch: str) -> float:
    """Approximate glyph advance in em units (deterministic, font-free)."""
    o = ord(ch)
    if o >= 0x2E80:            # CJK / fullwidth forms
        return 1.0
    if ch in "iIl.,':;|!()[]/":
        return 0.32
    if ch in "mwMW@":
        return 0.88
    if ch in " \u00a0":
        return 0.30
    if ch.isupper() or ch.isdigit():
        return 0.64
    if ch in "-_+~=*":
        return 0.55
    return 0.53


def est_text_width(text: str, font_size: float, bold: bool = False) -> float:
    """Estimated rendered width of a single-line text in svg user units."""
    w = sum(est_char_width(c) for c in text) * font_size
    return w * (1.06 if bold else 1.0)


def wrap_label(label: str, max_width: float, font_size: float) -> list[str]:
    """Greedy wrap of a label so each line fits max_width; honours explicit
    \\n and breaks a single too-long token (a CJK run or long identifier with
    no spaces) by character so labels always fit their box."""
    out: list[str] = []
    for para in label.split("\n"):
        if not para:
            out.append("")
            continue
        line = ""
        for word in para.split(" "):
            if not word:
                continue
            if est_text_width(word, font_size) > max_width and len(word) > 1:
                # character-level break for a token wider than the box
                for ch in word:
                    cand = ch if not line else line + ch
                    if line and est_text_width(cand, font_size) > max_width:
                        out.append(line)
                        line = ch
                    else:
                        line = cand
                continue
            cand = word if not line else line + " " + word
            if est_text_width(cand, font_size) <= max_width or not line:
                line = cand
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


def fmt_float(v: float) -> str:
    """Compact float for svg attributes."""
    s = f"{v:.2f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


# ------------------------------------------------------------ model loading

def _norm_evidence(ev) -> dict:
    if ev is None:
        return {}
    if isinstance(ev, dict):
        return {
            "quote": str(ev.get("quote", "") or ""),
            "locator": str(ev.get("locator", "") or ""),
            "source": str(ev.get("source", "") or ""),
        }
    return {"quote": str(ev), "locator": "", "source": ""}


def _has_evidence(ev) -> bool:
    """An element is traceable when it carries any locator/source/quote.

    Correctness is judged by the LLM against the source material, not by a
    literal-quote matcher; grounding therefore only needs a locator or source,
    and a verbatim quote is a plus rather than a gate.
    """
    ev = ev or {}
    return bool(ev.get("quote") or ev.get("locator") or ev.get("source"))


def load_model(path: str) -> dict:
    with open(path, "r", encoding="utf-8-sig") as f:
        model = json.load(f)
    if not isinstance(model, dict):
        raise ValueError("model root must be a JSON object")
    model.setdefault("entities", [])
    model.setdefault("relations", [])
    model.setdefault("groups", [])
    model.setdefault("legend_extra", [])
    model.setdefault("title", "")
    model.setdefault("figure_label", "")
    model.setdefault("canvas_width", 900)
    model.setdefault("canvas_height", None)
    model.setdefault("chart_type", "")
    model.setdefault("data_encoding", [])
    model.setdefault("parameters", [])
    model.setdefault("x_axis_label", "")
    model.setdefault("y_axis_label", "")
    for e in model["entities"]:
        e["evidence"] = _norm_evidence(e.get("evidence"))
        e.setdefault("type", "")
        e.setdefault("kind", "other")
        e.setdefault("step", "")
        e.setdefault("label", e.get("id", ""))
    for p in model["parameters"]:
        p["evidence"] = _norm_evidence(p.get("evidence"))
        p.setdefault("label", "")
        p.setdefault("value", "")
        p.setdefault("unit", "")
        p.setdefault("attach_to", "")
    for r in model["relations"]:
        r["evidence"] = _norm_evidence(r.get("evidence"))
        r["data_evidence"] = _norm_evidence(r.get("data_evidence"))
        r.setdefault("direction", "A_to_B")
        r.setdefault("label", "")
        r.setdefault("value_label", "")
        r.setdefault("direct", True)
    for g in model["groups"]:
        g["evidence"] = _norm_evidence(g.get("evidence"))
        g.setdefault("label", "")
        g.setdefault("kind", "group")
    return model


def check_model(model: dict, symbols: dict) -> list[dict]:
    """Static validation of a figure model. Returns a list of findings.

    Finding: {severity: 'error'|'warn', code, detail}
    An 'error' blocks drawing (make_schematic refuses to run); 'warn' is
    carried into the verification report and result.json.
    """
    findings: list[dict] = []
    ent_ids = set()
    entity_by_id = {}
    step_owners = {}
    for e in model["entities"]:
        eid = e.get("id")
        if not eid:
            findings.append({"severity": "error", "code": "entity_missing_id",
                             "detail": f"entity without id: {e!r}"})
            continue
        if eid in ent_ids:
            findings.append({"severity": "error", "code": "duplicate_entity_id",
                             "detail": f"duplicate entity id: {eid}"})
        ent_ids.add(eid)
        entity_by_id[eid] = e
        if e.get("kind") not in ENTITY_KINDS:
            findings.append({"severity": "error", "code": "invalid_entity_kind",
                             "detail": f"entity '{eid}' kind {e.get('kind')!r} not in "
                                       f"{sorted(ENTITY_KINDS)}"})
        step = str(e.get("step") or "")
        if step:
            m = STEP_RE.fullmatch(step)
            if not m:
                findings.append({"severity": "error", "code": "invalid_step_number",
                                 "detail": f"entity '{eid}' step {step!r} must look like 1, 2a, 2b"})
            elif step in step_owners:
                findings.append({"severity": "error", "code": "duplicate_step_number",
                                 "detail": f"step {step} is shared by '{step_owners[step]}' and '{eid}'"})
            else:
                step_owners[step] = eid
        if not _has_evidence(e.get("evidence")):
            findings.append({"severity": "warn", "code": "entity_no_evidence",
                             "detail": f"entity '{eid}' is not traceable to the material "
                                       "(add quote/locator/source)"})
        if sanitize_id(eid) != eid:
            findings.append({"severity": "warn", "code": "id_needs_sanitising",
                             "detail": f"entity id '{eid}' contains characters that will be sanitised"})

    group_ids = set()
    for g in model["groups"]:
        gid = g.get("id")
        if not gid:
            findings.append({"severity": "error", "code": "group_missing_id",
                             "detail": f"group without id: {g!r}"})
            continue
        if gid in group_ids or gid in ent_ids:
            findings.append({"severity": "error", "code": "duplicate_group_id",
                             "detail": f"duplicate group id: {gid}"})
        group_ids.add(gid)
        members = g.get("members", [])
        if not members:
            findings.append({"severity": "warn", "code": "empty_group",
                             "detail": f"group '{gid}' has no members"})
        for m in members:
            if m not in ent_ids and m not in group_ids:
                findings.append({"severity": "error", "code": "dangling_group_member",
                                 "detail": f"group '{gid}' references unknown member '{m}'"})
        # containment cycles
        if gid in members:
            findings.append({"severity": "error", "code": "group_self_containment",
                             "detail": f"group '{gid}' contains itself"})

    valid_types = set(symbols["relation_types"])
    valid_dirs = set(symbols["direction_values"])
    rel_ids = set()
    graph: dict[str, list[str]] = {e: [] for e in ent_ids}
    for r in model["relations"]:
        rid = r.get("id")
        if not rid:
            findings.append({"severity": "error", "code": "relation_missing_id",
                             "detail": f"relation without id: {r!r}"})
            continue
        if rid in rel_ids:
            findings.append({"severity": "error", "code": "duplicate_relation_id",
                             "detail": f"duplicate relation id: {rid}"})
        rel_ids.add(rid)
        src, dst = r.get("from"), r.get("to")
        for end in (src, dst):
            if end not in ent_ids and end not in group_ids:
                findings.append({"severity": "error", "code": "dangling_relation_endpoint",
                                 "detail": f"relation '{rid}' references unknown endpoint '{end}'"})
        if r.get("type") not in valid_types:
            findings.append({"severity": "error", "code": "unknown_relation_type",
                             "detail": f"relation '{rid}' has type '{r.get('type')}' not in {sorted(valid_types)}"})
        if r.get("direction") not in valid_dirs:
            findings.append({"severity": "error", "code": "invalid_direction",
                             "detail": f"relation '{rid}' has direction '{r.get('direction')}' not in {sorted(valid_dirs)}"})
        if r.get("direction") == "unknown":
            findings.append({"severity": "warn", "code": "direction_uncertain",
                             "detail": f"relation '{rid}' ({src}->{dst}) has unknown direction; "
                                       "it will be drawn dashed with a '?' label and flagged in result.json"})
        if not _has_evidence(r.get("evidence")):
            findings.append({"severity": "warn", "code": "relation_no_evidence",
                             "detail": f"relation '{rid}' is not traceable to the material; "
                                       "add quote/locator/source or drop it"})
        if bool(r.get("from_port")) != bool(r.get("to_port")):
            findings.append({"severity": "error", "code": "incomplete_port_pair",
                             "detail": f"relation '{rid}' gives only one endpoint port; leave both "
                                       "unknown or supply both from_port and to_port from the source"})
        if r.get("value_label") and not _has_evidence(r.get("data_evidence")):
            findings.append({"severity": "warn", "code": "value_label_no_evidence",
                             "detail": f"relation '{rid}' has a numeric/operating-condition label "
                                       "without an independent locator/source"})
        if r.get("type") == "precedes":
            a, b = entity_by_id.get(src, {}), entity_by_id.get(dst, {})
            sa, sb = str(a.get("step") or ""), str(b.get("step") or "")
            ma, mb = STEP_RE.fullmatch(sa), STEP_RE.fullmatch(sb)
            if not ma or not mb:
                findings.append({"severity": "warn", "code": "unnumbered_process_step",
                                 "detail": f"precedes relation '{rid}' has an unnumbered endpoint; "
                                           "main process steps should carry source-aligned step numbers"})
            if ma and mb:
                ka = (int(ma.group(1)), ma.group(2))
                kb = (int(mb.group(1)), mb.group(2))
                if ka >= kb:
                    findings.append({"severity": "error", "code": "step_order_inversion",
                                     "detail": f"precedes relation '{rid}' goes from step {sa} to {sb}; "
                                               "numbered main-flow order must increase"})
        if src and dst and src == dst:
            findings.append({"severity": "warn", "code": "self_loop",
                             "detail": f"relation '{rid}' is a self-loop on '{src}'"})
        # rank graph for cycle detection
        if src in ent_ids and dst in ent_ids and r.get("direction") == "A_to_B" \
                and r.get("type") in RELATION_TYPES_RANKED:
            graph[src].append(dst)

    # cycle detection (DFS)
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in graph}
    cycle_edges: list[str] = []

    def dfs(u: str) -> None:
        color[u] = GRAY
        for v in graph[u]:
            if color[v] == GRAY:
                cycle_edges.append(f"{u}->{v}")
            elif color[v] == WHITE:
                dfs(v)
        color[u] = BLACK

    for n in list(graph):
        if color[n] == WHITE:
            dfs(n)
    for ce in cycle_edges:
        findings.append({"severity": "warn", "code": "cycle_in_rank_graph",
                         "detail": f"edge {ce} participates in a directed cycle; layout will break the "
                                   f"cycle by ignoring it for layering (edge is still drawn)"})

    # chart / data-encoding validation (actual source data for charts)
    chart_type = model.get("chart_type")
    data_encoding = model.get("data_encoding", []) or []
    if chart_type:
        if chart_type not in ("bar", "line", "scatter"):
            findings.append({"severity": "error", "code": "invalid_chart_type",
                             "detail": f"chart_type {chart_type!r} not in bar/line/scatter"})
        if not data_encoding:
            findings.append({"severity": "error", "code": "chart_no_data",
                             "detail": "chart_type is set but data_encoding is empty"})
    for i, ser in enumerate(data_encoding):
        pts = ser.get("points")
        if not isinstance(pts, list) or not pts:
            findings.append({"severity": "error", "code": "chart_series_no_points",
                             "detail": f"data_encoding[{i}] has no non-empty points list"})
            continue
        if not all(isinstance(v, (int, float)) for v in pts):
            findings.append({"severity": "error", "code": "chart_non_numeric_point",
                             "detail": f"data_encoding[{i}] contains a non-numeric point"})
        if not _has_evidence(ser.get("evidence")):
            findings.append({"severity": "warn", "code": "chart_data_no_evidence",
                             "detail": f"data_encoding[{i}] values are not traceable to the material "
                                       "(add quote/locator/source)"})
        # optional statistical annotations: error bars, sample size, significance
        err = ser.get("error")
        if err is not None:
            if not isinstance(err, list) or len(err) != len(pts) or \
                    not all(isinstance(v, (int, float)) for v in err):
                findings.append({"severity": "error", "code": "chart_error_mismatch",
                                 "detail": f"data_encoding[{i}].error must be a numeric list "
                                           f"with one value per point"})
        n = ser.get("n")
        if n is not None and (not isinstance(n, int) or n <= 0):
            findings.append({"severity": "error", "code": "chart_n_invalid",
                             "detail": f"data_encoding[{i}].n must be a positive integer sample size"})
        sig = ser.get("significance")
        if sig is not None and (not isinstance(sig, list) or len(sig) != len(pts)):
            findings.append({"severity": "error", "code": "chart_significance_mismatch",
                             "detail": f"data_encoding[{i}].significance must be a list "
                                       f"with one label per point"})
    if data_encoding and not chart_type:
        findings.append({"severity": "warn", "code": "data_encoding_without_chart_type",
                         "detail": "data_encoding is present but chart_type is empty; "
                                   "the data will not be drawn as a chart"})

    # parameters: numeric/operating conditions bound to a component
    for i, p in enumerate(model.get("parameters", []) or []):
        attach = p.get("attach_to")
        if not attach:
            findings.append({"severity": "error", "code": "parameter_no_attach",
                             "detail": f"parameters[{i}] has no attach_to entity id"})
        elif attach not in ent_ids:
            findings.append({"severity": "error", "code": "parameter_attach_invalid",
                             "detail": f"parameters[{i}] attaches to unknown entity '{attach}'"})
        val = str(p.get("value", "") or "")
        if val and not str(p.get("evidence", {}).get("quote", "") or ""):
            findings.append({"severity": "warn", "code": "parameter_no_evidence",
                             "detail": f"parameters[{i}] value '{val}' has no source quote "
                                       "(a number must be traceable to the material)"})
        elif val:
            quote = str(p.get("evidence", {}).get("quote", "") or "")
            digits = "".join(ch for ch in val if ch.isdigit() or ch in ".-")
            if digits and digits not in quote:
                findings.append({"severity": "warn", "code": "parameter_value_not_verbatim",
                                 "detail": f"parameters[{i}] value '{val}' is not verbatim in its quote; "
                                           f"keep exact source precision"})
        if val and not p.get("unit"):
            findings.append({"severity": "warn", "code": "parameter_unit_missing",
                             "detail": f"parameters[{i}] value '{val}' has no unit "
                                       "(use '' only when dimensionless)"})
    return findings


def findings_report(findings: list[dict]) -> dict:
    return {
        "error_count": sum(1 for f in findings if f["severity"] == "error"),
        "warn_count": sum(1 for f in findings if f["severity"] == "warn"),
        "findings": findings,
    }


if __name__ == "__main__":
    # quick CLI: python schematic_lib.py <model.json>
    if len(sys.argv) != 2:
        print("usage: schematic_lib.py <model.json>   (validation only; see model_check.py)")
        sys.exit(2)
    sym = load_symbols()
    m = load_model(sys.argv[1])
    rep = findings_report(check_model(m, sym))
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    sys.exit(1 if rep["error_count"] else 0)
