#!/usr/bin/env python3
"""Run a system listed for the DocAtlas-Bench Hebrew: 66 pages at Hugging Face revision 54088436 (pass --inputs), from its public release, and write a submission.

    python reproduce/docatlas_hebrew.py --list
    python reproduce/docatlas_hebrew.py --system SYSTEM --out OUT_DIR [--data DIR] [--score]

See reproduce/README.md. This script reads inputs only and never prints references."""
import sys

from heocr_bench import reproduce

if __name__ == "__main__":
    sys.exit(reproduce.main(["--set", "docatlas-hebrew", *sys.argv[1:]]))
