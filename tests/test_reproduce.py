"""Invented fixtures for the reproduction runner: no model, no network, no benchmark data."""

import hashlib
import json

import pytest
from PIL import Image

from heocr_bench import open_sets, reproduce, reproduce_qwen
from heocr_bench.cli import main


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest_folder(tmp_path):
    folder = tmp_path / "inputs"
    folder.mkdir()
    rows = []
    for name in ("p1", "p2"):
        path = folder / f"{name}.png"
        Image.new("RGB", (8, 8), "white").save(path)
        rows.append({"id": name, "path": f"{name}.png", "sha256": sha(path.read_bytes())})
    (folder / "input-manifest.json").write_text(json.dumps({"pages": rows}))
    return folder


def test_listed_systems_are_consistent():
    data = json.loads(reproduce.SYSTEMS_FILE.read_text(encoding="utf-8"))
    assert set(data["systems"]) == set(reproduce.READERS)
    for set_id, rows in data["listed"].items():
        for row in rows:
            assert row["how"] in {"script", "owner-published", "open-not-wrapped"}
            assert (row["how"] == "script") == bool(row.get("system")), row["name"]
            if row.get("system"):
                assert row["system"] in data["systems"]
    for name, spec in data["systems"].items():
        assert spec["kind"] == "runnable"
        assert spec["how"]
        if "revision" in spec:
            assert len(spec["revision"]) == 40


def test_run_writes_submission_and_seal(tmp_path):
    folder = manifest_folder(tmp_path)
    seen = []

    def stub(path, unit):
        seen.append((unit, path.name))
        return "ok", f"text of {unit}"

    seal = reproduce.run("docatlas-hebrew", "heocr", tmp_path / "out", folder, reader=stub)
    assert seen == [("p1", "p1.png"), ("p2", "p2.png")]
    assert (tmp_path / "out" / "p2.txt").read_text() == "text of p2"
    meta = json.loads((tmp_path / "out" / "metadata.json").read_text())
    assert meta["reader"] == "heocr" and meta["text_format"] == "heocr-cell-delimited"
    assert seal["complete"] and [p["status"] for p in seal["pages"]] == ["ok", "ok"]
    assert seal["pages"][0]["input_sha256"] == sha((folder / "p1.png").read_bytes())
    assert json.loads((tmp_path / "out" / "read-seal.json").read_text())["units"] == 2


def test_failed_read_is_recorded_not_retried(tmp_path):
    folder = manifest_folder(tmp_path)
    calls = []

    def stub(path, unit):
        calls.append(unit)
        if unit == "p1":
            raise RuntimeError("boom")
        return "ok", "x"

    seal = reproduce.run("hazefira-historical-press", "heocr", tmp_path / "out", folder, reader=stub)
    assert calls == ["p1", "p2"]
    assert seal["pages"][0]["status"] == "error:RuntimeError"
    assert (tmp_path / "out" / "p1.txt").read_text() == ""


def test_limit_marks_the_seal_incomplete(tmp_path):
    folder = manifest_folder(tmp_path)
    seal = reproduce.run("docatlas-hebrew", "heocr", tmp_path / "out", folder, limit=1, reader=lambda p, u: ("ok", "x"))
    assert seal["units"] == 1 and seal["complete"] is False


def test_manifest_mismatch_refuses_before_reading(tmp_path):
    folder = manifest_folder(tmp_path)
    (folder / "p2.png").write_bytes(b"changed")
    calls = []
    with pytest.raises(ValueError, match="differs from the manifest"):
        reproduce.run("docatlas-hebrew", "heocr", tmp_path / "out", folder, reader=lambda p, u: calls.append(u))
    assert calls == []


def test_registered_line_set_is_cropped(tmp_path, monkeypatch):
    page = tmp_path / "page.png"
    Image.new("RGB", (40, 20), "white").save(page)
    entry = {"metric": "micro_cer", "manifest_sha256": "0" * 64, "files": {"test-set/images/page.png": sha(page.read_bytes())}}
    monkeypatch.setattr(open_sets, "descriptor", lambda set_id: entry)
    monkeypatch.setattr(open_sets, "unit_inputs", lambda set_id, data=None: [
        {"id": "page-l1", "image": "test-set/images/page.png", "bbox": [4, 2, 20, 10]}])
    monkeypatch.setattr(open_sets, "asset", lambda e, root, name: page)
    sizes = []

    def stub(path, unit):
        with Image.open(path) as image:
            sizes.append(image.size)
        return "ok", "line"

    reproduce.run("dictarashi-test", "tesseract", tmp_path / "out", reader=stub)
    assert sizes == [(20, 10)]


def test_omniparse_answer_is_html_from_heocr_json(tmp_path, monkeypatch):
    page = tmp_path / "p.png"
    Image.new("RGB", (8, 8), "white").save(page)
    monkeypatch.setattr(open_sets, "descriptor", lambda set_id: {"metric": "test_pass"})
    monkeypatch.setattr(open_sets, "unit_inputs", lambda set_id, data=None: [{"id": "pg", "document": "pages/pg.png"}])
    monkeypatch.setattr(open_sets, "asset", lambda e, root, name: page)
    blocks = {"blocks": [{"kind": "heading", "text": "A<b>", "level": 2}, {"kind": "figure"},
                         {"kind": "table", "cells": [[{"text": "x", "colspan": 2}, {"text": "y"}]]},
                         {"kind": "paragraph", "text": "l1\nl2", "label": "1."}]}
    reproduce.run("omniparse-heb", "heocr", tmp_path / "out", reader=lambda p, u: ("ok", json.dumps(blocks)))
    assert (tmp_path / "out" / "pg.txt").read_text() == (
        '<h2>A&lt;b&gt;</h2>\n<table><tr><td colspan="2">x</td><td>y</td></tr></table>\n<p>1. l1<br>l2</p>')
    with pytest.raises(ValueError, match="only the heocr adapter"):
        reproduce.run("omniparse-heb", "tesseract", tmp_path / "out2", reader=lambda p, u: ("ok", ""))


def test_unknown_and_unrunnable_systems_are_refused():
    with pytest.raises(ValueError, match="Unknown system"):
        reproduce.make_reader("datalab-accurate")
    with pytest.raises(SystemExit):
        main(["reproduce", "--set", "dictarashi-test", "--system", "DictaRashi", "--out", "x"])


def test_list_command(capsys):
    main(["reproduce", "--set", "docatlas-hebrew", "--list"])
    text = capsys.readouterr().out
    assert "DeepSeek-OCR-2" in text and "qwen35-9b" in text


def test_loop_tail_helpers():
    tokens = list(range(10)) + [1, 2] * 200
    assert reproduce_qwen.periodic_tail(tokens) == 2
    assert reproduce_qwen.trim(tokens) == tokens[:12]
    assert reproduce_qwen.periodic_tail(list(range(300))) == 0


def test_deepseek_clean_matches_the_registered_rule(tmp_path):
    raw = "<|ref|>text<|/ref|><|det|>[[1, 2, 3, 4]]<|/det|>\nשלום עולם\n<|ref|>x<|/ref|><|det|>[[5]]<|/det|>\nend <|ref|>"
    assert reproduce.clean_deepseek(raw) == "שלום עולם\nend "
    folder = manifest_folder(tmp_path)
    reproduce.run("docatlas-hebrew", "deepseek-ocr-2", tmp_path / "out", folder, settings={"clean": True},
                  reader=lambda p, u: ("ok", raw))
    assert (tmp_path / "out" / "p1.txt").read_text() == "שלום עולם\nend "
    assert (tmp_path / "out" / "raw" / "p1.txt").read_text() == raw


def test_pmod_inputs_are_fetched_by_pinned_path(tmp_path, monkeypatch):
    import heocr_bench.data as data

    image = tmp_path / "x.png"
    Image.new("RGB", (8, 8), "white").save(image)
    manifest = {"pages": [{"carriers": [{"id": "pmod-001-archive", "path": "images/pmod-001-archive.png", "sha256": "ab"}]}]}
    monkeypatch.setattr(data, "split_descriptor", lambda set_id, split: {"manifest_sha256": "m"})
    fetched = []

    def read_asset(descriptor, root, name, expected):
        fetched.append((name, expected))
        return json.dumps(manifest).encode() if name == "manifest.json" else image.read_bytes()

    monkeypatch.setattr(data, "read_asset", read_asset)
    seen = []
    seal = reproduce.run("p-mod-open-v0", "tesseract", tmp_path / "out", reader=lambda p, u: (seen.append(p.name) or ("ok", "t")))
    assert seen == ["pmod-001-archive.png"] and seal["units"] == 1
    assert ("images/pmod-001-archive.png", "ab") in fetched
