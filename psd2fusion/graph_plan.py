"""Read-only layout audit of a PSD2Fusion-generated comp (not a host interpreter)."""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import re

from .arrange_layout import _edge_kind, arrange_text, parse


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _layers(node):
    values = node.audit["values"]
    order = re.fullmatch(
        r"\s*Value\s*=\s*ScriptVal\s*\{\s*\{\s*\[0\]\s*=\s*(\d+(?:\s*,\s*\d+)*)\s*\}\s*\}\s*,?\s*",
        values.get("LayerOrder", ""),
    )
    report = {"node": node.name, "status": "unresolved", "bottom_to_top": None}
    if not order:
        return report
    ids = [int(v) for v in order.group(1).split(",")]
    pins = node.audit["layer_pins"]
    declared = {int(pin.split(".")[0][5:]) for pin in pins}
    declared.update(int(m[1]) for key in values if (m := re.fullmatch(r"Layer(?:Name|Enabled)(\d+)", key)))
    if not all(ids) or len(ids) != len(set(ids)) or len(pins) != len(set(pins)) or not declared.issubset(ids):
        return report
    sources = defaultdict(list)
    for source, pin in node.audit["input_links"]:
        sources[pin].append(source)
    layers = []
    for n in ids:
        linked = sources[f"Layer{n}.Foreground"]
        if len(linked) > 1:
            return report
        enabled = re.fullmatch(r"\s*Value\s*=\s*([01])\s*,?\s*", values.get(f"LayerEnabled{n}", ""))
        label = re.fullmatch(r'\s*Value\s*=\s*("(?:\\.|[^"\\])*")\s*,?\s*', values.get(f"LayerName{n}", ""))
        try:
            name = json.loads(label[1]) if label else None
        except ValueError:
            name = None
        layers.append({
            "layer_id": n, "source": linked[0] if linked else None, "layer_name": name,
            "static_enabled": enabled[1] == "1" if enabled else None,
        })
    return {"node": node.name, "status": "declared_static_order", "bottom_to_top": layers}


def _audit(nodes):
    boundaries = {}
    container_owners = {}
    # parse() enumerates parents before descendants; actual wires may refer
    # directly to internal tool names instead of passing through the proxy.
    for name, node in nodes.items():
        owners = container_owners.get(node.parent, frozenset())
        if node.reg in {"GroupOperator", "MacroOperator"}:
            owners = owners | {name}
            boundaries[name] = {
                "node": name, "scope": node.parent, "kind": node.reg,
                "external_input_links": 0, "external_output_links": 0,
                "declared_input_proxies": len(node.audit["proxy_inputs"]),
                "declared_output_sources": len(node.outputs),
                "action": "preserve",
            }
        container_owners[name] = owners
    outgoing = defaultdict(list)
    masks, cross_boundary = [], []
    for name, node in nodes.items():
        receivers = container_owners[name]
        for source, pin in node.audit["input_links"]:
            outgoing[source].append({"target": name, "pin": pin})
            senders = container_owners.get(source, frozenset())
            crossed_in, crossed_out = receivers - senders, senders - receivers
            for group in crossed_in:
                boundaries[group]["external_input_links"] += 1
            for group in crossed_out:
                boundaries[group]["external_output_links"] += 1
            edge = {"source": source, "target": name, "pin": pin}
            if crossed_in or crossed_out:
                cross_boundary.append({**edge, "enters": sorted(crossed_in), "exits": sorted(crossed_out)})
            if _edge_kind(pin) == "mask":
                masks.append(edge)
    for name, group in boundaries.items():
        node = nodes[name]
        note = node.audit["folder_label"] or ""
        if node.reg == "MacroOperator":
            role = "declared_macro"
        elif note.startswith("PSD pass-through folder: ") and group["external_input_links"]:
            role = "psd_backdrop_boundary"
        elif note.startswith("PSD folder: ") and not group["external_input_links"] and not group["declared_input_proxies"]:
            role = "psd_isolation_boundary"
        else:
            role = "unclassified_group"
        group["role"] = role
    return {
        "boundaries": list(boundaries.values()),
        "multi_merges": [_layers(n) for n in nodes.values() if n.reg == "MultiMerge"],
        "shared_sources": [{"source": source, "consumers": links} for source, links in outgoing.items()
                           if len({edge["target"] for edge in links}) > 1],
        "mask_links": masks, "cross_boundary_links": cross_boundary,
    }


def plan_text(source):
    """Return a layout plan receipt; no file writes, host calls or runtime guarantees."""
    source_nodes, scopes = parse(source, audit=True)
    proposed, receipt = arrange_text(source)  # existing non-layout byte guard
    if not receipt.get("scopes"):
        raise ValueError("Plan not supported for annotation-only layouts; no candidate written")
    audit = _audit(source_nodes)
    candidate_nodes, _ = parse(proposed)
    changes = [{
        "node": name, "scope": node.parent,
        "before": list(node.old), "proposed": list(candidate_nodes[name].old),
    } for name, node in source_nodes.items() if node.old != candidate_nodes[name].old]
    for scope in receipt["scopes"]:
        names = scopes[scope["scope"]]
        occupied = Counter(source_nodes[name].old for name in names)
        scope["overlapping_positions_before"] = sum(n - 1 for n in occupied.values())
    review = []
    if any(s["overlapping_positions"] or s["expanded_rectangle_overlaps"] for s in receipt["scopes"]):
        review.append("candidate_overlap")
    if any(s["crossings_after"] > s["crossings_before"] for s in receipt["scopes"]):
        review.append("crossings_increase")
    if any(s["wire_L1_after"] > s["wire_L1_before"] for s in receipt["scopes"]):
        review.append("wire_length_increase")
    if any(m["status"] == "unresolved" for m in audit["multi_merges"]):
        review.append("unresolved_layer_order")
    return {
        "schema": "psd2fusion.layer-stack-plan.v1", "mode": "dry_run",
        "action": "layout_only", "writes": False,
        "source_sha256": _sha(source), "proposed_sha256": _sha(proposed),
        "review": review, "placements": changes, "layout": receipt, **audit,
    }
