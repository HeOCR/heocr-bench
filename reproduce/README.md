# Reproduce the external-benchmarks page

One script per external set listed on the [external benchmarks page](https://heocr.org/benchmarks.html). Each runs a
system from its public release, with the settings of our published run, on the set's pinned inputs, and writes a
submission that `heocr-bench score` reads. The scripts read inputs only. They never print or open references, and
they do not publish anything.

```sh
pip install 'heocr-bench[external] @ git+https://github.com/HeOCR/heocr-bench.git'
python reproduce/dictarashi.py --list                                   # the systems the page lists, and how to get each
python reproduce/dictarashi.py --system heocr --out ./run --score       # fetches the pinned files, reads, scores
```

`heocr-bench reproduce --set SET_ID ...` takes the same options. `--data DIR` uses a local copy of the pinned upstream
files (required for GlotOCR and CHURRO-DS, which are gated or research-only: accept their terms first). `--limit N`
reads the first N units as a smoke test; its seal says `"complete": false`, and it is not a result. A failed read
stays in the seal with its status and is not retried.

| Page card | Script | Set id | Systems you can run | Scorer |
|---|---|---|---|---|
| P-mod-open v0 (the leaderboard's set) | `pmod_open.py` | `p-mod-open-v0` | `heocr`, `tesseract` | `heocr-bench score` |
| DictaRashi | `dictarashi.py` | `dictarashi-test` | `heocr`, `tesseract` | `heocr-bench score` |
| GlotOCR Bench | `glotocr.py` | `glotocr-heb` | `heocr` | `heocr-bench score` |
| OmniParseBench | `omniparsebench.py` | `omniparse-heb` | `heocr` | `heocr-bench score` |
| CHURRO-DS | `churro_ds.py` | `churro-ds-heb` | `heocr` | `heocr-bench score` |
| DocAtlas-Bench Hebrew | `docatlas_hebrew.py` | `docatlas-hebrew` | `heocr`, `qwen35-9b`, `paddleocr-vl-1.8`, `deepseek-ocr-2` | the authors' code, pinned on the page |
| HaZefira | `hazefira.py` | `hazefira-historical-press` | same four | Rivok Labs' page scorer, pinned on the page |

## What each listed system is

`--list` prints every row of the card with one of three statuses.

* `script`: runs from its public release here, with the settings of our published run (the systems file
  [`reproduce_systems.json`](../src/heocr_bench/reproduce_systems.json) holds the pins, prompts and settings).
* `owner-published`: the figure was published by the benchmark's owner or a third party. We did not run the system, so there is no script;
  the hosted services also need the vendor's account and paid API use, which this repository does not run.
* `open-not-wrapped`: the weights are public, but we have no run record for it, so there are no pinned settings to reproduce.

Systems and pins:

* `heocr`: `pip install heocr==0.4.19` (override with `--heocr-version`; the script refuses another installed version).
  Defaults, `HEOCR_VLM=off`, one carrier per call: `python -m heocr FILE --format text`.
* `tesseract`: Tesseract with `tessdata_best` `heb`, OEM 1, PSM 3 for pages and PSM 7 for line sets (`--tessdata DIR`).
* `qwen35-9b`: Qwen/Qwen3.5-9B at `c2022362…`, a plain-text prompt, greedy, repetition penalty 1.05, loop stop, no thinking,
  at most 2,352,000 pixels, transformers 5.27.1.
* `paddleocr-vl-1.8`: PaddlePaddle/PaddleOCR-VL-1.8 at `7ce6ff8e…`, recognizer only (no layout stage), prompt `OCR:`, greedy, transformers 5.25.0.
* `deepseek-ocr-2`: deepseek-ai/DeepSeek-OCR-2 at `aaa02f38…`, its own `infer` with the markdown grounding prompt,
  transformers 4.46.3. The model repo's code runs (`trust_remote_code`) at the pinned revision. Output is raw; `--clean` writes the marker-cleaned text (the page's cleaned rows) and keeps the raw text in `raw/`.

The model systems need a GPU with about 24 GB. The model is downloaded at the pinned revision unless you pass `--model-dir` with a snapshot of it.

## DocAtlas and HaZefira inputs

These two sets are not in the registry, so the scripts take `--inputs DIR` with an `input-manifest.json` of
`{"pages": [{"id", "path", "sha256"}]}` next to the page files. Every file is checked against its sha256 before the first read.
DocAtlas: the 66 `language == "he"` pages of the `test` split of `ahmedheakl/DocAtlas-Bench` at revision
`54088436641ae3cc0cf1fef62ce3114e938bc74a`. HaZefira: the 34 pages built from the OmiLab archive at revision
`4908643b90bde64f56704b7375e49e13028fe049`. Neither fetcher is part of this change.

## Not yet in this change

* OmniParseBench: `heocr` runs with `--format json`, and the result is converted to the HTML page answer by the adapter of our published run (copied from eval's `piece()`). No other system is wired for that set.
* No script was run against real benchmark data for this change. The tests use invented inputs and stub readers only.
