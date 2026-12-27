"""The open leaderboard's fixed submission file: one JSON of a reader's outputs on one public set, checked and scored here.

A submission is ``heocr.submission.v1``. It is checked without reading any reference, then scored with the pinned scorer
of this package; the scorer's aggregate row is what a leaderboard shows. Only sets listed in ``SUBMISSION_SETS`` accept a
submission, because the outputs sit in a public pull request."""

from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile

from . import open_sets
from .data import load_carriers, load_submission, split_descriptor
from .scoring import score_submission

SCHEMA = "heocr.submission.v1"
ROW_SCHEMA = "heocr.board-row.v1"
# Sets whose public references and licence allow reader outputs to be committed to a public pull request. Adding a set
# needs its owner terms checked and the evaluation team's approval; held-out and sealed sets are never listed here.
SUBMISSION_SETS = ("p-mod-open-v0", "hw-lines-kids-dev-v1")
TEXT_FORMATS = ("plain", "heocr-cell-delimited")
READER_TYPES = ("open", "free-closed", "paid")
MAX_TEXT = 400_000
MAX_TOTAL = 24_000_000
MAX_SETTINGS = 4000
FIELDS = {"schema", "set", "reader", "settings", "text_format", "predictions"}
READER_FIELDS = {"name", "version", "license", "weights", "type", "url", "params"}
NAME = re.compile(r"[^\x00-\x1f\x7f<>]{1,80}")
URL = re.compile(r"https://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]{4,300}")
BAD_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def load(path):
    path = Path(path)
    data = path.read_bytes()
    if len(data) > MAX_TOTAL + 1_000_000:
        raise ValueError("The submission file is too large")
    try:
        submission = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"The submission is not UTF-8 JSON: {error}") from None
    return submission, sha256(canonical(submission).encode("utf-8")).hexdigest()


def check(submission, units=None):
    """Raise ``ValueError`` unless the file has the fixed shape. With ``units`` (the set's unit ids), also the exact roster."""
    if not isinstance(submission, dict) or set(submission) != FIELDS or submission["schema"] != SCHEMA:
        raise ValueError(f"A submission is a JSON object with exactly the fields {sorted(FIELDS)} and schema {SCHEMA}")
    if submission["set"] not in SUBMISSION_SETS:
        raise ValueError(f"Set {submission['set']!r} does not accept submissions; accepted: {', '.join(SUBMISSION_SETS)}")
    reader = submission["reader"]
    if not isinstance(reader, dict) or not {"name", "version", "license", "weights", "type"} <= set(reader) <= READER_FIELDS:
        raise ValueError("reader needs name, version, license, weights and type (url and params are optional)")
    for key in ("name", "version", "license"):
        if not isinstance(reader[key], str) or not NAME.fullmatch(reader[key]):
            raise ValueError(f"reader.{key} must be 1 to 80 printable characters")
    if reader["weights"] not in ("open", "closed") or reader["type"] not in READER_TYPES:
        raise ValueError(f"reader.weights is open or closed; reader.type is one of {', '.join(READER_TYPES)}")
    if "url" in reader and (not isinstance(reader["url"], str) or not URL.fullmatch(reader["url"])):
        raise ValueError("reader.url must be an https address")
    if "params" in reader and (not isinstance(reader["params"], dict) or len(canonical(reader["params"])) > 2000):
        raise ValueError("reader.params must be a small JSON object")
    settings = submission["settings"]
    if not isinstance(settings, str) or not 20 <= len(settings) <= MAX_SETTINGS or BAD_TEXT.search(settings):
        raise ValueError("settings must say, in 20 to 4,000 characters, how to rerun the system")
    if submission["text_format"] not in TEXT_FORMATS:
        raise ValueError(f"text_format is one of {', '.join(TEXT_FORMATS)}")
    predictions = submission["predictions"]
    if not isinstance(predictions, dict) or not predictions:
        raise ValueError("predictions maps each unit id to its text")
    total = 0
    for key, text in predictions.items():
        if not isinstance(text, str) or BAD_TEXT.search(text) or len(text) > MAX_TEXT:
            raise ValueError(f"{key}: the text must be a string of valid characters, at most {MAX_TEXT:,} long")
        total += len(text.encode("utf-8"))
    if total > MAX_TOTAL:
        raise ValueError("The outputs are larger than the 24 MB limit")
    if units is not None and set(predictions) != set(units):
        missing, extra = sorted(set(units) - set(predictions)), sorted(set(predictions) - set(units))
        raise ValueError(f"The unit roster differs. Missing {missing[:5]}{'...' if len(missing) > 5 else ''}. "
                         f"Extra {extra[:5]}{'...' if len(extra) > 5 else ''}")


def unit_ids(set_id, data_dir=None):
    if set_id == "p-mod-open-v0":
        return list(load_carriers(split_descriptor(set_id, "test"), data_dir))
    return [row["id"] for row in open_sets.unit_inputs(set_id, data_dir)]


def write_directory(submission, directory):
    """The submission as a heocr-bench directory: one ``<unit>.txt`` each and a ``metadata.json``."""
    directory = Path(directory)
    reader = submission["reader"]
    for key, text in submission["predictions"].items():
        (directory / f"{key}.txt").write_text(text, encoding="utf-8")
    (directory / "metadata.json").write_text(json.dumps({
        "reader": reader["name"], "version": reader["version"], "license": reader["license"], "weights": reader["weights"],
        "params": reader.get("params", {}), "text_format": submission["text_format"]}), encoding="utf-8")


def score(path, data_dir=None):
    """Check and score one submission file; return its board row (aggregates only, never a prediction or a reference)."""
    from importlib.metadata import version

    submission, digest = load(path)
    check(submission)
    set_id = submission["set"]
    data_dir = Path(data_dir) if data_dir is not None else None
    check(submission, unit_ids(set_id, data_dir))
    with tempfile.TemporaryDirectory(prefix="submission-") as folder:
        write_directory(submission, folder)
        if set_id == "p-mod-open-v0":
            descriptor = split_descriptor(set_id, "test")
            carriers = load_carriers(descriptor, data_dir)
            result = score_submission(carriers, load_submission(Path(folder), carriers))
            view = descriptor["headline_view"]
            pooled = result["views"][view]["pooled"]
            headline = {"metric": "micro_page_cer", "view": view, "value": pooled["page_cer"], "wer": pooled["wer"],
                        "carriers": pooled["carriers"], "chars": pooled["chars"], "edits": pooled["edits"]}
            pins = {"dataset": descriptor["dataset"], "revision": descriptor["revision"],
                    "manifest_sha256": descriptor["manifest_sha256"], "normalization": descriptor["normalization"]}
            strata = {name: {k: group.get(k) for k in ("carriers", "chars", "edits", "page_cer")}
                      for name, group in result["views"][view].items() if name != "pooled"}
        else:
            result = open_sets.report(set_id, folder, data_dir)
            headline = {"metric": result["metric"], "view": result["view"],
                        "value": result.get("cer", result.get("failure_share"))}
            pins = {"source": result["source"], "revision": result["revision"], "manifest_sha256": result["manifest_sha256"],
                    "normalization": result["normalization"]}
            strata = {}
    return {"schema": ROW_SCHEMA, "set": set_id, "reader": submission["reader"], "settings": submission["settings"],
            "text_format": submission["text_format"], "submission_sha256": digest, "headline": headline, "strata": strata,
            "pins": pins, "scorer": {"package": "heocr-bench", "version": version("heocr-bench")}}


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(prog="heocr-bench submission", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name, text in (("check", "Check the file's shape and its unit roster (no scoring)"),
                       ("score", "Check and score; print the board row")):
        command = sub.add_parser(name, help=text)
        command.add_argument("file", type=Path)
        command.add_argument("--data", type=Path, help="local copy of the pinned set")
        if name == "score":
            command.add_argument("--out", type=Path, help="write the row here instead of printing it")
    args = parser.parse_args(argv)
    try:
        if args.action == "check":
            submission, digest = load(args.file)
            check(submission, unit_ids(submission["set"], args.data) if submission.get("set") in SUBMISSION_SETS else None)
            print(f"ok {digest}")
        else:
            row = score(args.file, args.data)
            text = json.dumps(row, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
            if args.out:
                args.out.write_text(text, encoding="utf-8")
            else:
                print(text, end="")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f"heocr-bench submission: {error}\n")
    return None
