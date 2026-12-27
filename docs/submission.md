# Open leaderboard submission file

A submission is one JSON file with a reader's outputs on one public set. It is checked and scored by this package,
with the pinned scorer, so anyone can rerun the same row.

```sh
pip install 'heocr-bench @ git+https://github.com/HeOCR/heocr-bench.git@BENCH_COMMIT'
heocr-bench submission check my-submission.json     # the shape and the exact unit roster, no scoring
heocr-bench submission score my-submission.json     # the board row, aggregates only
```

`--data DIR` uses a local copy of the pinned set. Without it the scorer fetches the exact public revision.

## Get the images

Download the set at the revision the scorer pins (`revision` in [registry.json](../src/heocr_bench/registry.json)). `units` lists every unit id with
the path of its image, one JSON object per line:

```sh
hf download HeOCR/p-mod-open-v0 --repo-type dataset --revision 8a333595aa86eada04af089845347b28134fd31b --local-dir p-mod-open-v0
heocr-bench units --set p-mod-open-v0 --data p-mod-open-v0
```

For the handwritten lines:

```sh
hf download HeOCR/hebrew-handwriting-lines-v1 --repo-type dataset --revision e8d9a2811403e18b43a1d2d506bddbd297c68bc5 --local-dir hw-lines
heocr-bench units --set hw-lines-kids-dev-v1
```

Run your reader once on each image, and put its text under the unit's id. The reference texts are public too: please don't tune on them.

## Format `heocr.submission.v1`

```json
{
  "schema": "heocr.submission.v1",
  "set": "p-mod-open-v0",
  "reader": {"name": "Example OCR", "version": "1.2", "license": "Apache-2.0",
             "weights": "open", "type": "open", "url": "https://example.org/ocr"},
  "settings": "example-ocr 1.2 from PyPI, defaults: example-ocr run IMAGE --lang he",
  "text_format": "plain",
  "predictions": {"<unit id>": "text in logical reading order", "...": "..."}
}
```

* **Exactly these six fields**; any other field is refused.
* `set`: a set that accepts submissions (`SUBMISSION_SETS` in `src/heocr_bench/submission.py`). Today `p-mod-open-v0` and `hw-lines-kids-dev-v1`,
  whose references and images are public. A set is added only when its terms allow reader outputs in a public pull
  request and the evaluation team approves it. Held-out and sealed sets never are.
* `reader`: `name`, `version` and `license` (1 to 80 printable characters), `weights` (`open` or `closed`), `type`
  (`open` for open weights, `free-closed` for closed but free to use, `paid`). `url` (https) and `params` (a small JSON
  object, such as the parameter count) are optional.
* `settings`: 20 to 4,000 characters, enough for a reviewer to rerun the system: version, model files, command, prompt.
* `text_format`: `plain`, or `heocr-cell-delimited` when table cells are separated by the literal ` | `.
* `predictions`: exactly one entry for each unit id of the set (`heocr-bench units --set ID`). Empty text is allowed and means the reader found no text. Texts are
  valid UTF-8 without control characters, at most 400,000 characters each and 24 MB in all.

## What is scored

The row holds the headline figure of the set, its pins (dataset revision, manifest and normalization hashes) and the
scorer version, plus the submission's own digest: the SHA-256 of its canonical JSON (sorted keys, no spaces). It holds no
prediction and no reference text. For P-mod-open v0 the headline is the pooled micro page character error rate of the
filtered view, with the strata (archive, scanner, phone and so on) beside it. The public images have the state emblem
masked, so these figures are not comparable with the released unmasked v0 scores.
