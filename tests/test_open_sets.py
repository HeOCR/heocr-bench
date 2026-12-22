"""Invented fixtures for the external open sets: loaders, pins, manifests, metrics and the CLI."""

from hashlib import sha256
import io
import json
import sys

import pyarrow as pa
from pyarrow import parquet
import pytest

from heocr_bench import data, open_sets
from heocr_bench.cli import main
from heocr_bench.data import split_descriptor
from heocr_bench.metrics import PROFILE_SHA


META = {"reader": "invented", "version": "1", "license": "Apache-2.0", "weights": "open", "params": {}}

# Stand-ins for owner code: the same names as the pinned upstream files, invented bodies, and a top-level
# statement that must never run (the scorer executes only the named definitions).
EVALUATE_PY = '''import pytesseract
import re
NIKUD = re.compile("[\\u0591-\\u05c7]")
CONTROL = re.compile("[\\u200b-\\u200f]")
QUOTES = str.maketrans({"\\u05f4": '"'})
RAISE_IF_RUN = 1 / 0


def norm(s, mode):
    s = CONTROL.sub("", NIKUD.sub("", s)).translate(QUOTES)
    if mode == "letters":
        s = re.sub("[^\\u05d0-\\u05ea0-9 ]", " ", s)
    return " ".join(s.split())


def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]
'''

SCORE_PY = '''import sys
sys.path.insert(0, "must-not-run")
OB_FOLD = str.maketrans({"\\u05be": "-"})
OB_FOLD[0x05BA] = "\\u05b9"
OB_BIDI = dict.fromkeys(map(ord, "\\u200e\\u200f"))
PG_FOLD = str.maketrans({"\\u05be": "-"})
PG_BIDI = dict.fromkeys(map(ord, "\\u200e\\u200f"))


def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def ob_norm(t):
    return " ".join(unicodedata.normalize("NFC", (t or "").translate(OB_BIDI).translate(OB_FOLD)).split())


def pg_norm(s):
    return " ".join(unicodedata.normalize("NFC", s).translate(PG_BIDI).split())
'''

HMB_TEXT_PY = '''import unicodedata


def norm(t, strip_niqqud=True, fold=True):
    return " ".join(unicodedata.normalize("NFC", t or "").split())


def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]
'''


def parquet_bytes(rows):
    buffer = io.BytesIO()
    parquet.write_table(pa.Table.from_pylist(rows), buffer)
    return buffer.getvalue()


def jsonl(rows):
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8")


class Fake:
    """A registry with one invented external set, its files written under ``root``."""

    def __init__(self, monkeypatch, tmp_path, set_id, loader, contents, units, metric="micro_cer", **extra):
        self.set_id, self.root = set_id, tmp_path / set_id
        for name, raw in contents.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        self.entry = {"family": "external", "reference_access": "public", "source": "https://github.com/invented/set",
                      "revision": "a" * 40, "loader": loader,
                      "files": {name: sha256(raw).hexdigest() for name, raw in contents.items()},
                      "headline_view": "all", "metric": metric, "units": units, "unit": "line",
                      "protocol": "open-external-v1", "normalization": "line_fold_v1",
                      "normalization_source_sha256": PROFILE_SHA, "owner_metric": None, **extra}
        built = open_sets.LOADERS[loader](self.entry, self.root.resolve())
        tests = [t.id for u in built for t in u.extra["tests"]] if metric == "test_pass" else None
        self.entry["manifest_sha256"] = open_sets.manifest_sha256(set_id, self.entry, built, tests)
        real = open_sets.registry()
        real["sets"][set_id] = {"version": "1", "splits": {"test": self.entry}}
        monkeypatch.setattr(data, "registry", lambda: json.loads(json.dumps(real)))

    def submission(self, tmp_path, answers, **metadata):
        preds = tmp_path / f"{self.set_id}-preds"
        preds.mkdir()
        for key, text in answers.items():
            (preds / f"{key}.txt").write_text(text, encoding="utf-8")
        (preds / "metadata.json").write_text(json.dumps({**META, **metadata}), encoding="utf-8")
        return preds


@pytest.fixture
def dicta(monkeypatch, tmp_path):
    lines = [{"image": "book_p1.png", "line": 0, "text": "שלום עולם", "body": True, "bbox": [0, 0, 10, 5]},
             {"image": "book_p1.png", "line": 1, "text": "עמוד 7", "body": False, "bbox": [0, 6, 10, 5]},
             {"image": "book_p2.png", "line": 0, "text": "בוקר, טוב", "body": True, "bbox": [0, 0, 10, 5]}]
    owner = {"name": "dictarashi_letters_cer", "definition": "invented"}
    return Fake(monkeypatch, tmp_path, "dicta-invented", "dictarashi",
                {"test-set/lines.json": json.dumps(lines, ensure_ascii=False).encode(), "evaluate.py": EVALUATE_PY.encode()},
                2, owner_metric=owner)


def test_dictarashi_counts_and_owner_metric(dicta, tmp_path):
    preds = dicta.submission(tmp_path, {"book_p1-l0": "שלום עולם", "book_p2-l0": ""})
    details, counts = open_sets.score_set("dicta-invented", preds, dicta.root)
    assert details["reader"] == "invented"
    assert counts == {"metric": "micro_cer", "view": "all", "carriers": 2, "chars": 18, "edits": 9,
                      "owner_metric": {"name": "dictarashi_letters_cer", "value": 8 / 17}}


def test_owner_definitions_run_without_the_program(dicta, tmp_path):
    before = list(sys.path)
    preds = dicta.submission(tmp_path, {"book_p1-l0": "", "book_p2-l0": "בוקר טוב"})
    counts = open_sets.score_set("dicta-invented", preds, dicta.root)[1]
    assert counts["owner_metric"]["value"] == 9 / 17 and sys.path == before and "pytesseract" not in sys.modules


def test_cell_delimiter_is_read_as_space(dicta, tmp_path):
    answers = {"book_p1-l0": "שלום | עולם", "book_p2-l0": "בוקר, טוב"}
    plain = open_sets.score_set("dicta-invented", dicta.submission(tmp_path, answers), dicta.root)[1]
    (tmp_path / "dicta-invented-preds").rename(tmp_path / "plain")
    cells = open_sets.score_set("dicta-invented", dicta.submission(tmp_path, answers, text_format="heocr-cell-delimited"),
                                dicta.root)[1]
    assert plain["edits"] == 2 and cells["edits"] == 0


def test_pins_and_manifest_are_enforced(dicta, tmp_path):
    preds = dicta.submission(tmp_path, {"book_p1-l0": "", "book_p2-l0": ""})
    (dicta.root / "test-set/lines.json").write_bytes(b"[]")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        open_sets.score_set("dicta-invented", preds, dicta.root)


def test_manifest_hash_is_checked(monkeypatch, dicta, tmp_path):
    entry = dicta.entry | {"manifest_sha256": "0" * 64}
    with pytest.raises(ValueError, match="Canonical manifest"):
        open_sets.load_units("dicta-invented", entry, dicta.root)
    with pytest.raises(ValueError, match="Expected 3 units"):
        open_sets.load_units("dicta-invented", dicta.entry | {"units": 3}, dicta.root)


def test_roster_must_be_complete(dicta, tmp_path):
    preds = dicta.submission(tmp_path, {"book_p1-l0": ""})
    with pytest.raises(ValueError, match="roster differs"):
        open_sets.score_set("dicta-invented", preds, dicta.root)


def test_canonical_manifest_shape():
    entry = {"source": "s", "revision": "r", "files": {"b": "2", "a": "1"}}
    units = [open_sets.Unit("y", "", {}), open_sets.Unit("x", "", {})]
    raw = open_sets.canonical_manifest("set", entry, units)
    assert raw == (b'{"files":{"a":"1","b":"2"},"revision":"r","schema":"heocr.bench.open-manifest.v1",'
                   b'"set":"set","source":"s","units":["x","y"]}')


@pytest.fixture
def rivok(monkeypatch, tmp_path):
    def make(group, rows, units, code):
        owner = {"name": f"rivok-{group}", "definition": "invented"}
        return Fake(monkeypatch, tmp_path, f"rivok-{group}".replace("_", "-"), "rivok",
                    {f"data/set-v1/{group}.jsonl": jsonl(rows), **code}, units, group=group, owner_metric=owner)
    return make


def test_rivok_groups(rivok, tmp_path):
    old = rivok("lines_oldbooks", [{"id": "ספר|p0001_l000", "image": "lines_oldbooks/a/x1.png", "text": "אבג דה", "book": "a"}],
                1, {"scoring/score.py": SCORE_PY.encode()})
    counts = open_sets.score_set(old.set_id, old.submission(tmp_path, {"x1": "אבג דו"}), old.root)[1]
    assert (counts["chars"], counts["edits"], counts["owner_metric"]["value"]) == (6, 1, 1 / 6)
    assert "must-not-run" not in sys.path

    mixed_rows = [{"id": "m1", "image": "lines_mixed_synth/m1.png", "text": "שלום abc", "slice": "heb_english"},
                  {"id": "m2", "image": "lines_mixed_synth/m2.png", "text": "12.90", "slice": "nums_only"}]
    mixed = rivok("lines_mixed_synth", mixed_rows, 1, {"scoring/hmb/text.py": HMB_TEXT_PY.encode()})
    assert [u.id for u in open_sets.load_units(mixed.set_id, mixed.entry, mixed.root)] == ["m1"]
    counts = open_sets.score_set(mixed.set_id, mixed.submission(tmp_path, {"m1": "שלום abc"}), mixed.root)[1]
    assert counts["edits"] == 0 and counts["owner_metric"]["value"] == 0

    page = {"id": "p1", "image": "pages/p1.png", "lines": ["אחת שתיים", "שלוש"], "kind": "written", "title": "t"}
    pages = rivok("pages", [page], 1, {"scoring/score.py": SCORE_PY.encode()})
    counts = open_sets.score_set(pages.set_id, pages.submission(tmp_path, {"p1": "אחת שתיים\nשלוש\n"}), pages.root)[1]
    assert counts["chars"] == 14 and counts["edits"] == 0 and counts["owner_metric"]["value"] == 0


def test_glotocr_vendored_owner_metric(monkeypatch, tmp_path):
    registered = open_sets.descriptor("glotocr-heb")
    owner = {"name": "glotocr_cer_mean", "definition": "invented"}
    rows = [{"id": "s1", "language": "heb", "text": "אבג דהו", "img_old_document": {"bytes": b""}, "img_plain": {"bytes": b""}, "source": "x",
             "script": "Hebr"}]
    fake = Fake(monkeypatch, tmp_path, "glot-invented", "glotocr", {"v1.0/Hebr_000.parquet": parquet_bytes(rows)}, 2,
                owner_metric=owner, owner_code=registered["owner_code"])
    preds = fake.submission(tmp_path, {"s1.plain": "אבג דהו", "s1.old_document": ""})
    counts = open_sets.score_set("glot-invented", preds, fake.root)[1]
    assert (counts["chars"], counts["edits"]) == (14, 7)
    assert counts["owner_metric"]["value"] == pytest.approx((0 + 6 / 7) / 2)   # spaces leave the owner's distance only
    assert "GlotScript" not in sys.modules


def test_churro_and_metatr_ids(monkeypatch, tmp_path):
    rows = [{"dataset_id": "pinkas", "example_id": "page 1", "main_language": "Hebrew", "main_script": "Hebrew",
             "document_type": "handwriting", "cleaned_transcription": "אבג"},
            {"dataset_id": "other", "example_id": "x", "main_language": "Latin", "main_script": "Latin",
             "document_type": "print", "cleaned_transcription": "abc"}]
    owner = {"name": "churro_nls_mean", "definition": "invented"}
    churro = Fake(monkeypatch, tmp_path, "churro-invented", "churro", {"data/test.parquet": parquet_bytes(rows)}, 1,
                  owner_metric=owner)
    counts = open_sets.score_set("churro-invented", churro.submission(tmp_path, {"pinkas__page_1": "אבג"}), churro.root)[1]
    assert counts["edits"] == 0 and counts["owner_metric"]["value"] == 1.0

    images = [{"dataset": "Churro-Hebrew", "image": {"bytes": b"", "path": "heb one.jpg"}, "text": "דהו", "level": "page"},
              {"dataset": "IAM", "image": {"bytes": b"", "path": "iam.jpg"}, "text": "abc", "level": "page"}]
    metatr = Fake(monkeypatch, tmp_path, "metatr-invented", "metatr", {"data/test.parquet": parquet_bytes(images)}, 1,
                  subset="Churro-Hebrew")
    details, counts = open_sets.score_set("metatr-invented", metatr.submission(tmp_path, {"heb_one": ""}), metatr.root)
    assert counts == {"metric": "micro_cer", "view": "all", "carriers": 1, "chars": 3, "edits": 3, "owner_metric": None}


def test_omniparse_selects_hebrew_non_layout_tests(monkeypatch, tmp_path):
    pytest.importorskip("omni_parse_bench")
    base = {"output_type": "html", "derivation": "publisher_markup", "settings": {}}
    gold = {"tests": [
        {**base, "id": "t1", "test_type": "present", "tags": ["Hebr", "heb"],
         "args": {"content": {"text": "שורה בדויה ראשונה", "max_diffs": 0}}},
        {**base, "id": "t2", "test_type": "order", "tags": ["Hebr", "heb"],
         "args": {"before": {"text": "כותרת בדויה", "max_diffs": 0}, "after": {"text": "שורה בדויה ראשונה", "max_diffs": 0}}},
        {**base, "id": "t3", "test_type": "present", "tags": ["Latn", "eng"],
         "args": {"content": {"text": "invented line", "max_diffs": 0}}}]}
    manifest = [{"page_id": "pg1", "document": "d1", "suite": "s", "doc_path": "pages/pg1.png", "gt_path": "gold/pg1.json",
                 "outputs": ["html"]}]
    registered = open_sets.descriptor("omniparse-heb")
    fake = Fake(monkeypatch, tmp_path, "omni-invented", "omniparse",
                {"manifest.parquet": parquet_bytes(manifest), "gold/pg1.json": json.dumps(gold, ensure_ascii=False).encode()},
                1, metric="test_pass", tests=2, owner_scorer=registered["owner_scorer"])
    preds = fake.submission(tmp_path, {"pg1": "<h1>כותרת בדויה</h1><p>שורה בדויה ראשונה</p>"})
    assert open_sets.score_set("omni-invented", preds, fake.root)[1] == {
        "metric": "test_pass", "view": "all", "carriers": 1, "tests": 2, "passed": 2, "owner_metric": None}
    (tmp_path / "omni-invented-preds").rename(tmp_path / "first")
    empty = fake.submission(tmp_path, {"pg1": ""})
    assert open_sets.score_set("omni-invented", empty, fake.root)[1]["passed"] == 0


def test_fetch_checks_pins_and_caches(monkeypatch, dicta, tmp_path):
    served = {}

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout):
        assert request.get_header("User-agent") == "research-crawler/1.0"
        served[request.full_url] = served.get(request.full_url, 0) + 1
        name = request.full_url.split("/" + "a" * 40 + "/", 1)[1]
        return Response((dicta.root / name).read_bytes())

    monkeypatch.setattr(open_sets, "urlopen", fake_urlopen)
    monkeypatch.setenv("HEOCR_BENCH_CACHE", str(tmp_path / "cache"))
    first = open_sets.unit_inputs("dicta-invented")
    second = open_sets.unit_inputs("dicta-invented")
    assert first == second and [row["id"] for row in first] == ["book_p1-l0", "book_p2-l0"]
    assert set(served) == {"https://raw.githubusercontent.com/invented/set/" + "a" * 40 + "/test-set/lines.json"}
    assert served.popitem()[1] == 1
    monkeypatch.setattr(open_sets, "urlopen", lambda request, timeout: Response(b"[]"))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        open_sets.asset(dicta.entry, None, "evaluate.py")


def test_cli_score_and_units(dicta, tmp_path, capsys):
    preds = dicta.submission(tmp_path, {"book_p1-l0": "שלום עולם", "book_p2-l0": ""})
    main(["score", "--set", "dicta-invented", "--preds", str(preds), "--data", str(dicta.root)])
    result = json.loads(capsys.readouterr().out)
    assert result["cer"] == 0.5 and result["owner_metric"]["definition"] == "invented"
    assert result["revision"] == "a" * 40 and result["manifest_sha256"] == dicta.entry["manifest_sha256"]
    main(["units", "--set", "dicta-invented", "--data", str(dicta.root)])
    out = capsys.readouterr().out
    rows = [json.loads(line) for line in out.splitlines()]
    assert rows[0] == {"id": "book_p1-l0", "image": "test-set/images/book_p1.png", "bbox": [0, 0, 10, 5]}
    assert "שלום" not in out


def test_registered_external_sets_are_complete():
    expected = {"dictarashi-test", "glotocr-heb", "rivok-v1-oldbooks", "rivok-v1-mixed-he", "rivok-v1-pages",
                "omniparse-heb", "churro-ds-heb", "metatr", "hw-lines-kids-dev-v1"}
    assert set(open_sets.external_ids()) == expected
    for set_id in expected:
        entry = split_descriptor(set_id, "test")
        assert entry["source"].startswith(("https://github.com/", "https://huggingface.co/datasets/"))
        assert len(entry["revision"]) == 40 and len(entry["manifest_sha256"]) == 64
        assert all(len(value) == 64 for value in entry["files"].values())
        assert entry["metric"] == ("test_pass" if set_id == "omniparse-heb" else "micro_cer")
        assert (entry["owner_metric"] is None) == (set_id in {"omniparse-heb", "metatr", "hw-lines-kids-dev-v1"})
    utils, configs = open_sets.glotocr_tools(open_sets.descriptor("glotocr-heb"))
    assert utils.cer("אבג", "אבג") == 0 and configs.extract_default("  א ") == "א"


def test_hwlines_loader_keeps_only_the_named_split_and_source_type(tmp_path):
    rows = [{"file_name": "images/a1.png", "text": "invented one", "split": "DEV", "source_type": "x"},
            {"file_name": "images/a2.png", "text": "invented two", "split": "TRAIN", "source_type": "x"},
            {"file_name": "images/a3.png", "text": "invented three", "split": "DEV", "source_type": "y"}]
    (tmp_path / "metadata.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    entry = {"files": {"metadata.jsonl": open_sets.file_sha256(tmp_path / "metadata.jsonl")}, "use_split": "DEV", "use_source_type": "x"}
    units = open_sets.hwlines(entry, tmp_path.resolve())
    assert [(u.id, u.reference, u.source) for u in units] == [("a1", "invented one", {"document": "images/a1.png"})]
