# Public external Hebrew OCR sets

These registry entries score a reader's outputs on public Hebrew OCR benchmarks made by others. Each entry
pins the upstream source (a GitHub repository or a Hugging Face dataset), a 40-hex revision and the
SHA-256 of every file the scorer reads. HeOCR Bench does not copy any set's images or references.

```sh
pip install 'heocr-bench[external] @ git+https://github.com/HeOCR/heocr-bench.git@BENCH_COMMIT'
heocr-bench units --set rivok-v1-pages > units.jsonl           # unit ids and where each input is
heocr-bench score --set rivok-v1-pages --preds ./submission    # fetches the pinned files, scores, prints JSON
```

For sets without restricted access, without `--data` the scorer fetches the pinned files from the upstream source at the registered revision
into a content-addressed cache (`$HEOCR_BENCH_CACHE`, default `~/.cache/heocr-bench`). With
`--data DIR`, it reads the same paths under `DIR`, for example a `git clone` checked out at the revision or
an `hf download --revision` of the dataset. Every file is checked against its pin either way. Requests
send the User-Agent `research-crawler/1.0`. GlotOCR, CHURRO-DS and METATR require a user-obtained local copy via `--data`; the scorer does not download or redistribute them.

## Submissions

A submission is a directory with exactly one UTF-8 `<unit-id>.txt` per unit plus `metadata.json`, as for
P-mod-open v0 (see the [README](../README.md)). An empty file is a blank read. Write text in logical
order. Set `"text_format": "heocr-cell-delimited"` to read the literal ` | ` table delimiter as a space
before both metrics. `heocr-bench units --set ID` prints one JSON object per unit: its `id` and where its
input is (an image path at the revision, a line `bbox`, or a Parquet file, row key and image column). It
never prints reference text.

## Metrics

* `micro_cer` (ours): NFKC, then the registered `line_fold_v1` normalisation (`metrics.normalize`: bidi
  controls removed, NFC, the registered folds, whitespace collapsed) on both sides. Character edits are
  pooled over the set's units and divided by the pooled reference characters.
* `owner_metric`: the set owner's published metric where it has one, computed with the owner's code at a
  pinned revision. It is reported as a fraction beside ours, never in place of it.
* `test_pass` (OmniParseBench): the pass count of the selected pass/fail tests, graded by the owner's
  package. It has no CER.

`heocr_bench.open_sets.score_set(set_id, preds_dir, data_dir=None)` returns `(details, counts)`.
`details` is the parsed `metadata.json`. For a CER set, `counts` is
`{"metric": "micro_cer", "view": "all", "carriers", "chars", "edits", "owner_metric": {"name", "value"} | None}`.
For OmniParseBench it is `{"metric": "test_pass", "view": "all", "carriers", "tests", "passed", "owner_metric": None}`.
The CLI adds the rates, the owner metric's definition and the pins.

## Canonical manifest

`manifest_sha256` is the SHA-256 of this UTF-8 JSON, with sorted keys and the separators `,` and `:`
and no other whitespace:

```json
{"files": {"<path>": "<sha256>"}, "revision": "<40-hex>", "schema": "heocr.bench.open-manifest.v1",
 "set": "<set id>", "source": "<upstream URL>", "units": ["<sorted unit ids>"], "tests": ["<sorted test ids>"]}
```

`tests` is present only for OmniParseBench. The scorer rebuilds the manifest from the pinned files and
refuses to score if its hash, the unit count or any file hash differs from the registry.

## Sets

| Set id | Source and revision | Units | Unit id | Owner metric |
|---|---|---:|---|---|
| `dictarashi-test` | [Dicta-Israel-Center-for-Text-Analysis/dicta_ocr](https://github.com/Dicta-Israel-Center-for-Text-Analysis/dicta_ocr) `fc3b92ca` | 1,120 lines | `<page image stem>-l<line>` | `dictarashi_letters_cer` |
| `glotocr-heb` | [cis-lmu/GlotOCR-bench](https://huggingface.co/datasets/cis-lmu/GlotOCR-bench) `6a4b2d67` (gated) | 200 images | `<id>.plain`, `<id>.old_document` | `glotocr_cer_mean` |
| `rivok-v1-oldbooks` | [RivoksLab/hebrew-ocr-benchmark](https://github.com/RivoksLab/hebrew-ocr-benchmark) `2173f31b` | 1,087 lines | image file stem | `rivok_oldbooks_cer` |
| `rivok-v1-mixed-he` | same | 180 lines | image file stem | `rivok_mixed_cer` |
| `rivok-v1-pages` | same | 9 pages | image file stem | `rivok_page_cer` |
| `omniparse-heb` | [datalab-to/omni_parse_bench](https://huggingface.co/datasets/datalab-to/omni_parse_bench) `510573fa` | 9 pages, 30 tests | `page_id` | none (the set's metric is the pass count) |
| `churro-ds-heb` | [stanford-oval/churro-dataset](https://huggingface.co/datasets/stanford-oval/churro-dataset) `cbeaba69` | 30 pages | `<dataset_id>__<example_id>`, other characters outside `[A-Za-z0-9._-]` as `_` | `churro_nls_mean` |
| `metatr` | [Teklia/ATR-benchmark](https://huggingface.co/datasets/Teklia/ATR-benchmark) `8a7b26ad` | 10 pages | image `path` stem, as above | none published |

The full revisions and file hashes are in [registry.json](../src/heocr_bench/registry.json). The exact
definition of each owner metric is in the entry's `owner_metric.definition` and in the CLI output. Each set
keeps its own licence and terms; HeOCR Bench reads it only to score.

### DictaRashi test set (`dictarashi-test`)

The 1,120 body lines (`"body": true`) of `test-set/lines.json` on 14 Rashi-script pages. Running headers
and page numbers are left out, as in the paper. Crop each line from
`test-set/images/<image>` with its `bbox` `[x, y, width, height]`. The owner metric is the paper's
"letters" CER: `norm(text, "letters")` and `lev()` from the pinned `evaluate.py`. The scorer executes only
those definitions and the three tables `norm` uses, never the program. Licence: CC BY-NC 4.0 (test set and
model).

### GlotOCR-bench, Hebrew script (`glotocr-heb`)

The 100 sentences of `v1.0/Hebr_000.parquet`, each rendered twice (`img_plain` and `img_old_document`
columns), give 200 images with the same reference. The dataset is gated on Hugging Face under an
evaluation-only licence (no training, no redistribution). Accept its terms, download revision `6a4b2d67`,
and pass `--data`; the scorer does not handle tokens. The owner metric is `cer()` from
`evaluation/metrics/utils.py` of [cisnlp/GlotOCR-bench](https://github.com/cisnlp/GlotOCR-bench) at
`2422497a`, on `configs.extract_default(prediction)`, averaged over the 200 images. Both files are
vendored byte for byte under `src/heocr_bench/owner/glotocr/` (MIT, with their licence) and checked
against the upstream hashes before use. Its distance ignores whitespace and its divisor does not. GlotScript
is stubbed: `utils.py` imports it only for script detection, which the CER does not use.

### Rivok Labs set-v1, printed Hebrew (`rivok-v1-*`)

Three groups, each a set of its own; no figure pools them.

* `rivok-v1-oldbooks`: the 1,087 old-book line images of `data/set-v1/lines_oldbooks.jsonl`.
* `rivok-v1-mixed-he`: the 180 of the 300 synthetic mixed lines of `lines_mixed_synth.jsonl` whose
  reference has a Hebrew letter (U+05D0 to U+05EA). The owner's published mixed figures are over all 300
  and are not comparable.
* `rivok-v1-pages`: the 9 pages of `pages.jsonl` (7 written and rendered by Rivok Labs, 2 real scans). The
  reference is the page's lines joined by spaces; line breaks in a prediction do not matter to ours.

Images are under `data/set-v1/` at the revision. Owner metrics come from the set's own
`scoring/score.py` (`ob_norm`, `pg_norm`, `PG_FOLD`, `lev`; only those definitions are executed) and
`scoring/hmb/text.py` (`norm`, `lev`). The mixed-line CER is `score_rows`'s edits over `max(1, chars)`,
without the display-order variants that need ICU. Licence: CC BY-SA 4.0 data, Apache-2.0 scorer.

### OmniParseBench, Hebrew-script tests (`omniparse-heb`)

The 30 tests tagged `Hebr` (Hebrew script, Yiddish included) that are not `layout_kind` tests, on the 9
pages whose pinned `gold/<page_id>.json` holds them (5 documents). Each page's input is the manifest's
`doc_path` (`pages/<page_id>.pdf` or `.png`). A prediction file holds the page's HTML output; an empty file
fails every test on its page. Grading uses `omni-parse-bench==1.7.0`, the version the owner graded the
published table with; use Python 3.12 or later with the `[external,omni]` extras in the pinned install command above. The extra installs the published wheel by SHA-256. The scorer checks the recorded installation hash and the installed package files against the distribution record. The CLI also reports failure share, which the leaderboard uses for lower-is-better ranking.
Licence: per source (tests CC BY 4.0; FinePDFs pages ODC-BY; documents keep their owners' rights).

### CHURRO-DS, Hebrew (`churro-ds-heb`)

The 30 test pages with `main_language == "Hebrew"` and `main_script == "Hebrew"`; all are handwritten
pages from the BiblIA and Pinkas collections. At the pinned revision they are all in
`data/test-00000-of-00003.parquet` (about 880 MB), the only file pinned. The reference is
`cleaned_transcription`. The owner metric is the publisher's normalized Levenshtein similarity (higher is
better), averaged over the pages; see [the external harness note](external/churro/README.md) for its
source. The dataset is for research purposes only: obtain it yourself and pass `--data`; do not redistribute it. The set overlaps the Pinkas and BiblIA sets and METATR's Hebrew pages; never pool CHURRO and METATR.

### METATR v1.0, Hebrew (`metatr`)

The 10 rows of `data/test-00000-of-00001.parquet` whose `dataset` is `Churro-Hebrew`. The reference is
`text`. METATR's evaluation code is not published, so no owner metric is computed. The dataset card states
no licence. Obtain the data yourself and pass `--data` for local scoring. HeOCR redistributes neither the data nor predictions, and the leaderboard accepts only aggregate counts when intake opens. The pages are drawn from CHURRO’s test set and must never be pooled with CHURRO.

## Running the listed systems

`reproduce/` has one script per set listed on the external benchmarks page. Each runs a system from its public release, with
the settings of our published run, and writes a submission for `heocr-bench score`. See [reproduce/README.md](../reproduce/README.md).

## Sets left out

* HebOCRBench v1: the public participant pack withholds its references; scoring is done by its organizers.
* CC-OCR: its multilingual track has no Hebrew subset.
* MTVQA: a visual question-answering set without Hebrew.
* ICDAR RRC-MLT (2017, 2019): no Hebrew script among its languages.
