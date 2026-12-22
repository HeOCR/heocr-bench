#!/usr/bin/env python3
"""Run a system listed for the OmniParseBench Hebrew-script tests: 9 pages, 30 tests, from its public release, and write a submission.

    python reproduce/omniparsebench.py --list
    python reproduce/omniparsebench.py --system SYSTEM --out OUT_DIR [--data DIR] [--score]

See reproduce/README.md. This script reads inputs only and never prints references."""
import sys

from heocr_bench import reproduce

if __name__ == "__main__":
    sys.exit(reproduce.main(["--set", "omniparse-heb", *sys.argv[1:]]))
