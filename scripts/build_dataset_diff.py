"""Generate the latest record changes from a pair of validated source CSV files."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

from scripts.validate_csv import validate_csv

SUMMARY_FIELDS = {
    "title": "Title",
    "retraction_nature": "RetractionNature",
    "original_paper_doi": "OriginalPaperDOI",
    "original_paper_pubmed_id": "OriginalPaperPubMedID",
    "retraction_doi": "RetractionDOI",
    "retraction_pubmed_id": "RetractionPubMedID",
}


def read_snapshot(path: Path) -> tuple[str, dict[int, dict[str, str]]]:
    validate_csv(path)
    content = path.read_bytes()
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    records = {}
    for row in reader:
        record_id = row.pop("Record ID").strip()
        if record_id:
            records[int(record_id)] = {key: value.strip() for key, value in row.items()}
    return hashlib.sha256(content).hexdigest(), records


def summarize(row: dict[str, str] | None) -> dict[str, str | None] | None:
    if row is None:
        return None
    summary = {name: row.get(column) or None for name, column in SUMMARY_FIELDS.items()}
    summary["title"] = row["Title"]
    summary["retraction_nature"] = row["RetractionNature"]
    for field in ("original_paper_doi", "retraction_doi"):
        if (summary[field] or "").lower() == "unavailable":
            summary[field] = None
    for field in ("original_paper_pubmed_id", "retraction_pubmed_id"):
        if summary[field] == "0":
            summary[field] = None
    return summary


def build_diff(previous: Path, current: Path) -> dict:
    previous_hash, old = read_snapshot(previous)
    current_hash, new = read_snapshot(current)
    changes = []
    for record_id in sorted(old.keys() | new.keys()):
        before = old.get(record_id)
        after = new.get(record_id)
        if before == after:
            continue
        changed_fields = []
        if before is None:
            kind = "added"
        elif after is None:
            kind = "removed"
        else:
            kind = "updated"
            changed_fields = sorted(
                key for key in before.keys() | after.keys() if before.get(key) != after.get(key)
            )
        changes.append({
            "record_id": record_id,
            "kind": kind,
            "changed_fields": changed_fields,
            "before": summarize(before),
            "after": summarize(after),
        })
    return {"previous_sha256": previous_hash, "source_sha256": current_hash, "changes": changes}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(build_diff(args.previous, args.current), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
