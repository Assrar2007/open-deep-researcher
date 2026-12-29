"""Compute the unsupported-claim rate from a manually labelled annotation sheet.

    python evals/score_annotations.py evals/results/live-...-annotations.csv
"""

import csv
import sys
from collections import Counter

with open(sys.argv[1], encoding="utf-8") as handle:
    rows = list(csv.DictReader(handle))
labels = Counter(row["label(supported|partial|unsupported)"].strip().lower() for row in rows)
labelled = sum(labels[k] for k in ("supported", "partial", "unsupported"))
if not labelled:
    sys.exit("No labelled rows yet. Fill the label column first (see evals/README.md).")
print(f"labelled claims: {labelled} (unlabelled: {len(rows) - labelled})")
for key in ("supported", "partial", "unsupported"):
    print(f"{key:12s} {labels[key]:4d}  {labels[key] / labelled:.1%}")
print(f"unsupported-claim rate: {labels['unsupported'] / labelled:.1%}")
