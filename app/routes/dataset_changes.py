from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.dependencies import get_db
from app.models import DatasetImport

router = APIRouter(prefix="/dataset", tags=["dataset"])


class ChangeRow(BaseModel):
    title: str
    retraction_nature: str
    original_paper_doi: str | None
    original_paper_pubmed_id: str | None
    retraction_doi: str | None
    retraction_pubmed_id: str | None


class RecordChange(BaseModel):
    record_id: int
    kind: Literal["added", "updated", "removed"]
    changed_fields: list[str]
    before: ChangeRow | None
    after: ChangeRow | None


class DatasetDiff(BaseModel):
    previous_sha256: str
    source_sha256: str
    changes: list[RecordChange]


class ChangePage(DatasetDiff):
    counts: dict[str, int]
    total: int
    skip: int
    limit: int


@router.get("/changes")
def dataset_changes(
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    kind: Literal["added", "updated", "removed"] | None = None,
    db: Session = Depends(get_db),
) -> ChangePage:
    """Compare the served dataset with its preceding snapshot."""
    try:
        feed = DatasetDiff.model_validate_json(settings.dataset_diff_path.read_bytes())
    except FileNotFoundError as exc:
        raise HTTPException(503, "No dataset comparison is available") from exc
    metadata = db.get(DatasetImport, 1)
    if not metadata or metadata.source_sha256 != feed.source_sha256:
        raise HTTPException(503, "No comparison is available for the served snapshot")

    counts = dict.fromkeys(("added", "updated", "removed"), 0)
    filtered = []
    for change in feed.changes:
        counts[change.kind] += 1
        if kind is None or kind == change.kind:
            filtered.append(change)
    return ChangePage(
        previous_sha256=feed.previous_sha256,
        source_sha256=feed.source_sha256,
        changes=filtered[skip:skip + limit],
        counts=counts, total=len(filtered), skip=skip, limit=limit,
    )
