#!/usr/bin/env python3
"""Run a system listed for the HaZefira historical press: 34 pages (pass --inputs), from its public release, and write a submission.

    python reproduce/hazefira.py --list
    python reproduce/hazefira.py --system SYSTEM --out OUT_DIR [--data DIR] [--score]

See reproduce/README.md. This script reads inputs only and never prints references."""
import sys

from heocr_bench import reproduce

if __name__ == "__main__":
    sys.exit(reproduce.main(["--set", "hazefira-historical-press", *sys.argv[1:]]))
