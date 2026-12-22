#!/usr/bin/env python3
"""Run a system on P-mod-open v0 (65 public carrier images of modern Hebrew documents) and write a submission directory.

    python reproduce/pmod_open.py --list
    python reproduce/pmod_open.py --system tesseract --out OUT_DIR [--data DIR] [--score]

See reproduce/README.md. This script reads the public images only."""
import sys

from heocr_bench import reproduce

if __name__ == "__main__":
    sys.exit(reproduce.main(["--set", "p-mod-open-v0", *sys.argv[1:]]))
