"""Export DAO phase envelope debug logs to CSV."""

import argparse
import csv
import re
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("log", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()

number = r"(-?\d+(?:\.\d+)?)"

pattern = re.compile(
    r"Phase envelope (L[123]) (.+?): "
    rf"min {number} A, max {number} A, "
    rf"import margin {number} A, export margin {number} A"
)

rows = []
calculation = 0

with args.log.open(encoding="utf-8") as source:
    for line in source:
        if "Model status:" in line:
            calculation += 1

        match = pattern.search(line)
        if match:
            rows.append((calculation, *match.groups()))

if not rows:
    parser.exit(1, "No phase envelope records found. Enable DEBUG logging.\n")

with args.output.open("w", newline="", encoding="utf-8") as destination:
    writer = csv.writer(destination)
    writer.writerow([
        "calculation", "phase", "timestamp",
        "min_A", "max_A",
        "import_margin_A", "export_margin_A",
    ])
    writer.writerows(rows)

print(f"Exported {len(rows)} rows to {args.output}")
