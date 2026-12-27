"""Run a listed system from its public release on one pinned external set and write a heocr-bench submission.

This module only reads: it takes the set's inputs (never its references), runs one system, and writes
``<unit-id>.txt``, ``metadata.json`` and ``read-seal.json``. Scoring is the separate ``heocr-bench score`` step.
The settings of each system are the ones of our published runs; an unlisted setting is not a published run."""

import hashlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from . import open_sets

SYSTEMS_FILE = Path(__file__).with_name("reproduce_systems.json")
USER_AGENT = open_sets.USER_AGENT


def systems():
    return json.loads(SYSTEMS_FILE.read_text(encoding="utf-8"))["systems"]


def listed(set_id):
    """The systems listed for ``set_id`` on the external-benchmarks page, each with how a reader can get it."""
    return json.loads(SYSTEMS_FILE.read_text(encoding="utf-8"))["listed"].get(set_id)


def sha(path):
    return open_sets.file_sha256(path)


# ------------------------------------------------------------------ inputs

MANIFEST_SETS = {"docatlas-hebrew", "hazefira-historical-press"}


def manifest_inputs(root):
    """Inputs of the two sets that are not in the registry: ``input-manifest.json`` lists id, path and sha256 per page.

    Every file is checked against its sha256 before any read. Their scorers are the owners' own (see reproduce/README.md)."""
    rows = json.loads((Path(root) / "input-manifest.json").read_text(encoding="utf-8"))["pages"]
    ids = [row["id"] for row in rows]
    if len(set(ids)) != len(ids) or not all(open_sets.SAFE_ID.fullmatch(key) for key in ids):
        raise ValueError("Page ids repeat or are not file-name safe")
    for row in rows:
        relative = open_sets.safe_relative(row["path"])
        if sha(Path(root) / relative) != row["sha256"]:
            raise ValueError(f"{row['id']}: the file differs from the manifest")
    return [{"id": row["id"], "manifest_path": row["path"]} for row in rows]

PMOD = "p-mod-open-v0"


def pmod_inputs(root):
    """P-mod-open v0: the 65 public carrier images listed by the pinned manifest (no reference is read)."""
    from .data import read_asset, split_descriptor

    descriptor = split_descriptor(PMOD, "test")
    manifest = json.loads(read_asset(descriptor, root, "manifest.json", descriptor["manifest_sha256"]))
    return descriptor, [{"id": member["id"], "pmod_path": member["path"], "sha256": member["sha256"]}
                        for page in manifest["pages"] for member in page["carriers"]]


def materialise(set_id, entry, root, source, scratch):
    """The local file a system reads for one unit: the pinned file itself, or a crop or an image written to ``scratch``.

    ``source`` is the unit's input description from ``heocr-bench units`` (no reference text)."""
    scratch = Path(scratch)
    if "pmod_path" in source:
        from .data import read_asset

        data = read_asset(entry, root, source["pmod_path"], source["sha256"])
        target = Path(scratch) / source["pmod_path"].rsplit("/", 1)[-1]
        target.write_bytes(data)
        return target
    if "manifest_path" in source:
        return Path(root) / source["manifest_path"]
    if "document" in source:
        return open_sets.asset(entry, root, source["document"])
    if "image" in source and "bbox" not in source:
        return open_sets.asset(entry, root, source["image"])
    from PIL import Image

    if "bbox" in source:
        x, y, w, h = (int(v) for v in source["bbox"])
        with Image.open(open_sets.asset(entry, root, source["image"])) as page:
            crop = page.convert("RGB").crop((x, y, x + w, y + h))
        target = scratch / (hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()[:24] + ".png")
        crop.save(target)
        return target
    if "parquet" in source:
        path = open_sets.asset(entry, root, source["parquet"])
        column = source["column"]
        from pyarrow.parquet import read_table

        table = read_table(path, columns=_columns(source))
        if "row" in source:
            index = int(source["row"])
        else:
            keys = [k for k in ("row_id", "dataset_id", "example_id") if k in source]
            index = next(i for i, row in enumerate(table.to_pylist())
                         if all(row[k if k != "row_id" else "id"] == source[k] for k in keys))
        cell = table.column(column).to_pylist()[index]
        data = cell["bytes"] if isinstance(cell, dict) else cell
        target = scratch / (hashlib.sha256(data).hexdigest()[:24] + ".img")
        target.write_bytes(data)
        return target
    raise ValueError("Unknown input description")


def _columns(source):
    columns = [source["column"]]
    for key, name in (("row_id", "id"), ("dataset_id", "dataset_id"), ("example_id", "example_id")):
        if key in source:
            columns.append(name)
    return columns


# ------------------------------------------------------------------ systems

def heocr_json_to_html(text):
    """The HTML page answer of our published OmniParseBench run, from heocr's ``--format json`` output.

    Copied from eval's adapter ``piece()`` (restricted-eval records/external_omni_reproduction_2026-12-08/run.py)
    as used by the 0.4.19 read; figures are dropped, tables become ``<table>``, headings ``<hN>`` and the rest ``<p>``."""
    import html

    def esc(value):
        return html.escape(value, quote=False).replace("\n", "<br>")

    def piece(block):
        if block["kind"] == "figure":
            return ""
        if block["kind"] == "table":
            out = "<table>"
            for row in block.get("cells") or []:
                out += "<tr>"
                for cell in row:
                    attrs = "".join(' %s="%d"' % (key, cell[key]) for key in ("colspan", "rowspan") if cell.get(key, 1) != 1)
                    out += "<td%s>%s</td>" % (attrs, esc(cell["text"]))
                out += "</tr>"
            return out + "</table>"
        value = block.get("text") or ""
        if block.get("label"):
            value = block["label"] + ("" if "label_suffix_nothing" in block.get("flags", []) else " ") + value
        if not value:
            return ""
        if block["kind"] == "heading":
            level = min(max(block.get("level") or 1, 1), 6)
            return "<h%d>%s</h%d>" % (level, esc(value), level)
        return "<p>%s</p>" % esc(value)

    return "\n".join(part for part in map(piece, json.loads(text)["blocks"]) if part)


_GROUP = re.compile(r"<\|ref\|>.*?<\|/ref\|><\|det\|>.*?<\|/det\|>\n?", re.S)
_STRAY = re.compile(r"<\|/?(?:ref|det)\|>")


def clean_deepseek(text):
    """DeepSeek marker clean, fixed before scoring: drop each ref/det group (and one newline), then stray tokens.

    Copied from restricted-eval ocr2_docatlas_prep.py (sha256 37c18740f14af1c17dada0941dc761b326bdc030cca793849d4d9bf53d1edb2a,
    lines 13-15), registered in vlm_third_party_qwen35_2026-12-20/AMENDMENT_1.md. The same clean is used for HaZefira."""
    return _STRAY.sub("", _GROUP.sub("", text))


def read_heocr(spec, settings):
    """heocr from PyPI, defaults, one carrier per call: ``python -m heocr FILE --format text``, VLM off."""
    env = {**os.environ, "HEOCR_VLM": "off", "LC_ALL": "C", "LANG": "en_US.UTF-8", "OMP_THREAD_LIMIT": "1",
           "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    want = settings.get("heocr_version") or spec["published_release"]
    got = subprocess.run([sys.executable, "-I", "-B", "-m", "heocr", "--version"], env=env, capture_output=True,
                         text=True, check=True).stdout.strip()
    if got != f"heocr {want}":
        raise ValueError(f"Installed reader is {got!r}; install heocr=={want} from PyPI (pip install heocr=={want})")
    command = [sys.executable, "-I", "-B", "-m", "heocr"]
    if settings.get("tesseract"):
        tesseract = settings["tesseract"]
    else:
        tesseract = shutil.which("tesseract")
    form = settings.get("format", "text")

    def read(path, unit):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "out"
            args = command + [str(path), "--format", form, "-o", str(out)] + (["--tesseract", tesseract] if tesseract else [])
            done = subprocess.run(args, env=env, capture_output=True, timeout=settings.get("timeout", 1800))
            if done.returncode != 0 or not out.is_file():
                return "failed", ""
            text = out.read_text(encoding="utf-8")
            if not text.strip() and b"unread" in done.stderr:
                return "failed", ""  # a page the reader left entirely unread is a failed read, not an empty answer
            return "ok", text
    return read


def read_tesseract(spec, settings):
    """Tesseract with the Best ``heb`` model, OEM 1; PSM 3 for pages and PSM 7 for single lines."""
    binary = settings.get("tesseract") or shutil.which("tesseract")
    if not binary:
        raise ValueError("Install tesseract and the tessdata_best heb model (--tessdata DIR)")
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    if settings.get("tessdata"):
        env["TESSDATA_PREFIX"] = str(settings["tessdata"])
    psm = "7" if settings.get("lines") else "3"

    def read(path, unit):
        done = subprocess.run([binary, str(path), "stdout", "-l", "heb", "--oem", "1", "--psm", psm], env=env,
                              capture_output=True, text=True, timeout=settings.get("timeout", 600))
        return ("ok", done.stdout) if done.returncode == 0 else ("failed", "")
    return read


def _snapshot(spec, settings):
    if settings.get("model_dir"):
        return Path(settings["model_dir"])
    from huggingface_hub import snapshot_download

    return Path(snapshot_download(repo_id=spec["repo"], revision=spec["revision"]))


def read_qwen35(spec, settings):
    """Qwen3.5-9B, plain-text prompt, greedy, repetition penalty 1.05 and a stop on a looping tail (thinking off)."""
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor
    from PIL import Image
    from . import reproduce_qwen as Q

    model_dir = _snapshot(spec, settings)
    processor = AutoProcessor.from_pretrained(model_dir)
    model = AutoModelForImageTextToText.from_pretrained(model_dir, dtype=torch.bfloat16, attn_implementation="sdpa")
    model = model.to(settings.get("device", "cuda:0")).eval()
    cfg = spec["settings"]

    def read(path, unit):
        with Image.open(path) as image, torch.inference_mode():
            return Q.transcribe(model, processor, Q.fit(image.convert("RGB"), cfg["max_pixels"]), spec["prompt"],
                                cfg["max_new_tokens"], cfg["repetition_penalty"])
    return read


def read_paddle(spec, settings):
    """PaddleOCR-VL-1.8, recognizer only (no layout stage), task prompt ``OCR:``, greedy."""
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor
    from PIL import Image

    model_dir = _snapshot(spec, settings)
    model = AutoModelForImageTextToText.from_pretrained(model_dir, dtype=torch.bfloat16)
    model = model.to(settings.get("device", "cuda")).eval()
    proc = AutoProcessor.from_pretrained(model_dir)
    cfg = spec["settings"]

    def read(path, unit):
        with Image.open(path) as im:
            image = im.convert("RGB")
        msgs = [{"role": "user", "content": [{"type": "image", "image": image}, {"type": "text", "text": spec["prompt"]}]}]
        inputs = proc.apply_chat_template(
            msgs, add_generation_prompt=True, tokenize=True, return_dict=True, return_tensors="pt",
            processor_kwargs={"images_kwargs": {"size": {"shortest_edge": proc.image_processor.size["shortest_edge"],
                                                         "longest_edge": cfg["max_pixels"]}}}).to(model.device)
        with torch.inference_mode():
            out = model.generate(**inputs, max_new_tokens=cfg["max_new_tokens"], do_sample=False)
        ids = out[0, inputs["input_ids"].shape[-1]:].tolist()
        done = ids[-1:] == [proc.tokenizer.eos_token_id]
        if done:
            ids.pop()
        return ("ok" if done else "truncated"), proc.decode(ids)
    return read


def read_deepseek(spec, settings):
    """DeepSeek-OCR-2 with its own ``infer`` and the markdown grounding prompt; raw output (see ``clean_deepseek``)."""
    import torch
    from transformers import AutoModel, AutoTokenizer

    model_dir = _snapshot(spec, settings)
    tok = AutoTokenizer.from_pretrained(model_dir, trust_remote_code=True)
    last = None
    for attn in ("flash_attention_2", "sdpa", "eager"):
        try:
            model = AutoModel.from_pretrained(model_dir, _attn_implementation=attn, trust_remote_code=True, use_safetensors=True)
            break
        except Exception as error:  # the published run fell back through these in order; it ended on eager
            last = error
    else:
        raise last
    model = model.eval().cuda().to(torch.bfloat16)
    cfg = spec["settings"]
    scratch = Path(settings.get("scratch") or tempfile.mkdtemp(prefix="deepseek-"))

    def read(path, unit):
        text = model.infer(tok, prompt=spec["prompt"], image_file=str(path), output_path=str(scratch),
                           base_size=cfg["base_size"], image_size=cfg["image_size"], crop_mode=cfg["crop_mode"],
                           save_results=False, eval_mode=cfg["eval_mode"])
        return "ok", text
    return read


READERS = {"heocr": read_heocr, "tesseract": read_tesseract, "qwen35-9b": read_qwen35,
           "paddleocr-vl-1.8": read_paddle, "deepseek-ocr-2": read_deepseek}


def make_reader(name, settings=None):
    spec = systems().get(name)
    if spec is None:
        raise ValueError(f"Unknown system {name!r}; known: {', '.join(sorted(systems()))}")
    if spec["kind"] != "runnable":
        raise ValueError(f"{spec['display']}: {spec['how']}")
    return READERS[name](spec, settings or {}), spec


# ------------------------------------------------------------------ run

def run(set_id, name, out, data_dir=None, limit=None, settings=None, reader=None):
    """Read every unit of ``set_id`` with system ``name`` and write the submission and its seal to ``out``."""
    settings = dict(settings or {})
    if set_id in MANIFEST_SETS:
        entry, root = None, Path(data_dir).resolve(strict=True)
        sources = manifest_inputs(root)
    elif set_id == PMOD:
        root = Path(data_dir).resolve(strict=True) if data_dir is not None else None
        entry, sources = pmod_inputs(root)
    else:
        entry = open_sets.descriptor(set_id)
        root = Path(data_dir).resolve(strict=True) if data_dir is not None else None
        if entry.get("metric") == "test_pass":
            if name != "heocr":
                raise ValueError("OmniParseBench answers are HTML pages; only the heocr adapter of our published run is wired")
            settings["format"] = "json"
        sources = open_sets.unit_inputs(set_id, data_dir)
    if limit is not None:
        sources = sources[:limit]
    spec = systems()[name]
    if reader is None:
        settings.setdefault("lines", set_id in LINE_SETS)
        reader, spec = make_reader(name, settings)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    pages = []
    with tempfile.TemporaryDirectory(prefix="reproduce-") as scratch:
        for index, source in enumerate(sources, 1):
            unit = source["id"]
            started = time.monotonic()
            path = None
            try:
                path = materialise(set_id, entry, root, {k: v for k, v in source.items() if k != "id"}, scratch)
                status, text = reader(path, unit)
                if status == "ok" and settings.get("format") == "json" and name == "heocr":
                    text = heocr_json_to_html(text)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:  # recorded, never retried
                status, text = f"error:{type(error).__name__}", ""
            target = out / f"{unit}.txt"
            if settings.get("clean") and name == "deepseek-ocr-2":
                (out / "raw").mkdir(exist_ok=True)
                (out / "raw" / f"{unit}.txt").write_text(text, encoding="utf-8")
                text = clean_deepseek(text)
            target.write_text(text, encoding="utf-8")
            pages.append({"id": unit, "input_sha256": sha(path) if path and Path(path).is_file() else None,
                          "output_sha256": sha(target), "seconds": round(time.monotonic() - started, 3), "status": status})
            print(f"{index}/{len(sources)} {unit} {status}", file=sys.stderr, flush=True)
    version = spec.get("version") or spec.get("revision") or spec.get("published_release", "")
    if name == "heocr" and settings.get("heocr_version"):
        version = settings["heocr_version"]
    if name == "tesseract":  # name what actually ran: the binary and the exact language file, not a claim about its origin
        data = Path(settings.get("tessdata") or "") / "heb.traineddata"
        if data.is_file():
            try:
                found = subprocess.run([settings.get("tesseract") or "tesseract", "--version"], capture_output=True, text=True,
                                       timeout=20).stdout.split()[1]
            except (OSError, IndexError, subprocess.SubprocessError):
                found = "?"
            version = f"{found}, heb {sha(data)[:12]}"
    meta = {"reader": spec["display"], "version": version,
            "license": spec.get("license", ""), "weights": spec.get("weights", "open"),
            "params": {"settings": {k: v for k, v in settings.items() if k in ("heocr_version", "lines", "format")}},
            "text_format": settings.get("text_format", spec.get("text_format", "plain"))}
    (out / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    seal = {"set": set_id, "system": name, "spec": spec, "units": len(sources), "complete": limit is None,
            "set_manifest_sha256": (entry or {}).get("manifest_sha256"), "pages": pages}
    (out / "read-seal.json").write_text(json.dumps(seal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return seal


LINE_SETS = {"hw-lines-kids-dev-v1", "dictarashi-test", "rivok-v1-oldbooks", "rivok-v1-mixed-he"}


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(prog="heocr-bench reproduce", description=__doc__)
    parser.add_argument("--set", dest="set_id", required=True)
    parser.add_argument("--system", help="a system listed for this set (see --list)")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--data", "--inputs", dest="data", type=Path,
                        help="local copy of the pinned upstream files (docatlas-hebrew and hazefira-historical-press: a folder "
                             "with input-manifest.json and the page files)")
    parser.add_argument("--limit", type=int, help="read only the first N units (a smoke test, not a result)")
    parser.add_argument("--model-dir", type=Path, help="a local snapshot of the system's pinned model revision")
    parser.add_argument("--tesseract", help="path of the tesseract binary")
    parser.add_argument("--tessdata", type=Path, help="folder holding tessdata_best heb.traineddata")
    parser.add_argument("--heocr-version", help="the heocr release to require (default: the published release)")
    parser.add_argument("--clean", action="store_true",
                        help="deepseek-ocr-2: write the marker-cleaned text (the page's cleaned rows); raw output goes to raw/")
    parser.add_argument("--list", action="store_true", help="list this set's listed systems and how to get each")
    parser.add_argument("--score", action="store_true", help="run `heocr-bench score` on the result")
    args = parser.parse_args(argv)
    rows = listed(args.set_id)
    if rows is None:
        parser.exit(2, f"heocr-bench reproduce: no listed systems for {args.set_id}\n")
    if args.list or not args.system:
        for row in rows:
            print(f"{row['name']:42} {row['how']:16} {row.get('system') or '-':20} {row['note']}")
        return None
    if args.system not in {row.get("system") for row in rows if row.get("system")}:
        parser.exit(2, f"heocr-bench reproduce: {args.system!r} is not a runnable system listed for {args.set_id}\n")
    if not args.out:
        parser.exit(2, "heocr-bench reproduce: --out is required\n")
    settings = {k: v for k, v in (("model_dir", args.model_dir), ("tesseract", args.tesseract),
                                  ("tessdata", args.tessdata), ("heocr_version", args.heocr_version)) if v}
    settings["clean"] = args.clean
    try:
        run(args.set_id, args.system, args.out, args.data, args.limit, settings)
        if args.score:
            from .cli import main as cli_main

            cli_main(["score", "--set", args.set_id, "--preds", str(args.out)] + (["--data", str(args.data)] if args.data else []))
    except (OSError, ImportError, ValueError, KeyError) as error:
        parser.exit(2, f"heocr-bench reproduce: {error}\n")
    return None
