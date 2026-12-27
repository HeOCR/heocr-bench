"""Invented fixtures for the leaderboard submission file: shape, roster, scoring and the CLI."""

import json

import pytest

from heocr_bench import submission
from heocr_bench.cli import main
from heocr_bench.data import Carrier

READER = {"name": "Example OCR", "version": "1.2", "license": "Apache-2.0", "weights": "open", "type": "open"}


def make(**changes):
    value = {"schema": "heocr.submission.v1", "set": "p-mod-open-v0", "reader": dict(READER),
             "settings": "example-ocr 1.2, default settings: example-ocr run IMAGE", "text_format": "plain",
             "predictions": {"p1": "abX\nxYz", "p2": ""}}
    value.update(changes)
    return value


def write(tmp_path, value):
    path = tmp_path / "s.json"
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def invented_set(monkeypatch):
    carriers = {"p1": Carrier("p1", "issue-01", "scanner", ["abc", "xyz"], [True, False]),
                "p2": Carrier("p2", "issue-02", "archive", ["qq"], [True])}
    monkeypatch.setattr(submission, "unit_ids", lambda set_id, data=None: list(carriers))
    monkeypatch.setattr(submission, "load_carriers", lambda descriptor, data=None: carriers)
    monkeypatch.setattr(submission, "split_descriptor", lambda set_id, split: {
        "headline_view": "all", "dataset": "invented", "revision": "r", "manifest_sha256": "m", "normalization": "n"})
    return carriers


def test_good_file_checks_and_scores(tmp_path, invented_set):
    row = submission.score(write(tmp_path, make()))
    assert row["schema"] == "heocr.board-row.v1" and row["set"] == "p-mod-open-v0"
    assert row["headline"]["metric"] == "micro_page_cer" and row["headline"]["carriers"] == 2
    assert row["headline"]["edits"] == 2 + 2 and row["headline"]["chars"] == 7 + 2
    assert row["strata"]["scanner"]["carriers"] == 1 and "predictions" not in json.dumps(row)
    assert len(row["submission_sha256"]) == 64
    assert row["reader"]["name"] == "Example OCR"


def test_digest_ignores_key_order_and_spacing(tmp_path):
    a = write(tmp_path, make())
    first = submission.load(a)[1]
    a.write_text(json.dumps(dict(reversed(list(make().items()))), indent=3, ensure_ascii=True), encoding="utf-8")
    assert submission.load(a)[1] == first


@pytest.mark.parametrize("change,message", [
    ({"set": "dictarashi-test"}, "does not accept"),
    ({"schema": "x"}, "exactly the fields"),
    ({"reader": {**READER, "weights": "maybe"}}, "weights"),
    ({"reader": {"name": "x"}}, "reader needs"),
    ({"reader": {**READER, "url": "http://insecure.example"}}, "https"),
    ({"settings": "short"}, "settings"),
    ({"text_format": "html"}, "text_format"),
    ({"predictions": {}}, "predictions"),
    ({"predictions": {"p1": "a\x00b", "p2": ""}}, "valid characters"),
    ({"predictions": {"p1": 3, "p2": ""}}, "valid characters"),
])
def test_shape_is_refused(change, message):
    with pytest.raises(ValueError, match=message):
        submission.check(make(**change))


def test_extra_field_is_refused():
    value = make()
    value["note"] = "x"
    with pytest.raises(ValueError, match="exactly the fields"):
        submission.check(value)


def test_roster_must_match_exactly(tmp_path, invented_set):
    with pytest.raises(ValueError, match="Missing"):
        submission.score(write(tmp_path, make(predictions={"p1": "x"})))
    with pytest.raises(ValueError, match="Extra"):
        submission.score(write(tmp_path, make(predictions={"p1": "x", "p2": "", "p3": ""})))


def test_cli_check_and_score(tmp_path, invented_set, capsys):
    path = write(tmp_path, make())
    main(["submission", "check", str(path)])
    assert capsys.readouterr().out.startswith("ok ")
    out = tmp_path / "row.json"
    main(["submission", "score", str(path), "--out", str(out)])
    assert json.loads(out.read_text())["headline"]["edits"] == 4
    bad = write(tmp_path, make(set="rivok-v1-pages"))
    with pytest.raises(SystemExit):
        main(["submission", "check", str(bad)])


def test_units_lists_the_page_set_without_its_references(monkeypatch, capsys):
    from heocr_bench import reproduce
    from heocr_bench.cli import main

    monkeypatch.setattr(reproduce, "pmod_inputs", lambda root: (None, [{"id": "page-1", "pmod_path": "images/page-1.png", "sha256": "0" * 64}]))
    main(["units", "--set", "p-mod-open-v0"])
    assert json.loads(capsys.readouterr().out) == {"id": "page-1", "document": "images/page-1.png", "sha256": "0" * 64}


def test_help_names_the_submission_command(capsys):
    from heocr_bench.cli import main

    with pytest.raises(SystemExit):
        main(["--help"])
    assert "heocr-bench submission" in " ".join(capsys.readouterr().out.split())
