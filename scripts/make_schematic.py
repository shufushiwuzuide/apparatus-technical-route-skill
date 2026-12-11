#!/usr/bin/env python3
"""make_schematic.py - render an entity-relation model as an editable layered SVG.

The figure model (JSON) is the single source of truth. Every node and every
edge in the SVG carries:
  - a stable element id        (node-<id>, edge-<id>, group-<id>)
  - data-* attributes recording label, relation type, direction and the
    verbatim evidence quote + locator from the source material

so that verify_svg.py can read the drawing back and check it against the
model, and a human reviewer can trace any element to its source.

Usage:
  python make_schematic.py model.json -o figure.svg [--report layout.json]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from xml.sax.saxutils import escape, quoteattr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schematic_lib import (  # noqa: E402
    ARROW_SHORTEN, C_EDGE, C_GROUP_LABEL, C_SUB, C_TEXT, F_ELABEL, F_GLABEL,
    F_LABEL, F_LEGEND, F_SUB, F_TITLE, FONT_STACK, GENERATOR, MARGIN,
    LANE_HGAP, NODE_HGAP, NODE_MAX_W, PAD_X, PAD_Y, RANK_VGAP, RELATION_TYPES_RANKED,
    check_model, est_text_width, fmt_float, load_model, load_symbols,
    sanitize_id, wrap_label,
)


class Box:
    def __init__(self, x, y, w, h):
        self.x, self.y, self.w, self.h = x, y, w, h

    @property
    def cx(self): return self.x + self.w / 2
    @property
    def cy(self): return self.y + self.h / 2

    def union(self, other: "Box", pad_x=14.0, pad_top=26.0, pad_bottom=14.0):
        x0 = min(self.x, other.x) - pad_x
        y0 = min(self.y, other.y) - pad_top
        x1 = max(self.x + self.w, other.x + other.w) + pad_x
        y1 = max(self.y + self.h, other.y + other.h) + pad_bottom
        return Box(x0, y0, x1 - x0, y1 - y0)


class Node(Box):
    def __init__(self, eid, label, etype, evidence, color):
        super().__init__(0, 0, 0, 0)
        self.eid = eid
        self.label = label
        self.etype = etype
        self.evidence = evidence
        self.color = color
        self.rank = 0
        self.kind = "other"
        self.step = ""
        self.lane = 0
        self.lines = [label]
        self.params: list[dict] = []

    def measure(self):
        display = f"{self.step}. {self.label}" if self.step else self.label
        self.lines = wrap_label(display, NODE_MAX_W - 2 * PAD_X, F_LABEL) or [""]
        w_text = max(est_text_width(ln, F_LABEL) for ln in self.lines)
        w_sub = est_text_width(self.etype, F_SUB) if self.etype else 0
        w_param = max([est_text_width(p["text"], F_SUB) for p in self.params] or [0])
        self.w = max(w_text, w_sub, w_param) + 2 * PAD_X
        self.h = len(self.lines) * (F_LABEL + 3.5) + 2 * PAD_Y
        if self.etype:
            self.h += F_SUB + 4.0
        if self.params:
            self.h += len(self.params) * (F_SUB + 2.5) + 3.0


def classify_color(etype: str, symbols: dict) -> str:
    palette = symbols["node_palette"]
    if not etype:
        return palette[0]
    idx = sum(ord(c) for c in etype) % len(palette)
    return palette[idx]


def shape_for(kind: str) -> str:
    """Distinct glyph per entity kind; biological figure03 kinds get biological shapes."""
    return {
        "gene": "ellipse", "small_molecule": "circle", "complex": "hexagon",
        "cell": "big_roundrect", "family": "dashed_roundrect",
        "compartment": "band", "receptor": "membrane",
    }.get(kind, "roundrect")


def node_shape_svg(n, symbols: dict) -> str:
    """Return the SVG element(s) that draw node `n`'s body."""
    x, y, w, h = n.x, n.y, n.w, n.h
    cx, cy = n.cx, n.cy
    stroke = symbols["node_stroke"]
    shape = shape_for(n.kind)
    if shape == "ellipse":
        return (f'<ellipse cx="{fmt_float(cx)}" cy="{fmt_float(cy)}" '
                f'rx="{fmt_float(w / 2)}" ry="{fmt_float(h / 2)}" fill="{n.color}" '
                f'stroke="{stroke}" stroke-width="1.4"/>')
    if shape == "circle":
        r = max(w, h) / 2
        return (f'<circle cx="{fmt_float(cx)}" cy="{fmt_float(cy)}" r="{fmt_float(r)}" '
                f'fill="{n.color}" stroke="{stroke}" stroke-width="1.4"/>')
    if shape == "hexagon":
        pts = []
        for i in range(6):
            ang = 3.141592653589793 * i / 3.0
            px = cx + (w / 2) * 1.04 * math.cos(ang)
            py = cy + (h / 2) * 1.04 * math.sin(ang)
            pts.append(f"{fmt_float(px)},{fmt_float(py)}")
        return (f'<polygon points="{" ".join(pts)}" fill="{n.color}" '
                f'stroke="{stroke}" stroke-width="1.4"/>')
    if shape == "dashed_roundrect":
        return (f'<rect x="{fmt_float(x)}" y="{fmt_float(y)}" width="{fmt_float(w)}" '
                f'height="{fmt_float(h)}" rx="8" fill="{n.color}" '
                f'stroke="{stroke}" stroke-width="1.2" stroke-dasharray="6 4"/>')
    if shape == "membrane":
        return (f'<rect x="{fmt_float(x)}" y="{fmt_float(y)}" width="{fmt_float(w)}" '
                f'height="{fmt_float(h)}" rx="8" fill="{n.color}" '
                f'stroke="{stroke}" stroke-width="1.4"/>')
    return (f'<rect x="{fmt_float(x)}" y="{fmt_float(y)}" width="{fmt_float(w)}" '
            f'height="{fmt_float(h)}" rx="8" fill="{n.color}" '
            f'stroke="{stroke}" stroke-width="1.4"/>')


# ------------------------------------------------------------------ ranking

def compute_ranks(model, nodes: dict[str, Node], warnings: list):
    """Longest-path layering on A_to_B rank edges; cycles broken via DFS."""
    rank_edges = []
    seen_pairs = set()
    for r in model["relations"]:
        if (r["type"] in RELATION_TYPES_RANKED and r["direction"] == "A_to_B"
                and r["from"] in nodes and r["to"] in nodes):
            key = (r["from"], r["to"])
            if key not in seen_pairs:
                rank_edges.append(key)
                seen_pairs.add(key)

    # DFS cycle detection -> back edges excluded from layering
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in nodes}
    back = set()

    def dfs(u):
        color[u] = GRAY
        for a, b in rank_edges:
            if a != u:
                continue
            if color[b] == GRAY:
                back.add((a, b))
            elif color[b] == WHITE:
                dfs(b)
        color[u] = BLACK

    for n in nodes:
        if color[n] == WHITE:
            dfs(n)

    layer_edges = [e for e in rank_edges if e not in back]
    for (a, b) in back:
        warnings.append({
            "code": "cycle_broken_for_layout",
            "detail": f"edge {a}->{b} is part of a directed cycle; ignored for "
                      f"layering only, still drawn"})

    for n in nodes.values():
        n.rank = 0
    for _ in range(len(nodes) + 2):
        changed = False
        # rank[b] = max(rank[b], rank[a]+1): A_to_B edges always point DOWNWARD
        for a, b in layer_edges:
            if nodes[b].rank < nodes[a].rank + 1:
                nodes[b].rank = nodes[a].rank + 1
                changed = True
        if not changed:
            break
    return back


def order_ranks(model, nodes: dict[str, Node]):
    """Within-rank ordering: cluster contiguity + barycenter sweeps."""
    # top-level cluster for each entity
    top_cluster: dict[str, str] = {}
    group_members = {g["id"]: g["members"] for g in model["groups"]}
    for e in model["entities"]:
        top_cluster[e["id"]] = ""
    for g in model["groups"]:
        stack = [g["id"]]
        while stack:
            gid = stack.pop()
            for m in group_members.get(gid, []):
                if m in top_cluster:
                    top_cluster[m] = g["id"]
                if m in group_members:
                    stack.append(m)
    cluster_order: dict[str, int] = {}
    for e in model["entities"]:
        c = top_cluster[e["id"]]
        if c and c not in cluster_order:
            cluster_order[c] = len(cluster_order)

    by_rank: dict[int, list[str]] = {}
    for eid, n in nodes.items():
        by_rank.setdefault(n.rank, []).append(eid)

    pos: dict[str, float] = {}
    for r in sorted(by_rank):
        by_rank[r].sort(key=lambda eid: (
            nodes[eid].lane,
            cluster_order.get(top_cluster[eid], 10 ** 6),
            nodes[eid].eid))
        for i, eid in enumerate(by_rank[r]):
            pos[eid] = float(i)

    adjacency: dict[str, list[str]] = {}
    for rel in model["relations"]:
        if rel["from"] in nodes and rel["to"] in nodes:
            adjacency.setdefault(rel["from"], []).append(rel["to"])
            adjacency.setdefault(rel["to"], []).append(rel["from"])

    for _ in range(3):
        for r in sorted(by_rank):
            for eid in by_rank[r]:
                nbrs = [pos[m] for m in adjacency.get(eid, [])
                        if m in pos and nodes[m].rank != r]
                if nbrs:
                    pos[eid] = sum(nbrs) / len(nbrs)
        for r in sorted(by_rank, reverse=True):
            by_rank[r].sort(key=lambda eid: (
                nodes[eid].lane,
                cluster_order.get(top_cluster[eid], 10 ** 6), pos[eid]))
            for i, eid in enumerate(by_rank[r]):
                pos[eid] = float(i)
    return by_rank


def place(model, nodes, by_rank, warnings):
    """Assign x/y. Returns content width/height."""
    rank_widths = {}
    for r, eids in by_rank.items():
        gaps = sum(LANE_HGAP if nodes[a].lane != nodes[b].lane else NODE_HGAP
                   for a, b in zip(eids, eids[1:]))
        rank_widths[r] = sum(nodes[e].w for e in eids) + gaps
    content_w = max(rank_widths.values()) if rank_widths else 0

    y = MARGIN
    for r in sorted(by_rank):
        row_h = max(nodes[e].h for e in by_rank[r])
        x = MARGIN + (content_w - rank_widths[r]) / 2
        for i, eid in enumerate(by_rank[r]):
            n = nodes[eid]
            n.x, n.y = x, y + (row_h - n.h) / 2
            next_gap = NODE_HGAP
            if i + 1 < len(by_rank[r]):
                next_gap = (LANE_HGAP if n.lane != nodes[by_rank[r][i + 1]].lane
                            else NODE_HGAP)
            x += n.w + next_gap
        y += row_h + RANK_VGAP
    content_h = y - RANK_VGAP + MARGIN
    return content_w, content_h


def place_biological(model, nodes, by_rank, warnings):
    """Biological layout (figure03): rank on the X axis, compartment band on Y.

    Compartments (extracellular / membrane / cytoplasm / nucleus) are fixed
    horizontal bands ordered top-to-bottom by their appearance in the model;
    entities are placed in their compartment's band and flow left-to-right by
    rank. Feedback edges simply cross bands, which is the standard pathway
    drawing convention.
    """
    comp_groups = [g for g in model["groups"]
                   if g.get("kind") in ("compartment", "membrane")]
    band_order = {g["id"]: i for i, g in enumerate(comp_groups)}
    entity_band: dict[str, str] = {}
    for g in comp_groups:
        for m in g.get("members", []):
            if m in nodes and m not in entity_band:
                entity_band[m] = g["id"]

    rank_widths = {}
    for r, eids in by_rank.items():
        gaps = sum(NODE_HGAP for _ in eids[1:])
        rank_widths[r] = sum(nodes[e].w for e in eids) + gaps

    # cumulative left-to-right rank layout (rank 0 leftmost)
    H_RANK_GAP = 84.0
    rank_x: dict[int, float] = {}
    cx = 0.0
    for r in sorted(by_rank):
        rank_x[r] = cx
        cx += rank_widths[r] + H_RANK_GAP
    content_w = max(0.0, cx - H_RANK_GAP)

    band_h: dict[str, float] = {}
    for g in comp_groups:
        mhs = [nodes[m].h for m in g.get("members", []) if m in nodes]
        band_h[g["id"]] = (max(mhs) + 34.0) if mhs else 44.0

    BAND_GAP = 22.0
    band_y: dict[str, float] = {}
    acc = 0.0
    for g in comp_groups:
        band_y[g["id"]] = acc
        acc += band_h[g["id"]] + BAND_GAP
    # entities outside any compartment fall back to the top band
    fallback = band_y.get(comp_groups[0]["id"], 0.0) if comp_groups else 0.0
    fallback_h = band_h.get(comp_groups[0]["id"], 44.0) if comp_groups else 44.0

    for r in sorted(by_rank):
        x = MARGIN + rank_x[r]
        for eid in by_rank[r]:
            n = nodes[eid]
            gid = entity_band.get(eid)
            by_ = band_y.get(gid, fallback) if gid else fallback
            bh = band_h.get(gid, fallback_h) if gid else fallback_h
            n.x = x
            n.y = MARGIN + by_ + (bh - n.h) / 2
            x += n.w + NODE_HGAP

    content_h = MARGIN + acc + MARGIN
    return content_w, content_h


# -------------------------------------------------------------- group boxes

def _meta_line_count(g):
    n = 0
    if g.get("goal"):
        n += 1
    if g.get("method"):
        n += 1
    if g.get("inputs"):
        n += 1
    if g.get("outputs"):
        n += 1
    return n


def build_group_boxes(model, nodes, warnings):
    members_map = {g["id"]: g["members"] for g in model["groups"]}
    depth: dict[str, int] = {}

    def gdepth(gid, seen=()):
        if gid in depth:
            return depth[gid]
        if gid in seen:
            return 0
        d = 1 + max((gdepth(m, seen + (gid,)) for m in members_map.get(gid, [])
                     if m in members_map), default=0)
        depth[gid] = d
        return d

    for g in model["groups"]:
        gdepth(g["id"])

    boxes: dict[str, Box] = {}
    ordered = sorted(model["groups"], key=lambda g: -depth[g["id"]])
    for g in ordered:
        parts = []
        for m in g["members"]:
            if m in nodes:
                parts.append(nodes[m])
            elif m in boxes:
                parts.append(boxes[m])
            else:
                warnings.append({"code": "group_member_not_laid_out",
                                 "detail": f"group '{g['id']}': member '{m}' unknown"})
        if not parts:
            continue
        acc = Box(parts[0].x, parts[0].y, parts[0].w, parts[0].h)
        for p in parts[1:]:
            acc = acc.union(p, pad_x=16.0, pad_top=30.0, pad_bottom=12.0)
        acc = acc.union(acc, pad_x=6.0, pad_top=8.0, pad_bottom=6.0)
        if g.get("kind") in ("compartment", "membrane"):
            # full-width horizontal band across the whole diagram, not a box
            # hugging the members, so compartments never falsely "contain"
            # each other and look like the standard pathway bands
            xs0 = min(n.x for n in nodes.values())
            xs1 = max(n.x + n.w for n in nodes.values())
            span = (xs1 - xs0) + 20.0
            acc.x = xs0 - 10.0
            acc.w = span
            acc.h += 8.0
        boxes[g["id"]] = acc
    return boxes


# --------------------------------------------------------------- edge paths

def attach_points(src: Box, dst: Box):
    """Choose border attachment points based on relative position.

    For vertical-ish edges the landing point is spread across the target's
    facing edge by the source's horizontal offset, so several edges converging
    on the same box do not stack their arrowheads on one vertex.
    """
    if abs(dst.cy - src.cy) < 24 and dst.cx != src.cx:
        # side-by-side
        if dst.cx > src.cx:
            return (src.x + src.w, src.cy), (dst.x, dst.cy)
        return (src.x, src.cy), (dst.x + dst.w, dst.cy)
    span = max(0.0, dst.w / 2 - 12.0)
    off = src.cx - dst.cx
    k = 0.0
    if span > 0:
        k = max(-1.0, min(1.0, off / max(dst.w, 1.0)))
    tx = dst.cx + k * span
    if dst.cy > src.cy:
        return (src.cx, src.y + src.h), (tx, dst.y)
    return (src.cx, src.y), (tx, dst.y + dst.h)


def shorten(p0, p1, amount):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    d = (dx * dx + dy * dy) ** 0.5
    if d < 1e-6 or d <= amount:
        return p1
    k = amount / d
    return (p1[0] - dx * k, p1[1] - dy * k)


def cubic_mid(p0, p1, p2, p3):
    return ((p0[0] + 3 * p1[0] + 3 * p2[0] + p3[0]) / 8.0,
            (p0[1] + 3 * p1[1] + 3 * p2[1] + p3[1]) / 8.0)


def edge_path(src: Box, dst: Box, same_rank_backward: bool):
    p0, p3 = attach_points(src, dst)
    if same_rank_backward:
        # dip below both nodes
        ydip = max(src.y + src.h, dst.y + dst.h) + 46.0
        p1 = (p0[0], ydip)
        p2 = (p3[0], ydip)
        return p0, p1, p2, p3
    dy = p3[1] - p0[1]
    if abs(dy) < 24 and abs(p3[0] - p0[0]) < 24:
        # vertical-ish
        p1 = (p0[0], p0[1] + dy * 0.4)
        p2 = (p3[0], p3[1] - dy * 0.4)
    else:
        p1 = (p0[0], p0[1] + dy * 0.45)
        p2 = (p3[0], p3[1] - dy * 0.45)
    return p0, p1, p2, p3


def backward_loop_path(src: Box, dst: Box, nodes: dict, width: float):
    """Route a long feedback/control return outside intermediate process nodes.

    The side with more canvas space is used. Both endpoints remain on the
    correct source/target boxes; no semantic endpoint is moved or inferred.
    """
    min_x = min(n.x for n in nodes.values())
    max_x = max(n.x + n.w for n in nodes.values())
    left_room = min_x - MARGIN / 2
    right_room = width - MARGIN / 2 - max_x
    can_left, can_right = left_room >= 30, right_room >= 30
    if not can_left and not can_right:
        return None
    left_loop = max(MARGIN / 2, min_x - 70.0)
    right_loop = min(width - MARGIN / 2, max_x + 70.0)
    left_cost = abs(src.x - left_loop) + abs(dst.x - left_loop)
    right_cost = abs(right_loop - src.x - src.w) + abs(right_loop - dst.x - dst.w)
    use_left = can_left if not can_right else (left_cost <= right_cost if can_right else False)
    loop_x = left_loop if use_left else right_loop
    p0 = (src.x if use_left else src.x + src.w, src.cy)
    p3 = (dst.x if use_left else dst.x + dst.w, dst.cy)
    return p0, (loop_x, src.cy), (loop_x, dst.cy), p3


def orthogonal_path(src: Box, dst: Box, nodes: dict, same_rank_backward: bool):
    """L-shaped orthogonal polyline for diagonal edges (different rank and lane).

    Returns a list of points. Two candidate L routes (horizontal-then-vertical
    and vertical-then-horizontal) are scored by how many intermediate node
    interiors they clip; the route with fewer clips is chosen. This keeps
    diagonal connections off intermediate boxes and near-right-angle, matching
    the "≥8px orthogonal segments" readability requirement.
    """
    p0, p3 = attach_points(src, dst)
    if same_rank_backward:
        ydip = max(src.y + src.h, dst.y + dst.h) + 46.0
        return [p0, (p0[0], ydip), (p3[0], ydip), p3]

    hv = [p0, (p3[0], p0[1]), p3]
    vh = [p0, (p0[0], p3[1]), p3]

    def clips(pts):
        count = 0
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            for n in nodes.values():
                if n is src or n is dst:
                    continue
                if abs(a[1] - b[1]) < 1e-6:  # horizontal segment
                    y = a[1]
                    x0, x1 = min(a[0], b[0]), max(a[0], b[0])
                    if n.y < y < n.y + n.h and x0 < n.x + n.w and x1 > n.x:
                        count += 1
                elif abs(a[0] - b[0]) < 1e-6:  # vertical segment
                    x = a[0]
                    y0, y1 = min(a[1], b[1]), max(a[1], b[1])
                    if n.x < x < n.x + n.w and y0 < n.y + n.h and y1 > n.y:
                        count += 1
        return count

    # only enforce >=8px segment length on the bent leg
    def min_leg(pts):
        return min((abs(pts[i][0] - pts[i + 1][0]) + abs(pts[i][1] - pts[i + 1][1])
                    for i in range(len(pts) - 1)), default=1e9)

    if abs(p0[0] - p3[0]) < 8 or abs(p0[1] - p3[1]) < 8:
        return [p0, p3]  # nearly axis-aligned already
    chv, cvh = clips(hv), clips(vh)
    return hv if (chv <= cvh and min_leg(hv) >= 8) else (vh if min_leg(vh) >= 8 else hv)


# ------------------------------------------------------------------- svg

def attr(name, value):
    return f' {name}={quoteattr(str(value))}'


def evidence_attrs(ev: dict, prefix: str = "data-evidence") -> str:
    parts = []
    if ev.get("quote"):
        parts.append(attr(f"{prefix}-quote", ev["quote"]))
    if ev.get("locator"):
        parts.append(attr(f"{prefix}-locator", ev["locator"]))
    if ev.get("source"):
        parts.append(attr(f"{prefix}-source", ev["source"]))
    return "".join(parts)


def generate(model, symbols, out_path, warnings):
    nodes: dict[str, Node] = {}
    params_by_entity: dict[str, list] = {}
    for p in model.get("parameters", []) or []:
        attach = p.get("attach_to")
        if attach:
            params_by_entity.setdefault(attach, []).append(p)
    for e in model["entities"]:
        nodes[e["id"]] = Node(e["id"], e["label"], e.get("type", ""),
                              e.get("evidence", {}),
                              e.get("color") or classify_color(e.get("type", ""), symbols))
        nodes[e["id"]].kind = e.get("kind", "other")
        nodes[e["id"]].step = str(e.get("step") or "")
        nodes[e["id"]].lane = float(e.get("lane", 0))
        nodes[e["id"]].params = []
        for p in params_by_entity.get(e["id"], []):
            value = str(p.get("value", ""))
            unit = str(p.get("unit", "") or "")
            text = f"{value} {unit}".strip()
            if p.get("label"):
                text = f"{p['label']}: {text}"
            nodes[e["id"]].params.append({"text": text, "value": value, "unit": unit,
                                          "label": p.get("label", ""),
                                          "evidence": p.get("evidence", {})})
        nodes[e["id"]].measure()
        if shape_for(nodes[e["id"]].kind) == "circle":
            d = max(nodes[e["id"]].w, nodes[e["id"]].h)
            nodes[e["id"]].w = nodes[e["id"]].h = d

    compute_ranks(model, nodes, warnings)
    by_rank = order_ranks(model, nodes)
    has_compartments = any(g.get("kind") in ("compartment", "membrane")
                           for g in model["groups"])
    if has_compartments:
        content_w, content_h = place_biological(model, nodes, by_rank, warnings)
    else:
        content_w, content_h = place(model, nodes, by_rank, warnings)
    group_boxes = build_group_boxes(model, nodes, warnings)

    # canvas size: requested width or content width, whichever is larger
    req_w = float(model.get("canvas_width") or 0) or 0
    width = max(req_w, content_w + 2 * MARGIN)
    if req_w and content_w + 2 * MARGIN > req_w:
        warnings.append({
            "code": "canvas_expanded",
            "detail": f"requested canvas width {req_w:.0f} is smaller than content "
                      f"({content_w + 2 * MARGIN:.0f}); canvas widened to fit - no element was clipped"})

    # title block
    title_lines = []
    if model.get("figure_label"):
        title_lines.append((model["figure_label"], F_SUB * 1.05, False, C_SUB))
    if model.get("title"):
        title_lines.append((model["title"], F_TITLE, True, C_TEXT))
    title_h = sum(f + 10 for _, f, _, _ in title_lines) if title_lines else 0

    # legend: used relation types + custom entries
    used_types = sorted({r["type"] for r in model["relations"]} |
                        {"contains" for g in model["groups"]})
    legend_items = []
    for t in used_types:
        spec = symbols["relation_types"].get(t)
        if spec:
            legend_items.append((t, spec.get("legend_text", t)))
    legend_items += [(None, f"{it.get('key', '')}: {it.get('meaning', '')}")
                     for it in model.get("legend_extra", [])]

    # measure legend
    leg_sample_w = 46.0
    leg_gap = 26.0
    leg_rows, cur, cur_w = [], [], 0.0
    avail = width - 2 * MARGIN
    for t, text in legend_items:
        w = leg_sample_w + 10 + est_text_width(text, F_LEGEND) + leg_gap
        if cur and cur_w + w > avail:
            leg_rows.append(cur)
            cur, cur_w = [], 0.0
        cur.append((t, text, w))
        cur_w += w
    if cur:
        leg_rows.append(cur)
    legend_h = len(leg_rows) * 26 + (18 if leg_rows else 0)

    insets = model.get("insets", []) or []
    inset_h = 0.0
    if insets:
        inset_h = len(insets) * 24.0  # inter-inset spacing + leader zone
        for z in insets:
            focus = z.get("focus", [])
            rels = [r for r in model["relations"]
                    if r.get("from") in focus and r.get("to") in focus]
            inset_h += 44.0 + max(1, len(focus)) * 18.0 + len(rels) * 14.0

    stage_meta_rows = [g for g in model["groups"]
                       if any(g.get(k) for k in ("goal", "method", "inputs", "outputs"))]
    stage_meta_h = len(stage_meta_rows) * (F_SUB + 5.0) + (14.0 if stage_meta_rows else 0.0)

    height = MARGIN + title_h + content_h + legend_h + stage_meta_h + inset_h + MARGIN
    # shift everything down by title block
    dy = MARGIN + title_h
    for n in nodes.values():
        n.y += dy
    for b in group_boxes.values():
        b.y += dy
    # center the diagram content horizontally when the canvas is wider than it
    content_span = content_w + 2 * MARGIN
    if width > content_span + 1e-6:
        dx = (width - content_span) / 2
        for n in nodes.values():
            n.x += dx
        for b in group_boxes.values():
            b.x += dx
    else:
        dx = 0.0

    s = []
    s.append(f'<?xml version="1.0" encoding="UTF-8"?>')
    s.append(f'<!-- generated by {GENERATOR}; model-driven, elements carry evidence in data-* attributes -->')
    phys = model.get("physical_width_mm")
    if phys:
        s.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{fmt_float(phys)}mm" '
                 f'height="{fmt_float(phys * height / width)}mm" '
                 f'viewBox="0 0 {fmt_float(width)} {fmt_float(height)}">')
    else:
        s.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{fmt_float(width)}" '
                 f'height="{fmt_float(height)}" viewBox="0 0 {fmt_float(width)} {fmt_float(height)}">')
    s.append(f'<title>{escape(model.get("title") or "relationship schematic")}</title>')
    s.append('<desc>Entity-relationship schematic generated from a verified relation table. '
             'Each node/edge group carries data-evidence-quote and data-evidence-locator.</desc>')
    # full model embedded so the SVG is self-contained and re-runnable from this
    # one file (the same source-of-truth the verifier and editor read back)
    model_json = json.dumps(model, ensure_ascii=False)
    s.append(f'<metadata id="model-embed">{escape(model_json)}</metadata>')

    # Marker geometry and colours are generated from the same symbol library
    # used by the editor and verifier, preventing legend/stream drift.
    s.append('<defs>')
    for marker in symbols["markers"].values():
        triangle = marker.get("shape") == "filled_triangle"
        colour = marker.get("color", C_EDGE)
        orient = "auto-start-reverse" if triangle else "auto"
        size = 12 if triangle else 14
        ref = marker.get("ref", [9 if triangle else 2, 5])
        style = (f'fill="{colour}"' if triangle
                 else f'fill="none" stroke="{colour}" '
                      f'stroke-width="{marker.get("stroke_width", 2.6)}"')
        s.append(f'<marker id="{marker["svg_id"]}" viewBox="{marker.get("viewBox", "0 0 10 10")}" '
                 f'refX="{ref[0]}" refY="{ref[1]}" markerWidth="{size}" markerHeight="{size}" '
                 f'markerUnits="userSpaceOnUse" orient="{orient}">'
                 f'<path d="{marker["svg_path"]}" {style}/></marker>')
    s.append('</defs>')

    s.append(f'<rect x="0" y="0" width="{fmt_float(width)}" height="{fmt_float(height)}" '
             f'fill="#FFFFFF" id="background"/>')

    # ---------------------------------------------------------- groups
    for g in model["groups"]:
        b = group_boxes.get(g["id"])
        if b is None:
            continue
        kind = g.get("kind", "group")
        fill = {"stage": "#F5F0FA", "zone": "#F0F7FA", "apparatus": "#F3F4F6",
                "compartment": "#FDF3F0", "membrane": "#FBEBD8",
                "subunit": "#F3F4F6"}.get(kind, symbols["group_fill"])
        s.append(f'<g id="group-{sanitize_id(g["id"])}"'
                 + attr("data-group-id", g["id"])
                 + attr("data-kind", kind)
                 + attr("data-label", g.get("label", ""))
                 + evidence_attrs(g.get("evidence", {})) + '>')
        s.append(f'<rect x="{fmt_float(b.x)}" y="{fmt_float(b.y)}" width="{fmt_float(b.w)}" '
                 f'height="{fmt_float(b.h)}" rx="10" fill="{fill}" '
                 f'stroke="#9CA3AF" stroke-width="1.2"/>')
        if g.get("label"):
            s.append(f'<text x="{fmt_float(b.x + 10)}" y="{fmt_float(b.y + 17.0)}" '
                     f'font-family="{FONT_STACK}" font-size="{fmt_float(F_GLABEL)}" '
                     f'fill="{C_GROUP_LABEL}">{escape(g["label"])}</text>')
        s.append('</g>')

    # ----------------------------------------------------------- edges
    for r in model["relations"]:
        rtype = r["type"]
        if rtype in ("contains", "parallels"):
            if rtype == "contains":
                has_group = any(r["to"] in g["members"] for g in model["groups"])
                if not has_group:
                    warnings.append({
                        "code": "contains_without_group",
                        "detail": f"relation '{r['id']}' is containment but no group lists "
                                  f"'{r['to']}' as a member; containment must be drawn as nesting, "
                                  f"add a group or the relation stays unverifiable"})
            continue
        spec = symbols["relation_types"][rtype]
        direction = r["direction"]

        # geometric endpoints: 'from' is the semantic source for A_to_B/bidirectional;
        # for B_to_A the arrow points from model['to'] to model['from'].
        if direction == "B_to_A":
            src, dst = r["to"], r["from"]
        else:
            src, dst = r["from"], r["to"]

        if src == dst:
            # self loop
            n = nodes[src]
            x0, y0 = n.x + n.w, n.y + n.h * 0.30
            x3, y3 = n.x + n.w, n.y + n.h * 0.70
            bulge = 48.0
            d_attr = (f'M {fmt_float(x0)},{fmt_float(y0)} '
                      f'C {fmt_float(x0 + bulge)},{fmt_float(y0)} '
                      f'{fmt_float(x3 + bulge)},{fmt_float(y3)} '
                      f'{fmt_float(x3)},{fmt_float(y3)}')
            mid = (x0 + bulge * 0.75, (y0 + y3) / 2)
            p_start, p_end = (x0, y0), (x3, y3)
        else:
            sb = nodes.get(src) or group_boxes.get(src)
            db = nodes.get(dst) or group_boxes.get(dst)
            if sb is None or db is None:
                warnings.append({"code": "edge_endpoint_missing",
                                 "detail": f"relation '{r['id']}': endpoint box not found"})
                continue
            backward = (src in nodes and dst in nodes
                        and nodes[src].rank == nodes[dst].rank
                        and nodes[dst].cx < nodes[src].cx)
            long_return = (src in nodes and dst in nodes and spec.get("end")
                           and nodes[src].cy > nodes[dst].cy + RANK_VGAP / 2)
            diagonal = (src in nodes and dst in nodes
                        and nodes[src].rank != nodes[dst].rank
                        and nodes[src].lane != nodes[dst].lane
                        and not backward)
            routed = (backward_loop_path(nodes[src], nodes[dst], nodes, width)
                      if long_return else None)
            if routed is None and diagonal:
                pts = orthogonal_path(nodes[src], nodes[dst], nodes, backward)
                pe = shorten(pts[0], pts[-1], ARROW_SHORTEN)
                pts = pts[:-1] + [pe]
                d_attr = " ".join(
                    (f'M {fmt_float(pts[0][0])},{fmt_float(pts[0][1])}' if i == 0
                     else f'L {fmt_float(x)},{fmt_float(y)}')
                    for i, (x, y) in enumerate(pts))
                mid = pts[len(pts) // 2]
                p_start, p_end = pts[0], pts[-1]
            else:
                p0, p1, p2, p3 = routed or edge_path(sb, db, backward)
                # shorten end so the marker sits at the border, not inside the node
                pe = shorten(p0, p3, ARROW_SHORTEN)
                d_attr = (f'M {fmt_float(p0[0])},{fmt_float(p0[1])} '
                          f'C {fmt_float(p1[0])},{fmt_float(p1[1])} '
                          f'{fmt_float(p2[0])},{fmt_float(p2[1])} '
                          f'{fmt_float(pe[0])},{fmt_float(pe[1])}')
                mid = cubic_mid(p0, p1, p2, p3)
                p_start, p_end = p0, pe

        line_style = spec["line"]
        if direction == "unknown" or not r.get("direct", True):
            line_style = "dashed"
        dash = symbols["line_styles"][line_style]["stroke_dasharray"]
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""

        marker_end = ""
        marker_start = ""
        if direction != "unknown":
            if spec.get("end"):
                marker_end = f' marker-end="url(#{symbols["markers"][spec["end"]]["svg_id"]})"'
            if direction == "bidirectional" and spec.get("end"):
                marker_start = f' marker-start="url(#{symbols["markers"][spec["end"]]["svg_id"]})"'

        stream_colour = spec.get("color", C_EDGE)
        s.append(f'<g id="edge-{sanitize_id(r["id"])}"'
                 + attr("data-relation-id", r["id"])
                 + attr("data-from", r["from"])
                 + attr("data-to", r["to"])
                 + attr("data-type", rtype)
                 + attr("data-direction", direction)
                 + attr("data-direct", str(bool(r.get("direct", True))).lower())
                 + (attr("data-from-port", r["from_port"]) if r.get("from_port") else "")
                 + (attr("data-to-port", r["to_port"]) if r.get("to_port") else "")
                 + (attr("data-value-label", r["value_label"]) if r.get("value_label") else "")
                 + evidence_attrs(r.get("evidence", {}))
                 + evidence_attrs(r.get("data_evidence", {}), prefix="data-value-evidence") + '>')
        s.append(f'<path d="{d_attr}" fill="none" stroke="{stream_colour}" '
                 f'stroke-width="1.6"{dash_attr}{marker_end}{marker_start}/>')
        # direction marker coordinates for raster fallback + verification
        s.append(f'<path d="M {fmt_float(p_start[0])},{fmt_float(p_start[1])} '
                 f'{fmt_float(p_end[0])},{fmt_float(p_end[1])}" stroke="none" fill="none" '
                 + attr("data-role", "edge-axis") + '/>')

        # Physical relation label or source-quoted operating condition/value.
        elabel = r.get("label") or r.get("value_label") or ""
        if not elabel and rtype == "modifies":
            elabel = "P"
        if not elabel and direction == "unknown":
            elabel = "?"
        if elabel:
            tw = est_text_width(elabel, F_ELABEL)
            s.append(f'<rect x="{fmt_float(mid[0] - tw / 2 - 3)}" y="{fmt_float(mid[1] - F_ELABEL * 0.72)}" '
                     f'width="{fmt_float(tw + 6)}" height="{fmt_float(F_ELABEL * 0.95)}" fill="#FFFFFF" '
                     f'fill-opacity="0.9" stroke="none"/>')
            s.append(f'<text x="{fmt_float(mid[0])}" y="{fmt_float(mid[1])}" '
                     f'font-family="{FONT_STACK}" font-size="{fmt_float(F_ELABEL)}" '
                     f'text-anchor="middle" fill="{C_TEXT}">{escape(elabel)}</text>')
        s.append('</g>')

    # ----------------------------------------------------------- nodes
    for eid, n in nodes.items():
        s.append(f'<g id="node-{sanitize_id(eid)}"'
                 + attr("data-entity-id", eid)
                 + attr("data-label", n.label)
                 + attr("data-type", n.etype)
                 + attr("data-kind", n.kind)
                 + (attr("data-step", n.step) if n.step else "")
                 + evidence_attrs(n.evidence) + '>')
        s.append(node_shape_svg(n, symbols))
        ty = n.y + PAD_Y + F_LABEL * 0.78
        for ln in n.lines:
            s.append(f'<text x="{fmt_float(n.cx)}" y="{fmt_float(ty)}" '
                     f'font-family="{FONT_STACK}" font-size="{fmt_float(F_LABEL)}" '
                     f'text-anchor="middle" fill="{C_TEXT}">{escape(ln)}</text>')
            ty += F_LABEL + 3.5
        if n.etype:
            s.append(f'<text x="{fmt_float(n.cx)}" y="{fmt_float(ty - 1)}" '
                     f'font-family="{FONT_STACK}" font-size="{fmt_float(F_SUB)}" '
                     f'text-anchor="middle" fill="{C_SUB}">{escape(n.etype)}</text>')
            ty += F_SUB + 4.0
        for p in n.params:
            s.append(f'<g id="param-{sanitize_id(eid)}-{sanitize_id(p["label"] or p["value"])}"'
                     + attr("data-param-value", p["value"])
                     + attr("data-param-unit", p["unit"])
                     + attr("data-param-label", p["label"])
                     + evidence_attrs(p.get("evidence", {})) + '>')
            s.append(f'<text x="{fmt_float(n.cx)}" y="{fmt_float(ty)}" '
                     f'font-family="{FONT_STACK}" font-size="{fmt_float(F_SUB)}" '
                     f'text-anchor="middle" fill="#0B7285">{escape(p["text"])}</text>')
            s.append('</g>')
            ty += F_SUB + 2.5
        s.append('</g>')

    # ----------------------------------------------------------- title
    if title_lines:
        s.append('<g id="title">')
        ty = MARGIN + F_SUB
        role = "figure-label"
        for text, f, bold, color in title_lines:
            fw = ' font-weight="bold"' if bold else ''
            s.append(f'<text x="{fmt_float(width / 2)}" y="{fmt_float(ty)}" '
                     f'font-family="{FONT_STACK}" font-size="{fmt_float(f)}"{fw} '
                     f'text-anchor="middle" fill="{color}"'
                     f' data-role="{role}">{escape(text)}</text>')
            ty += f + 10
            role = "title"
        s.append('</g>')

    # ---------------------------------------------------------- legend
    if leg_rows:
        ly = height - MARGIN - len(leg_rows) * 26 + 20
        legend_extra_counter = [0]
        s.append('<g id="legend">')
        for row in leg_rows:
            row_w = sum(w for _, _, w in row) - leg_gap
            lx = MARGIN + (avail - row_w) / 2
            for t, text, w in row:
                extra_i = legend_extra_counter[0]
                legend_extra_counter[0] += 1
                item_id = (f'legend-item-{sanitize_id(t)}' if t
                           else f'legend-extra-{extra_i}')
                s.append(f'<g id="{item_id}"' + (attr("data-type", t) if t else '') + '>')
                if t == "contains":
                    s.append(f'<rect x="{fmt_float(lx)}" y="{fmt_float(ly - 9)}" width="34" '
                             f'height="16" rx="4" fill="{symbols["group_fill"]}" '
                             f'stroke="#9CA3AF" stroke-width="1.1"/>')
                elif t:
                    spec = symbols["relation_types"][t]
                    dash = symbols["line_styles"][spec["line"]]["stroke_dasharray"]
                    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
                    mk = ""
                    if spec.get("end"):
                        mk = f' marker-end="url(#{symbols["markers"][spec["end"]]["svg_id"]})"'
                    line_colour = spec.get("color", C_EDGE)
                    s.append(f'<line x1="{fmt_float(lx)}" y1="{fmt_float(ly - 3)}" '
                             f'x2="{fmt_float(lx + leg_sample_w)}" y2="{fmt_float(ly - 3)}" '
                             f'stroke="{line_colour}" stroke-width="1.6"{dash_attr}{mk}/>')
                s.append(f'<text x="{fmt_float(lx + leg_sample_w + 10)}" y="{fmt_float(ly)}" '
                         f'font-family="{FONT_STACK}" font-size="{fmt_float(F_LEGEND)}" '
                         f'fill="{C_TEXT}">{escape(text)}</text>')
                s.append('</g>')
                lx += w
            ly += 26
        s.append('</g>')

    # ---------------------------------------------------- stage metadata
    if stage_meta_rows:
        sy = height - MARGIN - inset_h - stage_meta_h + 4.0
        s.append('<g id="stage-metadata">')
        s.append(f'<text x="{fmt_float(MARGIN)}" y="{fmt_float(sy)}" '
                 f'font-family="{FONT_STACK}" font-size="{fmt_float(F_SUB)}" '
                 f'font-weight="bold" fill="{C_GROUP_LABEL}">阶段目标 / 方法 / 输入 / 输出</text>')
        sy += F_SUB + 5.0
        for g in stage_meta_rows:
            parts = []
            if g.get("goal"):
                parts.append("目标: " + str(g["goal"]))
            if g.get("method"):
                parts.append("方法: " + str(g["method"]))
            if g.get("inputs"):
                parts.append("输入: " + ", ".join(str(x) for x in g["inputs"]))
            if g.get("outputs"):
                parts.append("输出: " + ", ".join(str(x) for x in g["outputs"]))
            row = (g.get("label") or g["id"]) + ": " + " · ".join(parts)
            s.append(f'<text x="{fmt_float(MARGIN + 10)}" y="{fmt_float(sy)}" '
                     f'font-family="{FONT_STACK}" font-size="{fmt_float(F_SUB)}" '
                     f'fill="{C_TEXT}" data-group-id="{escape(g["id"])}" '
                     f'data-group-meta="true">{escape(row)}</text>')
            sy += F_SUB + 5.0
        s.append('</g>')

    # ----------------------------------------------------------- insets
    if insets:
        iz_y = height - MARGIN - inset_h + 12.0
        for z in insets:
            zid = z.get("id", "z")
            zlabel = z.get("label", "Enlarged view")
            focus = z.get("focus", [])
            rels = [r for r in model["relations"]
                    if r.get("from") in focus and r.get("to") in focus]
            box_h = 44.0 + max(1, len(focus)) * 18.0 + len(rels) * 14.0
            s.append(f'<g id="inset-{sanitize_id(zid)}"'
                     + attr("data-inset-id", zid)
                     + attr("data-focus", ",".join(focus))
                     + attr("data-label", zlabel)
                     + evidence_attrs(z.get("evidence", {})) + '>')
            s.append(f'<rect x="{fmt_float(MARGIN)}" y="{fmt_float(iz_y)}" '
                     f'width="{fmt_float(width - 2 * MARGIN)}" height="{fmt_float(box_h)}" '
                     f'rx="8" fill="#FDFDFD" stroke="#9CA3AF" stroke-width="1.1"/>')
            s.append(f'<text x="{fmt_float(MARGIN + 12)}" y="{fmt_float(iz_y + 17)}" '
                     f'font-family="{FONT_STACK}" font-size="{fmt_float(F_SUB)}" '
                     f'font-weight="bold" fill="{C_GROUP_LABEL}">'
                     f'{escape("局部放大: " + zlabel)}</text>')
            ty = iz_y + 34.0
            for fid in focus:
                node = nodes.get(fid)
                if node is None:
                    continue
                sub = f"({node.etype})" if node.etype else ""
                s.append(f'<text x="{fmt_float(MARGIN + 16)}" y="{fmt_float(ty)}" '
                         f'font-family="{FONT_STACK}" font-size="{fmt_float(F_SUB)}" '
                         f'fill="{C_TEXT}">{escape(node.label + " " + sub)}</text>')
                ty += 18.0
            for r in rels:
                rt = r["type"]
                spec = symbols["relation_types"].get(rt, {})
                rtext = f"{r.get('from')} → {r.get('to')}: {rt}"
                if r.get("label"):
                    rtext += f" ({r['label']})"
                s.append(f'<text x="{fmt_float(MARGIN + 16)}" y="{fmt_float(ty)}" '
                         f'font-family="{FONT_STACK}" font-size="{fmt_float(F_SUB)}" '
                         f'fill="{spec.get('color', C_SUB)}">{escape(rtext)}</text>')
                ty += 14.0
            s.append('</g>')
            iz_y += box_h + 24.0

    s.append('</svg>\n')

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(s))
    return {"width": width, "height": height, "nodes": len(nodes),
            "edges_drawn": sum(1 for r in model["relations"]
                               if r["type"] not in ("contains", "parallels"))}


def _embed_model_into_svg(svg_path: str, model: dict) -> None:
    """Insert the full model as <metadata id="model-embed"> right after <svg ...>."""
    with open(svg_path, "r", encoding="utf-8") as f:
        content = f.read()
    svg_start = content.find("<svg")
    if svg_start == -1:
        return
    close = content.find(">", svg_start)
    if close == -1:
        return
    model_json = json.dumps(model, ensure_ascii=False)
    meta = f'<metadata id="model-embed">{escape(model_json)}</metadata>'
    content = content[:close + 1] + "\n" + meta + content[close + 1:]
    if "generated by" not in content:
        # insert the generator comment AFTER any XML declaration, not before it
        xml_end = content.find("?>")
        if xml_end != -1:
            content = (content[:xml_end + 2] +
                       f"\n<!-- generated by {GENERATOR} -->" +
                       content[xml_end + 2:])
        else:
            content = f"<!-- generated by {GENERATOR} -->\n" + content
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write(content)


def render_chart(model: dict, out_svg: str, dpi: int, warnings: list) -> dict:
    """Render a data chart (bar/line/scatter) from data_encoding.

    This is the '数据编码 / actual source data for charts' path. Every point comes
    from data_encoding with a verbatim evidence quote - never fabricated, and no
    numerical fitting is performed (the task excludes data analysis). Drawn once
    with matplotlib to editable SVG (svg.fonttype=none), PNG at the requested dpi,
    and a true-vector PDF (pdf.fonttype=42); the full model is embedded in the SVG.
    """
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as e:  # pragma: no cover - runtime environment dependent
        return {"status": "error", "reason": f"matplotlib unavailable: {e}"}

    data = model.get("data_encoding", []) or []
    if not data:
        return {"status": "error", "reason": "chart model has empty data_encoding"}

    chart_type = (model.get("chart_type") or "bar").lower()
    title = model.get("title") or ""
    if model.get("figure_label"):
        title = f"{model['figure_label']} {title}".strip()
    canvas_w = float(model.get("canvas_width") or 6.5)
    canvas_h = float(model.get("canvas_height") or 4.5)

    fig, ax = plt.subplots(figsize=(canvas_w, canvas_h))
    palette = ["#2563EB", "#F59E0B", "#10B981", "#EF4444", "#8B5CF6", "#EC4899"]
    x_labels = []
    for si, ser in enumerate(data):
        points = ser.get("points") or []
        x_labels = ser.get("x_labels") or [str(i + 1) for i in range(len(points))]
        sname = ser.get("series") or f"series {si + 1}"
        if ser.get("n"):
            sname = f"{sname} (n={ser['n']})"
        color = ser.get("color") or palette[si % len(palette)]
        errors = ser.get("error")
        sig = ser.get("significance")
        xs = list(range(len(points)))
        if chart_type == "line":
            ax.plot(xs, points, marker="o", color=color, label=sname)
            if errors:
                ax.errorbar(xs, points, yerr=errors, fmt="none", ecolor=color,
                            capsize=3, elinewidth=1)
        elif chart_type == "scatter":
            ax.scatter(xs, points, color=color, label=sname)
            if errors:
                ax.errorbar(xs, points, yerr=errors, fmt="none", ecolor=color,
                            capsize=3, elinewidth=1)
        else:  # bar (grouped when multiple series)
            offset = (si - (len(data) - 1) / 2.0) * 0.35
            bar_w = 0.7 / max(1, len(data))
            ax.bar([x + offset for x in xs], points, width=bar_w,
                   yerr=errors, capsize=3, error_kw={"elinewidth": 1},
                   color=color, label=sname)
            for x, v in zip(xs, points):
                ax.text(x + offset, v, f"{v:g}", ha="center", va="bottom", fontsize=8)
                if sig and sig[x] not in (None, ""):
                    ax.text(x + offset, v + (errors[x] if errors else 0),
                            f"{sig[x]}", ha="center", va="bottom", fontsize=9,
                            color="#111827")

    # leave >=18% headroom above the peak so value labels are not clipped
    ymax = ax.get_ylim()[1]
    ax.set_ylim(0, ymax * 1.18 if ymax > 0 else 1.0)
    if x_labels:
        ax.set_xticks(list(range(len(x_labels))))
        ax.set_xticklabels([str(l) for l in x_labels], rotation=30, ha="right",
                           fontsize=8)
    if any(ser.get("series") for ser in data):
        ax.legend(fontsize=8)
    ax.set_xlabel(model.get("x_axis_label") or "")
    ax.set_ylabel(model.get("y_axis_label") or "")
    if title:
        ax.set_title(title)

    import matplotlib as mpl
    mpl.rcParams["svg.fonttype"] = "none"
    mpl.rcParams["pdf.fonttype"] = 42
    fig.tight_layout()

    png_path = os.path.splitext(out_svg)[0] + "_300dpi.png"
    pdf_path = os.path.splitext(out_svg)[0] + ".pdf"
    fig.savefig(out_svg, format="svg")
    fig.savefig(png_path, dpi=dpi)
    fig.savefig(pdf_path, format="pdf")
    plt.close(fig)

    _embed_model_into_svg(out_svg, model)
    return {"status": "ok", "chart_type": chart_type, "series": len(data),
            "width": canvas_w, "height": canvas_h,
            "svg": os.path.abspath(out_svg), "png": os.path.abspath(png_path),
            "pdf": os.path.abspath(pdf_path)}


def export_pptx(model: dict, png_path: str, out_pptx: str) -> dict:
    """Best-effort editable PPTX mirror: title text + the rendered figure image."""
    try:
        from pptx import Presentation
        from pptx.util import Inches
    except Exception as e:  # pragma: no cover - optional dependency
        return {"pptx": None, "reason": f"python-pptx unavailable: {e}"}

    title = model.get("title") or "figure"
    if model.get("figure_label"):
        title = f"{model['figure_label']} {title}".strip()
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])  # blank layout
    tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9.0), Inches(0.8))
    tb.text_frame.text = title
    if png_path and os.path.exists(png_path):
        slide.shapes.add_picture(png_path, Inches(0.5), Inches(1.2),
                                 Inches(9.0), Inches(5.3))
    prs.save(out_pptx)
    return {"pptx": os.path.abspath(out_pptx), "bytes": os.path.getsize(out_pptx)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model", help="figure model JSON (entities+relations)")
    ap.add_argument("-o", "--output", required=True, help="output SVG path")
    ap.add_argument("--report", help="optional JSON render report path")
    ap.add_argument("--export", action="store_true",
                    help="also export PNG (300dpi) and PDF in the same run")
    ap.add_argument("--pptx", action="store_true",
                    help="also emit a best-effort editable PPTX mirror")
    ap.add_argument("--dpi", type=int, default=300, help="PNG resolution (default 300)")
    args = ap.parse_args()

    symbols = load_symbols()
    model = load_model(args.model)
    warnings = []
    findings = check_model(model, symbols)
    errors = [f for f in findings if f["severity"] == "error"]
    if errors:
        print(json.dumps({"status": "refused", "errors": errors},
                         ensure_ascii=False, indent=2))
        sys.exit(2)

    chart_type = model.get("chart_type")
    if chart_type:
        stats = render_chart(model, args.output, args.dpi, warnings)
    else:
        stats = generate(model, symbols, args.output, warnings)
        if args.export:
            # reuse the existing SVG->PNG/PDF conversion chain (kept as the
            # standalone export_svg.py path for source-preserving edits)
            import subprocess
            exp = subprocess.run(
                [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                              "export_svg.py"),
                 args.output, "-o", os.path.dirname(os.path.abspath(args.output)),
                 "--dpi", str(args.dpi), "--pdf"],
                capture_output=True, text=True)
            stats["export"] = {"exit": exp.returncode,
                               "detail": (exp.stdout or exp.stderr)[:400]}

    pptx_result = None
    if args.pptx:
        png = (stats.get("png") if isinstance(stats, dict) else None) or \
              os.path.splitext(os.path.abspath(args.output))[0] + "_300dpi.png"
        pptx_out = os.path.splitext(os.path.abspath(args.output))[0] + ".pptx"
        pptx_result = export_pptx(model, png, pptx_out)
        if isinstance(stats, dict):
            stats["pptx"] = pptx_result

    status = stats.get("status", "ok") if isinstance(stats, dict) else "ok"
    report = {
        "status": status,
        "generator": GENERATOR,
        "chart_type": chart_type,
        "svg": os.path.abspath(args.output),
        "canvas": stats if isinstance(stats, dict) else None,
        "warnings": warnings + [f for f in findings if f["severity"] == "warn"],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    if status == "error":
        sys.exit(1)


if __name__ == "__main__":
    main()
