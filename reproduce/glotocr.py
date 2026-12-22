#!/usr/bin/env python3
"""Run a system listed for the GlotOCR-bench, Hebrew script: 200 rendered images (gated; pass --data), from its public release, and write a submission.

    python reproduce/glotocr.py --list
    python reproduce/glotocr.py --system SYSTEM --out OUT_DIR [--data DIR] [--score]

See reproduce/README.md. This script reads inputs only and never prints references."""
import sys

from heocr_bench import reproduce

if __name__ == "__main__":
    sys.exit(reproduce.main(["--set", "glotocr-heb", *sys.argv[1:]]))
