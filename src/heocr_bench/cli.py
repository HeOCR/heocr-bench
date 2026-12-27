"""Entry point for heocr-bench."""

import argparse
from importlib.metadata import version
import json
import sys
from pathlib import Path

from . import external, open_sets
from .data import load_carriers, load_submission, split_descriptor
from .metrics import LANES
from .scoring import replay_comparison, score_submission


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments[:1] == ["reproduce"]:  # run a listed system on an external set (src/heocr_bench/reproduce.py)
        from . import reproduce

        return reproduce.main(arguments[1:])
    if arguments[:1] == ["submission"]:  # check or score a leaderboard submission file (src/heocr_bench/submission.py)
        from . import submission

        return submission.main(arguments[1:])
    parser = argparse.ArgumentParser(prog="heocr-bench", description=__doc__,
                                     epilog="Also: heocr-bench submission check|score FILE (a leaderboard submission file) and "
                                            "heocr-bench reproduce --help (run a listed system on a public set).")
    parser.add_argument("--version", action="version", version=version("heocr-bench"))
    commands = parser.add_subparsers(dest="command", required=True)
    for name, description in (("score", "Score one complete submission"),
                              ("replay", "Reproduce the ten-reader v0 comparison")):
        command = commands.add_parser(name, help=description)
        command.add_argument("--set", dest="set_id", required=True)
        command.add_argument("--split", default="test")
        command.add_argument("--preds", type=Path, required=True)
        command.add_argument("--data", type=Path, help="Use a local copy of the same pinned public bundle")
    units = commands.add_parser("units", help="List a public set's unit ids and where each input is")
    units.add_argument("--set", dest="set_id", required=True, choices=["p-mod-open-v0", *open_sets.external_ids()])
    units.add_argument("--data", type=Path, help="Use a local copy of the upstream files at the pinned revision")
    external.add_command(commands)
    args = parser.parse_args(argv)
    if args.command == "external":
        return external.run(args, parser)
    try:
        if args.command == "units":
            if args.set_id == "p-mod-open-v0":  # its own bundle: the manifest is read, never a reference
                from .reproduce import pmod_inputs

                root = args.data.resolve(strict=True) if args.data is not None else None
                rows = [{"id": row["id"], "document": row["pmod_path"], "sha256": row["sha256"]} for row in pmod_inputs(root)[1]]
            else:
                rows = open_sets.unit_inputs(args.set_id, args.data)
            for row in rows:
                print(json.dumps(row, ensure_ascii=False, sort_keys=True))
            return None
        descriptor = split_descriptor(args.set_id, args.split)
        if descriptor.get("family") == "external":
            if args.command != "score":
                raise ValueError("Replay is only for P-mod-open v0")
            result = open_sets.report(args.set_id, args.preds, args.data)
            result.update(set=args.set_id, split=args.split, scorer_version=version("heocr-bench"))
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False))
            return None
        carriers = load_carriers(descriptor, args.data)
        if args.command == "score":
            result = score_submission(carriers, load_submission(args.preds, carriers))
            view = descriptor["headline_view"]
            result["headline"] = {"metric": "micro_page_cer", "view": view,
                                  "value": result["views"][view]["pooled"]["page_cer"]}
        else:
            lanes = {lane: load_submission(args.preds / lane, carriers) for lane in LANES}
            result = replay_comparison(carriers, lanes)
    except (OSError, ImportError, UnicodeError, ValueError, KeyError) as exc:
        parser.exit(2, f"heocr-bench: {exc}\n")
    result.update(set=args.set_id, split=args.split, manifest_sha256=descriptor["manifest_sha256"],
                  normalization=descriptor["normalization"], scorer_version=version("heocr-bench"))
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False))
