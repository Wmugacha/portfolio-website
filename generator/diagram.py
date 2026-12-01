"""Turn a diagram described in content/site.json into inline SVG.

The data file places every node on a grid (col, row). This module works out
the pixel positions, routes the arrows and returns one <svg> string. There is
no JavaScript and no image file: the SVG is styled by assets/css/site.css, so
it follows the light and dark themes on its own.

Schema (all of it lives under a project's "diagram" key):

    nodes   [{id, label, sub?, col, row, kind?}]   kind: service | external | actor
    groups  [{label, nodes: [ids], label_at?}]      label_at: top-left | top-right |
                                                              bottom-left | bottom-right
    edges   [{from, to, label?, both?, accent?, route?, label_side?}]
            label       a string, or [above, below] for a two-line label
            both        arrowheads at both ends
            accent      draw in the accent colour (use it for the main path)
            route       "vh" (default) or "hv" for arrows that turn a corner
            label_side  "below" (horizontal arrows) or "left" (vertical arrows)
"""

from __future__ import annotations

from html import escape

NODE_W = 146
NODE_H = 56
COL_GAP = 78
ROW_GAP = 72
GROUP_PAD = 12
GROUP_LABEL_H = 24
PORT_STEP_X = 26  # spacing between arrows that share a top or bottom side
PORT_STEP_Y = 16  # spacing between arrows that share a left or right side
ARROW_LEN = 8
ARROW_HALF = 4
CORNER = 8
MARGIN = 4

# Rough text widths (px per character) used for layout checks only.
LABEL_CHAR = 7.6
SUB_CHAR = 6.0
EDGE_CHAR = 6.1

NODE_KINDS = {"service", "external", "actor"}
LABEL_SPOTS = {"top-left", "top-right", "bottom-left", "bottom-right"}


class DiagramError(ValueError):
    """Raised when the diagram data cannot be drawn."""


def _fmt(n: float) -> str:
    return f"{n:.1f}".rstrip("0").rstrip(".")


def _side_point(node: dict, side: str, offset: float) -> tuple[float, float]:
    if side == "t":
        return node["cx"] + offset, node["y"]
    if side == "b":
        return node["cx"] + offset, node["y"] + NODE_H
    if side == "l":
        return node["x"], node["cy"] + offset
    return node["x"] + NODE_W, node["cy"] + offset


def _sides(a: dict, b: dict, route: str) -> tuple[str, str, str]:
    """Which side of each node an arrow uses, and the shape of the arrow."""
    if a["row"] == b["row"]:
        return ("r", "l", "h") if b["col"] > a["col"] else ("l", "r", "h")
    if a["col"] == b["col"]:
        return ("b", "t", "v") if b["row"] > a["row"] else ("t", "b", "v")
    if route == "hv":
        return ("r" if b["col"] > a["col"] else "l", "t" if b["row"] > a["row"] else "b", "hv")
    return ("b" if b["row"] > a["row"] else "t", "r" if a["col"] > b["col"] else "l", "vh")


def _port_key(node: dict, side: str, other: dict) -> tuple[int, float]:
    """Order arrows along one side of a node so that they do not cross."""
    if side in "tb":
        along = other["cx"] - node["cx"]
        away = abs(other["cy"] - node["cy"])
    else:
        along = other["cy"] - node["cy"]
        away = abs(other["cx"] - node["cx"])
    if along < 0:
        return (-1, away)
    if along > 0:
        return (1, -away)
    return (0, 0.0)


def _free_span(lo: float, hi: float, cuts: list[float]) -> tuple[float, float]:
    """Longest stretch of a segment that no group border crosses."""
    points = [lo] + sorted(c for c in cuts if lo < c < hi) + [hi]
    spans = list(zip(points, points[1:]))
    return max(spans, key=lambda s: s[1] - s[0])


def _arrowhead(tip: tuple[float, float], direction: str, cls: str) -> str:
    x, y = tip
    if direction == "r":
        pts = [(x, y), (x - ARROW_LEN, y - ARROW_HALF), (x - ARROW_LEN, y + ARROW_HALF)]
    elif direction == "l":
        pts = [(x, y), (x + ARROW_LEN, y - ARROW_HALF), (x + ARROW_LEN, y + ARROW_HALF)]
    elif direction == "d":
        pts = [(x, y), (x - ARROW_HALF, y - ARROW_LEN), (x + ARROW_HALF, y - ARROW_LEN)]
    else:
        pts = [(x, y), (x - ARROW_HALF, y + ARROW_LEN), (x + ARROW_HALF, y + ARROW_LEN)]
    d = " ".join(f"{_fmt(px)},{_fmt(py)}" for px, py in pts)
    return f'<polygon class="{cls}" points="{d}"/>'


def _pull_back(point: tuple[float, float], direction: str, amount: float) -> tuple[float, float]:
    """Move a line end back from the arrow tip so the stroke hides under the head."""
    x, y = point
    return {
        "r": (x - amount, y),
        "l": (x + amount, y),
        "d": (x, y - amount),
        "u": (x, y + amount),
    }[direction]


def render_diagram(spec: dict, uid: str, title: str) -> tuple[str, list[str]]:
    """Return (svg, warnings) for one diagram.

    uid   prefix for element ids, unique on the page
    title short accessible name, usually "<project> architecture"
    """
    warnings: list[str] = []

    # ---- nodes ---------------------------------------------------------
    raw_nodes = spec.get("nodes") or []
    if not raw_nodes:
        raise DiagramError("a diagram needs at least one node")

    nodes: dict[str, dict] = {}
    cells: dict[tuple[int, int], str] = {}
    for raw in raw_nodes:
        for key in ("id", "label", "col", "row"):
            if key not in raw:
                raise DiagramError(f"node {raw.get('id', raw)!r} is missing \"{key}\"")
        nid = raw["id"]
        if nid in nodes:
            raise DiagramError(f"two nodes share the id {nid!r}")
        col, row = raw["col"], raw["row"]
        if not (isinstance(col, int) and isinstance(row, int)) or col < 0 or row < 0:
            raise DiagramError(f"node {nid!r}: col and row must be whole numbers from 0 up")
        if (col, row) in cells:
            raise DiagramError(f"nodes {cells[(col, row)]!r} and {nid!r} are both at col {col}, row {row}")
        cells[(col, row)] = nid
        kind = raw.get("kind", "service")
        if kind not in NODE_KINDS:
            raise DiagramError(f"node {nid!r}: kind must be one of {sorted(NODE_KINDS)}")
        x = col * (NODE_W + COL_GAP)
        y = row * (NODE_H + ROW_GAP)
        nodes[nid] = {
            "id": nid, "label": str(raw["label"]), "sub": str(raw.get("sub", "")),
            "col": col, "row": row, "kind": kind,
            "x": x, "y": y, "cx": x + NODE_W / 2, "cy": y + NODE_H / 2,
        }
        if len(nodes[nid]["label"]) * LABEL_CHAR > NODE_W - 12:
            warnings.append(f"node {nid!r}: label may be too long for the box")
        room = NODE_W - (NODE_H * 0.6 if kind == "actor" else 8)  # rounded ends leave less room
        if len(nodes[nid]["sub"]) * SUB_CHAR > room:
            warnings.append(f"node {nid!r}: \"sub\" text may be too long for the box")

    # ---- groups --------------------------------------------------------
    groups = []
    for raw in spec.get("groups") or []:
        members = raw.get("nodes") or []
        for nid in members:
            if nid not in nodes:
                raise DiagramError(f"group {raw.get('label', '?')!r} lists unknown node {nid!r}")
        if not members:
            raise DiagramError(f"group {raw.get('label', '?')!r} has no nodes")
        spot = raw.get("label_at", "top-left")
        if spot not in LABEL_SPOTS:
            raise DiagramError(f"group label_at must be one of {sorted(LABEL_SPOTS)}")
        top = GROUP_PAD + (GROUP_LABEL_H if spot.startswith("top") else 0)
        bottom = GROUP_PAD + (GROUP_LABEL_H if spot.startswith("bottom") else 0)
        x0 = min(nodes[n]["x"] for n in members) - GROUP_PAD
        x1 = max(nodes[n]["x"] for n in members) + NODE_W + GROUP_PAD
        y0 = min(nodes[n]["y"] for n in members) - top
        y1 = max(nodes[n]["y"] for n in members) + NODE_H + bottom
        groups.append({"label": str(raw.get("label", "")), "spot": spot,
                       "x0": x0, "y0": y0, "x1": x1, "y1": y1})

    # ---- edges: pick sides, then spread the ports -----------------------
    edges = []
    for raw in spec.get("edges") or []:
        a_id, b_id = raw.get("from"), raw.get("to")
        for nid in (a_id, b_id):
            if nid not in nodes:
                raise DiagramError(f"edge {a_id!r} to {b_id!r}: unknown node {nid!r}")
        if a_id == b_id:
            raise DiagramError(f"edge from {a_id!r} to itself is not supported")
        route = raw.get("route", "vh")
        if route not in ("vh", "hv"):
            raise DiagramError(f"edge {a_id!r} to {b_id!r}: route must be \"vh\" or \"hv\"")
        a, b = nodes[a_id], nodes[b_id]
        side_a, side_b, shape = _sides(a, b, route)
        label = raw.get("label")
        if isinstance(label, str):
            label = [label]
        edges.append({"a": a, "b": b, "side_a": side_a, "side_b": side_b, "shape": shape,
                      "label": [str(part) for part in (label or [])][:2],
                      "both": bool(raw.get("both")), "accent": bool(raw.get("accent")),
                      "label_side": raw.get("label_side")})

    ports: dict[tuple[str, str], list[tuple[tuple[int, float], int, str]]] = {}
    for i, e in enumerate(edges):
        ports.setdefault((e["a"]["id"], e["side_a"]), []).append((_port_key(e["a"], e["side_a"], e["b"]), i, "a"))
        ports.setdefault((e["b"]["id"], e["side_b"]), []).append((_port_key(e["b"], e["side_b"], e["a"]), i, "b"))

    for (nid, side), ends in ports.items():
        ends.sort()
        straight = [n for n, (key, _, _) in enumerate(ends) if key[0] == 0]
        centre = sum(straight) / len(straight) if straight else (len(ends) - 1) / 2
        step = PORT_STEP_X if side in "tb" else PORT_STEP_Y
        limit = (NODE_W if side in "tb" else NODE_H) / 2 - 10
        for n, (_, i, end) in enumerate(ends):
            offset = (n - centre) * step
            if abs(offset) > limit:
                warnings.append(f"node {nid!r} has more arrows on one side than fit neatly")
                offset = max(-limit, min(limit, offset))
            edges[i]["p" + end] = _side_point(nodes[nid], side, offset)

    # ---- draw ----------------------------------------------------------
    out_groups, out_edges, out_nodes, out_labels = [], [], [], []
    bounds = [0.0, 0.0, 0.0, 0.0]  # min x, min y, max x, max y

    def grow(x0: float, y0: float, x1: float, y1: float) -> None:
        bounds[0], bounds[1] = min(bounds[0], x0), min(bounds[1], y0)
        bounds[2], bounds[3] = max(bounds[2], x1), max(bounds[3], y1)

    for node in nodes.values():
        grow(node["x"], node["y"], node["x"] + NODE_W, node["y"] + NODE_H)

    for g in groups:
        grow(g["x0"], g["y0"], g["x1"], g["y1"])
        out_groups.append(
            f'<rect class="d-group" x="{_fmt(g["x0"])}" y="{_fmt(g["y0"])}" '
            f'width="{_fmt(g["x1"] - g["x0"])}" height="{_fmt(g["y1"] - g["y0"])}" rx="8"/>'
        )
        if g["label"]:
            left = g["spot"].endswith("left")
            tx = g["x0"] + GROUP_PAD if left else g["x1"] - GROUP_PAD
            ty = g["y0"] + 20 if g["spot"].startswith("top") else g["y1"] - 12
            anchor = "start" if left else "end"
            out_groups.append(
                f'<text class="d-group-label" x="{_fmt(tx)}" y="{_fmt(ty)}" '
                f'text-anchor="{anchor}">{escape(g["label"])}</text>'
            )

    def v_cuts(x: float) -> list[float]:
        return [y for g in groups if g["x0"] < x < g["x1"] for y in (g["y0"], g["y1"])]

    def h_cuts(y: float) -> list[float]:
        return [x for g in groups if g["y0"] < y < g["y1"] for x in (g["x0"], g["x1"])]

    for e in edges:
        (ax, ay), (bx, by) = e["pa"], e["pb"]
        cls = "d-edge d-edge--accent" if e["accent"] else "d-edge"
        head_cls = "d-head d-head--accent" if e["accent"] else "d-head"
        name = f'{e["a"]["id"]!r} to {e["b"]["id"]!r}'

        if e["shape"] == "h":
            dir_b = "r" if bx > ax else "l"
            dir_a = "l" if bx > ax else "r"
            horizontal, vertical = ((ax, bx), ay), None
        elif e["shape"] == "v":
            dir_b = "d" if by > ay else "u"
            dir_a = "u" if by > ay else "d"
            horizontal, vertical = None, ((ay, by), ax)
        elif e["shape"] == "vh":
            dir_b = "l" if bx < ax else "r"
            dir_a = "u" if by > ay else "d"
            horizontal, vertical = ((ax, bx), by), ((ay, by), ax)
        else:  # hv
            dir_b = "d" if by > ay else "u"
            dir_a = "l" if bx > ax else "r"
            horizontal, vertical = ((ax, bx), ay), ((ay, by), bx)

        start = _pull_back((ax, ay), dir_a, ARROW_LEN - 1) if e["both"] else (ax, ay)
        end = _pull_back((bx, by), dir_b, ARROW_LEN - 1)

        if e["shape"] in ("h", "v"):
            d = f"M{_fmt(start[0])} {_fmt(start[1])}L{_fmt(end[0])} {_fmt(end[1])}"
        else:
            corner = (ax, by) if e["shape"] == "vh" else (bx, ay)
            r = min(CORNER, abs(corner[0] - start[0]) + abs(corner[1] - start[1]),
                    abs(end[0] - corner[0]) + abs(end[1] - corner[1]))

            def toward(p: tuple[float, float], q: tuple[float, float]) -> tuple[float, float]:
                dx, dy = q[0] - p[0], q[1] - p[1]
                length = abs(dx) + abs(dy) or 1
                return p[0] + dx / length * r, p[1] + dy / length * r

            c_in, c_out = toward(corner, start), toward(corner, end)
            d = (f"M{_fmt(start[0])} {_fmt(start[1])}L{_fmt(c_in[0])} {_fmt(c_in[1])}"
                 f"Q{_fmt(corner[0])} {_fmt(corner[1])} {_fmt(c_out[0])} {_fmt(c_out[1])}"
                 f"L{_fmt(end[0])} {_fmt(end[1])}")

        out_edges.append(f'<path class="{cls}" d="{d}"/>')
        out_edges.append(_arrowhead((bx, by), dir_b, head_cls))
        if e["both"]:
            out_edges.append(_arrowhead((ax, ay), dir_a, head_cls))

        if not e["label"]:
            continue
        label_cls = "d-edge-label d-edge-label--accent" if e["accent"] else "d-edge-label"
        widest = max(len(part) for part in e["label"]) * EDGE_CHAR

        if horizontal is not None:
            (x_from, x_to), y = horizontal
            lo, hi = _free_span(min(x_from, x_to), max(x_from, x_to), h_cuts(y))
            if widest > hi - lo - 4:
                warnings.append(f"edge {name}: label {e['label'][0]!r} may be too long for the arrow")
            mid = (lo + hi) / 2
            below = e["label_side"] == "below"
            first_y = y + 16 if below else y - 7
            second_y = y + 30 if below else y + 16
            for part, ty in zip(e["label"], (first_y, second_y)):
                out_labels.append(
                    f'<text class="{label_cls}" x="{_fmt(mid)}" y="{_fmt(ty)}" '
                    f'text-anchor="middle">{escape(part)}</text>'
                )
            grow(mid - widest / 2, y - 18, mid + widest / 2, y + 32)
        else:
            (y_from, y_to), x = vertical
            lo, hi = _free_span(min(y_from, y_to), max(y_from, y_to), v_cuts(x))
            mid = (lo + hi) / 2
            left = e["label_side"] == "left"
            tx = x - 9 if left else x + 9
            anchor = "end" if left else "start"
            lines = len(e["label"])
            for n, part in enumerate(e["label"]):
                ty = mid + 4 + (n - (lines - 1) / 2) * 14
                out_labels.append(
                    f'<text class="{label_cls}" x="{_fmt(tx)}" y="{_fmt(ty)}" '
                    f'text-anchor="{anchor}">{escape(part)}</text>'
                )
            grow(tx - widest if left else tx, mid - 14, tx if left else tx + widest, mid + 14)

    for node in nodes.values():
        rx = NODE_H / 2 if node["kind"] == "actor" else 6
        out_nodes.append(
            f'<rect class="d-node d-node--{node["kind"]}" x="{_fmt(node["x"])}" y="{_fmt(node["y"])}" '
            f'width="{NODE_W}" height="{NODE_H}" rx="{_fmt(rx)}"/>'
        )
        label_y = node["cy"] - 3 if node["sub"] else node["cy"] + 5
        out_nodes.append(
            f'<text class="d-node-label" x="{_fmt(node["cx"])}" y="{_fmt(label_y)}" '
            f'text-anchor="middle">{escape(node["label"])}</text>'
        )
        if node["sub"]:
            out_nodes.append(
                f'<text class="d-node-sub" x="{_fmt(node["cx"])}" y="{_fmt(node["cy"] + 14)}" '
                f'text-anchor="middle">{escape(node["sub"])}</text>'
            )

    # ---- text alternative ------------------------------------------------
    sentences = []
    for e in edges:
        verb = "exchanges data with" if e["both"] else "sends to"
        what = f' ({", ".join(e["label"])})' if e["label"] else ""
        sentences.append(f'{e["a"]["label"]} {verb} {e["b"]["label"]}{what}.')
    for g in groups:
        if g["label"]:
            inside = [n["label"] for n in nodes.values()
                      if g["x0"] <= n["x"] and n["x"] + NODE_W <= g["x1"]
                      and g["y0"] <= n["y"] and n["y"] + NODE_H <= g["y1"]]
            sentences.append(f'{g["label"]} contains {", ".join(inside)}.')
    desc = " ".join(sentences)

    vx, vy = bounds[0] - MARGIN, bounds[1] - MARGIN
    vw, vh = bounds[2] - bounds[0] + 2 * MARGIN, bounds[3] - bounds[1] + 2 * MARGIN
    svg = (
        f'<svg class="diagram" xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-labelledby="{uid}-title {uid}-desc" viewBox="{_fmt(vx)} {_fmt(vy)} {_fmt(vw)} {_fmt(vh)}" '
        f'width="{_fmt(vw)}" height="{_fmt(vh)}">'
        f'<title id="{uid}-title">{escape(title)}</title>'
        f'<desc id="{uid}-desc">{escape(desc)}</desc>'
        + "".join(out_groups) + "".join(out_edges) + "".join(out_nodes) + "".join(out_labels)
        + "</svg>"
    )
    return svg, warnings
