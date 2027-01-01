import hashlib
import json
import subprocess
import sys

import pytest

from psd2fusion.arrange_layout import _normal_layout_bytes, arrange_text, parse
from psd2fusion.fusion_comp import _Source, _group_operator, _indent, _input_connection, _input_value, _simple_tool
from psd2fusion.graph_plan import plan_text


def _tool(name, reg, inputs=(), xy=(0, 0)):
    return _simple_tool(name, reg, inputs, "", *xy)


def _link(pin, source, output="Output"):
    return _input_connection(pin, _Source(source, output))


def _comp(*tools):
    return "Composition {\n\tTools = ordered() {\n" + _indent("\n".join(tools), "\t\t") + "\n\t},\n}\n"


def _fixture():
    canvas = _tool("Canvas", "Background", xy=(330, 1000))
    matte = _tool("SharedMatte", "Bitmap", xy=(960, 1000))
    lake = _tool("Lake", "Loader", xy=(-910, -1000))
    mist = _tool("Mist", "Blur", [_link("Input", "Lake"), _link("EffectMask", "SharedMatte", "Mask")])
    folders = [
        _group_operator("FolderGroup1", [_tool("IsolatedCel", "Loader")], _Source("IsolatedCel"),
                        'PSD folder: Characters/"Face"', 0, 0),
        _group_operator("FolderGroup2",
                        [_tool("InnerBlur", "Blur", [_link("Input", "Canvas"), _link("EffectMask", "SharedMatte", "Mask")])],
                        _Source("InnerBlur"), "PSD pass-through folder: Atmos", 0, 0, _Source("InnerBlur", "Input")),
        _group_operator("Unknown", [_tool("UnknownCel", "Loader")], _Source("UnknownCel"),
                        "Not a generated PSD folder label", 0, 0),
    ]
    stack = _tool("Stack", "MultiMerge", [
        _link("Background", "Canvas"),
        _input_value("LayerOrder", "ScriptVal { { [0] = 3, 1, 2 } }"),
        _link('["Layer1.Foreground"]', "Mist"),
        _link('["Layer2.Foreground"]', "IsolatedCel"),
        _link('["Layer3.Foreground"]', "InnerBlur"),
        _input_value("LayerName1", '"Mist"'),
        _input_value("LayerEnabled1", "0"),
        _input_value("LayerEnabled3", "1"),
    ], xy=(-900, -1000))
    end = _tool("FinalMerge", "Merge", [_link("Background", "Stack"), _link("Foreground", "UnknownCel")], xy=(900, -800))
    out = _tool("MediaOut1", "MediaOut", [_link("Input", "FinalMerge")], xy=(-500, 900))
    orphan = _tool("Orphan", "Loader", xy=(330, 1000))
    return _comp(canvas, matte, lake, mist, *folders, stack, end, out, orphan)


def test_static_layer_and_usage_audit():
    plan = plan_text(_fixture())
    stack, = plan["multi_merges"]
    assert stack["status"] == "declared_static_order"
    assert [(x["layer_id"], x["source"], x["static_enabled"]) for x in stack["bottom_to_top"]] == [
        (3, "InnerBlur", True), (1, "Mist", False), (2, "IsolatedCel", None),
    ]
    assert stack["bottom_to_top"][1]["layer_name"] == "Mist"
    boundaries = {g["node"]: g for g in plan["boundaries"]}
    assert {n: (g["role"], g["action"]) for n, g in boundaries.items()} == {
        "FolderGroup1": ("psd_isolation_boundary", "preserve"),
        "FolderGroup2": ("psd_backdrop_boundary", "preserve"),
        "Unknown": ("unclassified_group", "preserve"),
    }
    # InstanceInput is a port declaration, not another image edge.
    backdrop = boundaries["FolderGroup2"]
    assert (backdrop["external_input_links"], backdrop["external_output_links"], backdrop["declared_input_proxies"]) == (2, 1, 1)
    assert boundaries["FolderGroup1"]["external_output_links"] == 1
    assert {"source": "InnerBlur", "target": "Stack", "pin": "Layer3.Foreground",
            "enters": [], "exits": ["FolderGroup2"]} in plan["cross_boundary_links"]
    assert [m["target"] for m in plan["mask_links"]] == ["Mist", "InnerBlur"]
    shared = {link["source"]: link["consumers"] for link in plan["shared_sources"]}
    assert {e["target"] for e in shared["SharedMatte"]} == {"Mist", "InnerBlur"}


def test_candidate_layout_preserves_processing_bytes():
    src = _fixture()
    proposed, receipt = arrange_text(src)
    assert proposed != src and receipt["position_only"]
    assert _normal_layout_bytes(src) == _normal_layout_bytes(proposed)
    plan = plan_text(src)
    assert plan["proposed_sha256"] == hashlib.sha256(proposed.encode("utf8")).hexdigest()
    root = plan["layout"]["scopes"][0]
    assert root["main_rail"] == ["Canvas", "Stack", "FinalMerge", "MediaOut1"]
    assert root["overlapping_positions_before"] > 0
    assert root["wire_L1_after"] < root["wire_L1_before"]
    assert all(s["overlapping_positions"] == s["expanded_rectangle_overlaps"] == 0 for s in plan["layout"]["scopes"])
    new, _ = parse(proposed)
    assert new["Orphan"].old[1] > new["Stack"].old[1]
    assert len(plan["placements"]) == plan["layout"]["changed_positions"]
    assert {v["node"]: tuple(v["proposed"]) for v in plan["placements"]}["Orphan"] == new["Orphan"].old
    assert plan == plan_text(src)


@pytest.mark.parametrize("order", ["Expression = \"time\"", "Value = ScriptVal { { [0] = 3, 3 } }",
                                   "Value = ScriptVal { { [0] = 3, 1 } }"])
def test_unrecognized_order_is_not_guessed(order):
    src = _fixture().replace("Value = ScriptVal { { [0] = 3, 1, 2 } }", order)
    plan = plan_text(src)
    stack, = plan["multi_merges"]
    assert stack["bottom_to_top"] is None
    assert "unresolved_layer_order" in plan["review"]


def test_annotation_only_layout_rejects_plan():
    note = ('Label = Underlay {\n\tInputs = { Comments = Input { Value = "PSD folder: Character", }, },'
            '\n\tViewInfo = UnderlayInfo { Pos = { 0, 0 }, Size = { 100, 100 } },\n},')
    with pytest.raises(ValueError, match="annotation-only"):
        plan_text(_comp(_tool("Canvas", "Background"), note))


def test_annotation_shape_only_when_clean():
    note = ('Label = Underlay {\n\tInputs = { Comments = Input { Value = "PSD folder: Character", }, },'
            '\n\tViewInfo = UnderlayInfo { Pos = { 0, 0 }, Size = { 100, 100 } },\n},')
    src = _comp(
        _tool("Canvas", "Background", xy=(-430, 100)), _tool("Character", "Loader", xy=(0, 20)),
        _tool("Stack", "MultiMerge", [_link("Background", "Canvas"), _link('["Layer1.Foreground"]', "Character"),
                                      _input_value("LayerOrder", "ScriptVal { { [0] = 1 } }")], xy=(120, 100)),
        _tool("MediaOut1", "MediaOut", [_link("Input", "Stack")], xy=(350, 100)), note,
    )
    plan = plan_text(src)
    new, _ = arrange_text(src)
    assert plan["layout"]["folder_underlays"] == 1
    assert plan["boundaries"] == []
    assert _normal_layout_bytes(src, clean_annotations=True) == _normal_layout_bytes(new, clean_annotations=True)


def test_cli_plan_does_not_touch_directory(tmp_path):
    source = tmp_path / "shot.comp"
    source.write_text(_fixture(), encoding="utf8")
    before = source.read_bytes()
    cmd = [sys.executable, "-m", "psd2fusion.arrange_layout", str(source), "--plan"]
    completed = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf8")
    assert not json.loads(completed.stdout)["writes"]
    denied = subprocess.run(cmd + ["--output", str(tmp_path / "not-created.comp")], capture_output=True, text=True)
    assert denied.returncode == 2
    assert "--plan does not accept --output" in denied.stderr
    assert list(tmp_path.iterdir()) == [source]
    assert source.read_bytes() == before

def test_nested_group_and_macro_are_never_flattened():
    inside = _group_operator("FolderGroup2", [_tool("Cel", "Loader")], _Source("Cel"),
                             "PSD folder: Actors/Cel", 0, 0)
    container = _group_operator("FolderGroup1", [inside], _Source("Cel"), "PSD folder: Actors", 0, 0)
    macro = _group_operator("Sealed", [_tool("Finish", "Blur", [_link("Input", "Cel")])], _Source("Finish"),
                            "Reusable lighting", 0, 0, _Source("Finish", "Input")).replace("Sealed = GroupOperator", "Sealed = MacroOperator")
    src = _comp(container, macro, _tool("MediaOut1", "MediaOut", [_link("Input", "Finish")], xy=(100, 100)))
    plan = plan_text(src)
    assert [n["role"] for n in plan["boundaries"]] == ["psd_isolation_boundary", "psd_isolation_boundary", "declared_macro"]
    assert {"source": "Cel", "target": "Finish", "pin": "Input",
            "enters": ["Sealed"], "exits": ["FolderGroup1", "FolderGroup2"]} in plan["cross_boundary_links"]
    assert all(g["action"] == "preserve" for g in plan["boundaries"])
    assert _normal_layout_bytes(src) == _normal_layout_bytes(arrange_text(src)[0])
