#!/usr/bin/env python3
"""Run a system listed for the DictaRashi test set: 1,120 body lines of Rashi script, from its public release, and write a submission.

    python reproduce/dictarashi.py --list
    python reproduce/dictarashi.py --system SYSTEM --out OUT_DIR [--data DIR] [--score]

See reproduce/README.md. This script reads inputs only and never prints references."""
import sys

from heocr_bench import reproduce

if __name__ == "__main__":
    sys.exit(reproduce.main(["--set", "dictarashi-test", *sys.argv[1:]]))
