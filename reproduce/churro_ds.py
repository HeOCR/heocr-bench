#!/usr/bin/env python3
"""Run a system listed for the CHURRO-DS, Hebrew: 30 handwritten pages (research-only; pass --data), from its public release, and write a submission.

    python reproduce/churro_ds.py --list
    python reproduce/churro_ds.py --system SYSTEM --out OUT_DIR [--data DIR] [--score]

See reproduce/README.md. This script reads inputs only and never prints references."""
import sys

from heocr_bench import reproduce

if __name__ == "__main__":
    sys.exit(reproduce.main(["--set", "churro-ds-heb", *sys.argv[1:]]))
