"""Public external Hebrew OCR sets, fetched from their upstream sources at pinned revisions.

Each registered set names its upstream source (a GitHub repository or a Hugging Face dataset), a 40-hex
revision, and the SHA-256 of every file the scorer reads. The scorer fetches those files at that revision
(or reads a local copy of the same paths with ``--data``), checks every hash, rebuilds the canonical unit
manifest and checks its hash, then scores one complete submission. Nothing from a set is vendored here.

Metrics (rates are fractions):
  ours   micro CER: NFKC, then the registered ``line_fold_v1`` normalisation (``metrics.normalize``) on both
         sides; character edits pooled over units, divided by pooled reference characters.
  owner  the set's own published metric where it has one, computed by the owner's pinned code.
  OmniParseBench is a pass/fail test set: its metric is the pass count of the selected tests, not a CER.
"""

import ast
import base64
from collections import Counter
from functools import lru_cache
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from importlib import metadata
from importlib.resources import files
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
import types
import unicodedata
import warnings
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from rapidfuzz.distance import Levenshtein

from .metrics import FOLDS, PROFILE_SHA, normalize


PROTOCOL = "open-external-v1"
MANIFEST_SCHEMA = "heocr.bench.open-manifest.v1"
USER_AGENT = "research-crawler/1.0"
CELLS = "heocr-cell-delimited"
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
HEBREW_LETTER = re.compile(r"[א-ת]")
GITHUB = "https://github.com/"
HUGGING_FACE = "https://huggingface.co/datasets/"
CHUNK = 1 << 20


@dataclass(frozen=True)
class Unit:
    """One scored unit. ``reference`` is never printed or logged; ``source`` says where its input is."""
    id: str
    reference: str | None
    source: dict
    extra: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- registry and manifest

def registry():
    from . import data

    return data.registry()


def external_ids():
    return sorted(key for key, entry in registry()["sets"].items()
                  if entry["splits"].get("test", {}).get("family") == "external")


def descriptor(set_id, split="test"):
    try:
        entry = registry()["sets"][set_id]["splits"][split]
    except KeyError as exc:
        raise ValueError(f"Unknown set or split: {set_id}/{split}") from exc
    if entry.get("family") != "external":
        raise ValueError(f"{set_id} is not an external open set")
    check_descriptor(entry)
    return entry


def check_descriptor(entry):
    if (entry.get("reference_access") != "public" or entry.get("protocol") != PROTOCOL
            or entry.get("normalization") != "line_fold_v1" or entry.get("normalization_source_sha256") != PROFILE_SHA):
        raise ValueError("Unsupported registered scoring protocol")
    if not re.fullmatch(r"[0-9a-f]{40}", entry.get("revision", "")) or not entry.get("files"):
        raise ValueError("The set needs a full revision and file pins")
    if entry.get("metric") not in ("micro_cer", "test_pass"):
        raise ValueError("Unknown registered metric")


def canonical_manifest(set_id, entry, units, tests=None):
    """The documented canonical manifest: its SHA-256 is the registry's ``manifest_sha256``."""
    body = {"schema": MANIFEST_SCHEMA, "set": set_id, "source": entry["source"], "revision": entry["revision"],
            "files": dict(sorted(entry["files"].items())), "units": sorted(unit.id for unit in units)}
    if tests is not None:
        body["tests"] = sorted(tests)
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def manifest_sha256(set_id, entry, units, tests=None):
    return sha256(canonical_manifest(set_id, entry, units, tests)).hexdigest()


def file_id(text):
    """A unit id usable as a file name: '/' becomes '__', any other character outside [A-Za-z0-9._-] becomes '_'."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", text.replace("/", "__"))


# --------------------------------------------------------------------------- fetching

def source_url(entry, path):
    source, revision = entry["source"], quote(entry["revision"], safe="")
    if source.startswith(GITHUB):
        return f"https://raw.githubusercontent.com/{source.removeprefix(GITHUB)}/{revision}/{quote(path)}"
    if source.startswith(HUGGING_FACE):
        return f"{source}/resolve/{revision}/{quote(path)}"
    raise ValueError("Unsupported upstream source")


def cache_root():
    base = os.environ.get("HEOCR_BENCH_CACHE")
    return Path(base) if base else Path.home() / ".cache" / "heocr-bench"


def file_sha256(path):
    digest = sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def safe_relative(name):
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or "\\" in name or not relative.parts:
        raise ValueError("Unsafe dataset asset path")
    return relative


def asset(entry, root, name):
    """The local path of one pinned file: under ``root`` when given, else fetched at the pin into the cache."""
    expected = entry["files"][name]
    relative = safe_relative(name)
    if root is not None:
        local = (root / relative).resolve(strict=True)
        if not local.is_relative_to(root):
            raise ValueError("Dataset asset leaves the supplied directory")
        if file_sha256(local) != expected:
            raise ValueError(f"SHA-256 mismatch: {name}")
        return local
    if entry.get("loader") in {"glotocr", "churro", "metatr"}:
        raise ValueError("This set requires a user-obtained local copy; pass --data after reviewing its terms")
    target = cache_root() / expected[:2] / expected
    if target.is_file() and file_sha256(target) == expected:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    request = Request(source_url(entry, name), headers={"User-Agent": USER_AGENT})
    digest = sha256()
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".part-")
    try:
        with os.fdopen(handle, "wb") as out:
            try:
                with urlopen(request, timeout=60) as response:
                    while chunk := response.read(CHUNK):
                        digest.update(chunk)
                        out.write(chunk)
            except HTTPError as exc:
                if exc.code in (401, 403):
                    raise ValueError(f"{name}: the upstream source is gated. Accept its terms, download revision "
                                     f"{entry['revision']} yourself and pass --data") from None
                raise
        if digest.hexdigest() != expected:
            raise ValueError(f"SHA-256 mismatch: {name}")
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def parquet_rows(path, columns):
    from pyarrow.parquet import read_table

    return read_table(path, columns=columns).to_pylist()


# --------------------------------------------------------------------------- owner code (pinned)

def pinned_definitions(path, wanted, space):
    """Execute only the named top-level definitions of a pinned file (functions, and assignments to those
    names, including item assignments), never the rest of the program."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))

    def target_name(node):
        while isinstance(node, ast.Subscript):
            node = node.value
        return node.id if isinstance(node, ast.Name) else None

    keep = [node for node in tree.body
            if (isinstance(node, ast.FunctionDef) and node.name in wanted)
            or (isinstance(node, ast.Assign) and len(node.targets) == 1 and target_name(node.targets[0]) in wanted)]
    found = {node.name if isinstance(node, ast.FunctionDef) else target_name(node.targets[0]) for node in keep}
    if found != set(wanted):
        raise ValueError(f"{Path(path).name}: pinned definitions not found")
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(path), "exec"), space)
    return space


def module_from(path, name):
    space = types.ModuleType(name)
    space.__file__ = str(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)   # pinned upstream bytes, kept as published
        code = compile(Path(path).read_bytes(), str(path), "exec")
    exec(code, space.__dict__)
    return space


@contextmanager
def glotscript_stub():
    """GlotOCR's utils.py imports GlotScript for script detection only, which the CER never calls."""
    previous = sys.modules.get("GlotScript")
    stub = types.ModuleType("GlotScript")

    def sp(_text):
        raise RuntimeError("script detection is not part of the CER")

    stub.sp = sp
    sys.modules["GlotScript"] = stub
    try:
        yield
    finally:
        if previous is None:
            sys.modules.pop("GlotScript", None)
        else:
            sys.modules["GlotScript"] = previous


def vendored(entry, name):
    """A vendored owner file, checked against the upstream bytes pinned in the registry."""
    code = entry["owner_code"]
    resource = files("heocr_bench").joinpath(code["vendored"], name.rsplit("/", 1)[-1])
    raw = resource.read_bytes()
    if sha256(raw).hexdigest() != code["files"][name]:
        raise ValueError(f"vendored {name}: not the pinned upstream bytes")
    return raw


def glotocr_tools(entry):
    names = sorted(entry["owner_code"]["files"])
    with tempfile.TemporaryDirectory() as tmp, glotscript_stub():
        loaded = {}
        for name in names:
            path = Path(tmp) / name.rsplit("/", 1)[-1]
            path.write_bytes(vendored(entry, name))
            loaded[path.stem] = module_from(path, f"glotocr_{path.stem}")
    return loaded["utils"], loaded["configs"]


# --------------------------------------------------------------------------- loaders

def dictarashi(entry, root):
    rows = json.loads(asset(entry, root, "test-set/lines.json").read_bytes())
    units = []
    for row in rows:
        if not row["body"]:
            continue
        image = row["image"]
        key = f"{PurePosixPath(image).stem}-l{int(row['line'])}"
        units.append(Unit(key, row["text"], {"image": f"test-set/images/{image}", "bbox": row["bbox"]},
                          {"page": image}))
    return units


def glotocr(entry, root):
    path = asset(entry, root, "v1.0/Hebr_000.parquet")
    units = []
    for row in parquet_rows(path, ["id", "text"]):
        for style, column in (("plain", "img_plain"), ("old_document", "img_old_document")):
            units.append(Unit(f"{row['id']}.{style}", row["text"],
                              {"parquet": "v1.0/Hebr_000.parquet", "row_id": row["id"], "column": column},
                              {"sentence": row["id"]}))
    return units


def rivok(entry, root):
    group = entry["group"]
    units = []
    for row in read_jsonl(asset(entry, root, f"data/set-v1/{group}.jsonl")):
        if group == "lines_mixed_synth" and not HEBREW_LETTER.search(row["text"]):
            continue
        reference = " ".join(row["lines"]) if group == "pages" else row["text"]
        units.append(Unit(PurePosixPath(row["image"]).stem, reference, {"image": f"data/set-v1/{row['image']}"},
                          {"slice": row.get("slice"), "book": row.get("book")}))
    return units


def churro(entry, root):
    units = []
    for name in sorted(entry["files"]):
        rows = parquet_rows(asset(entry, root, name), ["dataset_id", "example_id", "main_language", "main_script",
                                                         "document_type", "cleaned_transcription"])
        for row in rows:
            if (row["main_language"], row["main_script"]) != ("Hebrew", "Hebrew"):
                continue
            units.append(Unit(file_id(f"{row['dataset_id']}/{row['example_id']}"), row["cleaned_transcription"],
                              {"parquet": name, "dataset_id": row["dataset_id"], "example_id": row["example_id"],
                               "column": "image"},
                              {"document_type": row["document_type"]}))
    return units


def metatr(entry, root):
    from pyarrow.parquet import read_table

    (name,) = entry["files"]
    table = read_table(asset(entry, root, name), columns=["dataset", "image", "text"])
    datasets = table.column("dataset").to_pylist()
    texts = table.column("text").to_pylist()
    paths = table.column("image").combine_chunks().field("path").to_pylist()
    return [Unit(file_id(PurePosixPath(paths[i]).stem), texts[i], {"parquet": name, "row": i, "column": "image"})
            for i, dataset in enumerate(datasets) if dataset == entry["subset"]]


def omniparse(entry, root):
    tests_module = omni_scorer(entry)[1]
    pages = {row["page_id"]: row for row in parquet_rows(asset(entry, root, "manifest.parquet"),
                                                          ["page_id", "document", "suite", "doc_path", "gt_path"])}
    units = []
    for name in sorted(entry["files"]):
        if not name.startswith("gold/"):
            continue
        page_id = PurePosixPath(name).stem
        page = pages[page_id]
        if page["gt_path"] != name:
            raise ValueError(f"{page_id}: the manifest names another gold file")
        gold = tests_module.parse(page_id, json.loads(asset(entry, root, name).read_bytes()))
        chosen = tuple(test for test in gold if "Hebr" in test.tags and test.test_type != "layout_kind")
        if not chosen or any(test.output_type != "html" for test in chosen):
            raise ValueError(f"{page_id}: no selected html tests")
        units.append(Unit(page_id, None, {"document": page["doc_path"]},
                          {"tests": chosen, "document": page["document"], "suite": page["suite"]}))
    return units


def hwlines(entry, root):
    """HeOCR Hebrew handwriting lines v1 (CC0): line images of one split and source type, and the text each writer was asked to copy.

    The registered set is the children's DEV lines only. Released HeOCR readers trained on the adult DEV lines."""
    units = []
    for row in read_jsonl(asset(entry, root, "metadata.jsonl")):
        if row["split"] != entry["use_split"] or row["source_type"] != entry["use_source_type"]:
            continue
        key = file_id(PurePosixPath(row["file_name"]).stem)
        units.append(Unit(key, row["text"], {"document": row["file_name"]}, {"source_type": row["source_type"]}))
    return units


LOADERS = {"hwlines": hwlines, "dictarashi": dictarashi, "glotocr": glotocr, "rivok": rivok, "churro": churro, "metatr": metatr,
           "omniparse": omniparse}


def load_units(set_id, entry, data_dir=None):
    root = data_dir.resolve(strict=True) if data_dir is not None else None
    units = LOADERS[entry["loader"]](entry, root)
    ids = [unit.id for unit in units]
    if len(set(ids)) != len(ids) or not all(SAFE_ID.fullmatch(key) for key in ids):
        raise ValueError("Unit ids repeat or are not file-name safe")
    if len(units) != entry["units"]:
        raise ValueError(f"Expected {entry['units']} units, found {len(units)}")
    tests = [test.id for unit in units for test in unit.extra["tests"]] if entry["metric"] == "test_pass" else None
    if tests is not None and (len(tests) != entry["tests"] or len(set(tests)) != len(tests)):
        raise ValueError(f"Expected {entry['tests']} distinct tests, found {len(tests)}")
    if manifest_sha256(set_id, entry, units, tests) != entry["manifest_sha256"]:
        raise ValueError("Canonical manifest SHA-256 differs from the registry")
    return units


# --------------------------------------------------------------------------- scoring

def ours(text):
    return normalize(unicodedata.normalize("NFKC", text), FOLDS)


def micro_cer(units, answers):
    chars = edits = 0
    for unit in units:
        ref, hyp = ours(unit.reference), ours(answers[unit.id])
        chars += len(ref)
        edits += Levenshtein.distance(ref, hyp)
    if not chars:
        raise ValueError("no reference characters under line_fold_v1")
    return {"carriers": len(units), "chars": chars, "edits": edits}


def pooled(pairs, normalise, distance, length=len):
    edits = chars = 0
    for reference, answer in pairs:
        gold, pred = normalise(reference), normalise(answer)
        edits += distance(pred, gold)
        chars += length(gold)
    return edits / chars


def owner_dictarashi(entry, root, units, answers):
    space = pinned_definitions(asset(entry, root, "evaluate.py"), {"NIKUD", "CONTROL", "QUOTES", "norm", "lev"},
                               {"re": re, "unicodedata": unicodedata})
    norm, lev = space["norm"], space["lev"]
    return pooled(((u.reference, answers[u.id]) for u in units), lambda t: norm(t, "letters"), lev)


def owner_glotocr(entry, root, units, answers):
    utils, configs = glotocr_tools(entry)
    values = [utils.cer(configs.extract_default(answers[u.id]), utils.normalize_text(u.reference)) for u in units]
    return sum(values) / len(values)


RIVOK_NAMES = {"lev", "OB_FOLD", "OB_BIDI", "ob_norm", "PG_FOLD", "PG_BIDI", "pg_norm"}


def owner_rivok(entry, root, units, answers):
    group = entry["group"]
    if group == "lines_mixed_synth":
        text = module_from(asset(entry, root, "scoring/hmb/text.py"), "rivok_hmb_text")
        if any(u.extra["slice"] == "nums_only" for u in units):
            raise ValueError("a mixed line without a Hebrew letter was selected")
        return pooled(((u.reference, answers[u.id]) for u in units), text.norm, text.lev,
                      lambda gold: max(1, len(gold)))
    import html

    space = pinned_definitions(asset(entry, root, "scoring/score.py"), RIVOK_NAMES,
                               {"re": re, "unicodedata": unicodedata, "html": html, "Counter": Counter})
    if group == "lines_oldbooks":
        return pooled(((u.reference, answers[u.id]) for u in units), space["ob_norm"], space["lev"])
    fold = space["PG_FOLD"]
    edits = chars = 0
    for unit in units:
        gold = space["pg_norm"](unit.reference).translate(fold)
        pred = space["pg_norm"](" ".join(answers[unit.id].split("\n"))).translate(fold)
        edits += space["lev"](pred, gold)
        chars += len(gold)
    return edits / chars


def owner_churro(entry, root, units, answers):
    from .external import normalized_levenshtein

    values = [normalized_levenshtein(u.reference, answers[u.id]) for u in units]
    return sum(values) / len(values)


OWNERS = {"dictarashi": owner_dictarashi, "glotocr": owner_glotocr, "rivok": owner_rivok, "churro": owner_churro}


def omni_scorer(entry):
    want = entry["owner_scorer"]
    return checked_omni(want["package"], want["version"], want["wheel_sha256"])


@lru_cache(maxsize=None)
def checked_omni(package, version, wheel_sha256):
    """Require the hash-pinned wheel and check its installed package files against RECORD."""
    try:
        dist = metadata.distribution(package)
    except metadata.PackageNotFoundError:
        raise ValueError(f"Install {package}=={version} (install the pinned heocr-bench[omni] extra)") from None
    if dist.version != version:
        raise ValueError(f"{package} {dist.version} is installed; this set is graded with {version}")
    origin = json.loads(dist.read_text("direct_url.json") or "{}")
    digest = origin.get("archive_info", {}).get("hashes", {}).get("sha256")
    if digest != wheel_sha256:
        raise ValueError(f"{package}: reinstall using the hash-pinned heocr-bench[omni] extra")
    checked = 0
    for item in dist.files or ():
        if item.hash is None or not str(item).startswith("omni_parse_bench/"):
            continue
        digest = base64.urlsafe_b64encode(sha256(Path(dist.locate_file(item)).read_bytes()).digest())
        if digest.rstrip(b"=").decode() != item.hash.value:
            raise ValueError(f"{item}: installed bytes differ from the distribution record")
        checked += 1
    if not checked:
        raise ValueError(f"{package}: no recorded files to check")
    from omni_parse_bench.scorers.unit_tests import compare, tests

    return compare, tests


def omni_counts(entry, units, answers):
    compare = omni_scorer(entry)[0]
    tests = passed = 0
    for unit in units:
        text = answers[unit.id]
        prediction = {"html": text} if text.strip() else {}   # an empty answer has no output: its tests fail
        for verdict in compare.score(prediction, unit.extra["tests"]):
            tests += 1
            passed += verdict.result == "pass"
    return {"carriers": len(units), "tests": tests, "passed": passed}


def answers_of(submission, entry):
    metadata_, predictions = submission
    if entry["metric"] == "micro_cer" and metadata_.get("text_format") == CELLS:
        predictions = {key: text.replace(" | ", " ") for key, text in predictions.items()}
    return predictions


def score_units(set_id, entry, units, submission, data_dir=None):
    root = data_dir.resolve(strict=True) if data_dir is not None else None
    answers = answers_of(submission, entry)
    view = entry["headline_view"]
    if entry["metric"] == "test_pass":
        return {"metric": "test_pass", "view": view, **omni_counts(entry, units, answers), "owner_metric": None}
    counts = {"metric": "micro_cer", "view": view, **micro_cer(units, answers), "owner_metric": None}
    owner = entry.get("owner_metric")
    if owner:
        value = OWNERS[entry["loader"]](entry, root, units, answers)
        counts["owner_metric"] = {"name": owner["name"], "value": value}
    return counts


def score_set(set_id, preds_dir, data_dir=None):
    """Score one complete submission directory on a registered external set: ``(details, counts)``.

    ``details`` is the submission's parsed metadata.json. ``counts`` has the metric, the headline view, the
    pooled counts and the owner's metric (or None)."""
    from .data import load_submission

    entry = descriptor(set_id)
    data_dir = Path(data_dir) if data_dir is not None else None
    units = load_units(set_id, entry, data_dir)
    submission = load_submission(Path(preds_dir), {unit.id: unit for unit in units})
    return submission[0], score_units(set_id, entry, units, submission, data_dir)


def report(set_id, preds_dir, data_dir=None):
    """The CLI's JSON: counts, rates and the pins they were computed under."""
    from .data import load_submission

    entry = descriptor(set_id)
    data_dir = Path(data_dir) if data_dir is not None else None
    units = load_units(set_id, entry, data_dir)
    submission = load_submission(Path(preds_dir), {unit.id: unit for unit in units})
    counts = score_units(set_id, entry, units, submission, data_dir)
    result = {"metadata": submission[0], **counts, "source": entry["source"], "revision": entry["revision"],
              "manifest_sha256": entry["manifest_sha256"], "normalization": entry["normalization"],
              "unit": entry["unit"]}
    if counts["metric"] == "micro_cer":
        result["cer"] = counts["edits"] / counts["chars"]
    else:
        result["pass_rate"] = counts["passed"] / counts["tests"]
        result["failure_share"] = (counts["tests"] - counts["passed"]) / counts["tests"]
    if counts["owner_metric"]:
        result["owner_metric"]["definition"] = entry["owner_metric"]["definition"]
    return result


def unit_inputs(set_id, data_dir=None):
    """Where each unit's input is (no reference text): one JSON object per unit."""
    entry = descriptor(set_id)
    units = load_units(set_id, entry, Path(data_dir) if data_dir is not None else None)
    return [{**unit.source, "id": unit.id} for unit in units]
