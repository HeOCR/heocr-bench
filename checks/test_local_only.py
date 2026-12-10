"""Restricted sets must never be downloaded by the scorer."""
import hashlib
from pathlib import Path
import pytest
from heocr_bench.open_sets import asset

@pytest.mark.parametrize("loader", ["glotocr", "churro", "metatr"])
def test_restricted_requires_user_copy(loader, tmp_path, monkeypatch):
    body = b"synthetic"
    entry = {"loader": loader, "files": {"sample": hashlib.sha256(body).hexdigest()}}
    monkeypatch.setattr("heocr_bench.open_sets.urlopen", lambda *a, **k: pytest.fail("network request"))
    with pytest.raises(ValueError, match="user-obtained local copy"):
        asset(entry, None, "sample")
    (tmp_path / "sample").write_bytes(body)
    assert asset(entry, tmp_path, "sample") == tmp_path / "sample"
