#!/usr/bin/env python
"""Print Jev-vs-baseline Domain placement agreement from data/reflex/shadow.jsonl (ADR-074)."""

import json
import sys
from pathlib import Path

from sai.jsonl_store import read_jsonl_safe
from sai.runtime.reflex import default_path, placement_agreement

if __name__ == "__main__":
    rows, _stats = read_jsonl_safe(Path(sys.argv[1]) if len(sys.argv) > 1 else default_path())
    print(json.dumps(placement_agreement(rows), indent=2))
