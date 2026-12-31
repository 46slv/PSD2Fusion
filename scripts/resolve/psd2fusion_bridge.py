"""Thin command-line bridge used by the Resolve/Fusion launcher.

The converter remains in :mod:`psd2fusion`; this file only makes the repository
importable when Resolve starts Python from an arbitrary working directory.

The ``--request`` form is intentionally small: the Resolve Lua script passes
only an ASCII temporary-file path through the Windows shell and the actual PSD
and output paths travel as UTF-8 JSON.  This keeps Unicode Windows paths out of
``cmd.exe`` argument parsing while preserving the direct positional CLI for
manual use and diagnostics.
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Optional, Sequence, Tuple


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from psd2fusion.practical_arranged import convert_arranged  # noqa: E402
from psd2fusion.relink import relink  # noqa: E402
from psd2fusion.arrange_layout import arrange_file  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="psd2fusion-bridge",
        description="Run the PSD2Fusion converter from Resolve/Fusion.",
    )
    parser.add_argument("psd", nargs="?", help="source PSD file")
    parser.add_argument("--output", help="output directory")
    parser.add_argument(
        "--request",
        help="UTF-8 JSON request file containing psd, output, result, optional force",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="compatibility argument (ignored)",
    )
    return parser


def _load_request(request_path: str) -> Tuple[str, str, Optional[str], bool]:
    with open(request_path, "r", encoding="utf-8") as handle:
        request: Any = json.load(handle)
    if not isinstance(request, dict):
        raise ValueError("bridge request must be a JSON object")

    psd = request.get("psd")
    output = request.get("output")
    result = request.get("result")
    force = request.get("force", False)
    if not isinstance(psd, str) or not psd:
        raise ValueError("bridge request field 'psd' must be a non-empty string")
    if not isinstance(output, str) or not output:
        raise ValueError("bridge request field 'output' must be a non-empty string")
    if result is not None and not isinstance(result, str):
        raise ValueError("bridge request field 'result' must be a string")
    if not isinstance(force, bool):
        raise ValueError("bridge request field 'force' must be a boolean")
    return psd, output, result, force


def _arguments(parser: argparse.ArgumentParser, args: argparse.Namespace) -> Tuple[str, str, Optional[str], bool]:
    if args.request:
        if args.psd is not None or args.output is not None:
            parser.error("--request cannot be combined with a PSD positional argument or --output")
        return _load_request(args.request)
    if args.psd is None or args.output is None:
        parser.error("a PSD positional argument and --output are required unless --request is used")
    return args.psd, args.output, None, bool(args.force)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        psd, output, result, force = _arguments(parser, args)
    except Exception as exc:
        print("PSD2FUSION_PHASE=bridge_request", file=sys.stderr)
        print("psd2fusion: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 2

    print("PSD2FUSION_PHASE=converter_start", file=sys.stderr)
    try:
        rec = convert_arranged(psd, output, graph_style="sectioned")
        d = Path(rec["output"])
        relinked_path = relink(d)
        receipt = arrange_file(relinked_path, d / (relinked_path.stem + "-arranged.comp"), version_fallback=True)
        arranged_comp = receipt["output"]
        nodes = int(receipt["nodes"])
        status = rec.get("status", "converted")
    except Exception as exc:
        print("PSD2FUSION_PHASE=converter_failed", file=sys.stderr)
        print("psd2fusion: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 2

    # Use the relinked arranged comp (not convert_arranged's non-relinked one).

    output_abs = str(Path(rec["output"]).resolve())
    arranged_abs = str(Path(arranged_comp).resolve())
    result_obj = {
        "status": status,
        "output": output_abs,
        "arranged_comp": arranged_abs,
        "nodes": nodes,
        "relinked": True,
    }
    # try to get nodes from receipt of convert_arranged
    if "layout_position_only" in rec:
        result_obj["layout_position_only"] = rec["layout_position_only"]

    print("PSD2FUSION_PHASE=converter_complete", file=sys.stderr)
    print(json.dumps(result_obj, ensure_ascii=False, indent=2, sort_keys=True))

    if result:
        lines = [
            "status=%s" % status,
            "output=%s" % output_abs,
            "arranged_comp=%s" % arranged_abs,
            "nodes=%d" % nodes,
        ]
        Path(result).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
