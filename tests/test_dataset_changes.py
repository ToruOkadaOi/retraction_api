import csv
import hashlib
import json

from app.config import settings
from app.models import DatasetImport
from scripts.build_dataset_diff import build_diff
from scripts.validate_csv import REQUIRED_COLUMNS
from tests.conftest import TestingSessionLocal


def write_csv(path, records, reverse_columns=False):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, sorted(REQUIRED_COLUMNS, reverse=reverse_columns))
        writer.writeheader()
        for record_id, title, reason in records:
            writer.writerow({
                "Record ID": record_id, "Title": title, "Reason": reason,
                "RetractionNature": "Retraction", "OriginalPaperDOI": "unavailable",
            })


def test_feed_compares_records_and_requires_the_served_snapshot(client, tmp_path, monkeypatch):
    old = tmp_path / "old.csv"
    new = tmp_path / "new.csv"
    output = tmp_path / "changes.json"
    write_csv(old, [(1, "Removed", ""), (2, "Unchanged ", ""), (3, "Updated", "old")])
    write_csv(new, [(4, "Added", ""), (3, "Updated", "new"), (2, "Unchanged", "")], reverse_columns=True)
    monkeypatch.setattr(settings, "dataset_diff_path", output)
    assert client.get("/dataset/changes").status_code == 503
    feed = build_diff(old, new)
    output.write_text(json.dumps(feed))
    assert client.get("/dataset/changes").status_code == 503

    with TestingSessionLocal() as db:
        db.add(DatasetImport(
            id=1, source_filename=new.name, source_sha256=feed["source_sha256"],
            imported_at="2026-01-01T00:00:00Z", record_count=3, api_version="test",
        ))
        db.commit()

    page = client.get("/dataset/changes?skip=1&limit=1").json()
    assert page["previous_sha256"] == hashlib.sha256(old.read_bytes()).hexdigest()
    assert page["source_sha256"] != page["previous_sha256"]
    assert page["counts"] == {"added": 1, "updated": 1, "removed": 1}
    assert page["total"] == 3
    assert page["changes"][0]["record_id"] == 3
    assert page["changes"][0]["changed_fields"] == ["Reason"]
    removed = client.get("/dataset/changes?kind=removed").json()
    assert removed["total"] == 1
    assert removed["changes"][0]["before"]["title"] == "Removed"
    assert removed["changes"][0]["after"] is None
    added = client.get("/dataset/changes?kind=added").json()
    assert added["changes"][0]["after"]["original_paper_doi"] is None
