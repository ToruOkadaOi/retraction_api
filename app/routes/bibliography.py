import re
from collections import defaultdict
from typing import Annotated, Literal
from urllib.parse import unquote

from bibtexparser import loads
from bibtexparser.bibdatabase import UndefinedString
from bibtexparser.bparser import BibTexParser
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from pyparsing import ParseBaseException
from sqlalchemy.orm import Session

from app.dependencies import get_db
from app.routes.lookup import screen_identifiers
from app.schemas import BatchLookupRequest, BatchRetractionItem, IdentifierMatch
from app.validation import MAX_BATCH_IDENTIFIERS

router = APIRouter(prefix="/bibliography", tags=["bibliography"])
MAX_UPLOAD_BYTES = 1024 * 1024
MAX_REFERENCES = 1000
DOI = re.compile(r"10\.\d{4,9}/\S{1,2035}", re.ASCII | re.IGNORECASE)
DOI_PREFIX = re.compile(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", re.IGNORECASE)
PMID = re.compile(
    r"(?:pmid:\s*|https?://pubmed\.ncbi\.nlm\.nih\.gov/)?([0-9]{1,19})/?",
    re.IGNORECASE,
)
RIS_FIELD = re.compile(r"^([A-Z0-9]{2})\s{2}-\s?(.*)$")


class Reference(BaseModel):
    position: int
    key: str | None = None
    title: str | None = None
    doi: str | None = None
    pubmed_id: int | None = None


class ReferenceNotice(BaseModel):
    record_id: int
    retraction_nature: str
    identifier_matches: list[IdentifierMatch]


class ScreenedReference(Reference):
    status: Literal["matched", "no_match", "no_identifier"]
    notices: list[ReferenceNotice]


class BibliographyReport(BaseModel):
    source_sha256: str | None
    references: list[ScreenedReference]
    records: list[BatchRetractionItem]


def parse_ris(content: str) -> list[dict[str, str]]:
    records = []
    fields = None
    for line in content.splitlines():
        if not line.strip():
            continue
        match = RIS_FIELD.fullmatch(line)
        if not match:
            if fields and line[0].isspace():
                continue
            raise ValueError("Invalid RIS field")
        tag, value = match.groups()
        if tag == "TY" and fields is None:
            fields = {}
        elif tag == "ER" and fields is not None:
            records.append({
                "ID": fields.get("ID"),
                "title": fields.get("TI") or fields.get("T1") or fields.get("CT"),
                "doi": fields.get("DO"),
                "url": fields.get("UR"),
                "pmid": fields.get("PM"),
                "accession": fields.get("AN"),
                "database": fields.get("DB"),
            })
            fields = None
        elif fields is None or tag == "TY":
            raise ValueError("Each RIS record must start with TY and end with ER")
        else:
            fields.setdefault(tag, value.strip())
    if fields is not None:
        raise ValueError("Each RIS record must end with ER")
    return records


def parse_references(content: str, file_format: Literal["bibtex", "ris"]) -> list[Reference]:
    if file_format == "bibtex":
        parser = BibTexParser(common_strings=True, ignore_nonstandard_types=False)
        parsed = loads(content, parser)
        # BibTeXParser 1.x may treat an unparseable entry as an implicit comment.
        if any(re.match(r"@\w+\s*[{(]", comment.lstrip()) for comment in parsed.comments):
            raise ValueError("Malformed BibTeX entry")
        entries = parsed.entries
    else:
        entries = parse_ris(content)
    if not entries:
        raise ValueError("The file contains no references")
    if len(entries) > MAX_REFERENCES:
        raise ValueError(f"At most {MAX_REFERENCES} references are supported per file")

    references = []
    for position, entry in enumerate(entries, start=1):
        doi = None
        pmid = None
        for value in (entry.get("doi"), entry.get("url")):
            if value:
                candidate = DOI_PREFIX.sub("", value.strip(), count=1)
                if candidate != value.strip():
                    candidate = unquote(candidate)
                if DOI.fullmatch(candidate):
                    doi = candidate.lower()
                    break
        accession = entry.get("accession") or ""
        if not (
            accession.lower().startswith("pmid:")
            or (entry.get("database") or "").lower() == "pubmed"
        ):
            accession = ""
        for value in (entry.get("pmid"), entry.get("pubmed"), entry.get("url"), accession):
            match = PMID.fullmatch(value.strip()) if value else None
            if match:
                candidate = int(match[1])
                if 0 < candidate <= 2**63 - 1:
                    pmid = candidate
                    break
        references.append(Reference(
            position=position, key=entry.get("ID"), title=entry.get("title"),
            doi=doi, pubmed_id=pmid,
        ))
    return references


async def read_file(request: Request) -> str:
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Bibliography files must be at most 1 MiB")
        content.extend(chunk)
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "Upload a UTF-8 encoded bibliography") from exc


@router.post(
    "/check",
    openapi_extra={"requestBody": {"required": True, "content": {
        "text/plain": {"schema": {"type": "string", "format": "binary"}},
    }}},
)
def check_bibliography(
    file_format: Literal["bibtex", "ris"],
    content: Annotated[str, Depends(read_file)],
    db: Session = Depends(get_db),
) -> BibliographyReport:
    """Screen a UTF-8 BibTeX or RIS file sent as the raw request body."""
    try:
        references = parse_references(content, file_format)
    except (ValueError, UndefinedString, ParseBaseException, RecursionError) as exc:
        raise HTTPException(422, str(exc) if isinstance(exc, ValueError) else "Malformed bibliography") from exc

    dois = list(dict.fromkeys(ref.doi for ref in references if ref.doi))
    pmids = list(dict.fromkeys(ref.pubmed_id for ref in references if ref.pubmed_id))
    # Keep one read transaction (and one snapshot) across batches.
    identifiers = dois + pmids
    records = {}
    snapshot = None
    for start in range(0, max(1, len(identifiers)), MAX_BATCH_IDENTIFIERS):
        batch = identifiers[start:start + MAX_BATCH_IDENTIFIERS]
        result = screen_identifiers(BatchLookupRequest(
            dois=[item for item in batch if isinstance(item, str)],
            pubmed_ids=[item for item in batch if isinstance(item, int)],
        ), db)
        snapshot = result.source_sha256
        for record in result.records:
            existing = records.setdefault(record.record_id, record)
            if existing is not record:
                existing.identifier_matches.extend(record.identifier_matches)
                existing.matched_by = "; ".join(sorted(
                    f"{match.kind.value}: {match.identifier}" for match in existing.identifier_matches
                ))

    matches_by_identifier = defaultdict(list)
    for record in records.values():
        for match in record.identifier_matches:
            matches_by_identifier[match.identifier].append((record, match))

    screened = []
    for ref in references:
        notices = {}
        for identifier in (ref.doi, ref.pubmed_id):
            for record, match in matches_by_identifier.get(identifier, ()):
                notice = notices.setdefault(record.record_id, ReferenceNotice(
                    record_id=record.record_id, retraction_nature=record.retraction_nature,
                    identifier_matches=[],
                ))
                notice.identifier_matches.append(match)
        if notices:
            status = "matched"
        elif ref.doi or ref.pubmed_id:
            status = "no_match"
        else:
            status = "no_identifier"
        screened.append(ScreenedReference(
            **ref.model_dump(), status=status, notices=sorted(notices.values(), key=lambda n: n.record_id),
        ))
    return BibliographyReport(
        source_sha256=snapshot, references=screened, records=sorted(records.values(), key=lambda r: r.record_id),
    )
