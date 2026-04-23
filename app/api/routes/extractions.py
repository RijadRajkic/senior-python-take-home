from __future__ import annotations

import hashlib
import logging
from math import ceil

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.base import get_session as get_db
from app.core.config import get_settings
from app.db.models import Clause, Document, DocumentStatus
from app.schemas.clause import ClauseRead
from app.schemas.common import PageResponse
from app.schemas.document import (
    DocumentCreateResponse,
    DocumentDetailRead,
    DocumentMetadata,
    DocumentRead,
)
from app.services.extraction import run_extraction
from app.services.parsers import DOCX_EXTS, DOCX_MIME_TYPES, PDF_EXTS, PDF_MIME_TYPES

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["extractions"])


SUPPORTED_MIME = PDF_MIME_TYPES | DOCX_MIME_TYPES
SUPPORTED_EXT = PDF_EXTS | DOCX_EXTS


def _is_supported(filename: str | None, content_type: str | None) -> bool:
    if content_type and content_type.lower() in SUPPORTED_MIME:
        return True
    if filename:
        dot = filename.rfind(".")
        if dot != -1 and filename[dot:].lower() in SUPPORTED_EXT:
            return True
    return False


def _to_read(doc: Document, clause_count: int | None = None) -> DocumentRead:
    meta = DocumentMetadata(**doc.doc_metadata) if doc.doc_metadata else None
    return DocumentRead(
        id=doc.id,
        filename=doc.filename,
        content_type=doc.content_type,
        size_bytes=doc.size_bytes,
        status=doc.status,
        error=doc.error,
        doc_metadata=meta,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        completed_at=doc.completed_at,
        clause_count=clause_count if clause_count is not None else len(doc.clauses or []),
    )


@router.post(
    "/extract",
    response_model=DocumentCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def submit_extraction(
    background_tasks: BackgroundTasks,
    file: UploadFile,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> DocumentCreateResponse:
    settings = get_settings()

    if not _is_supported(file.filename, file.content_type):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only PDF and DOCX files are supported.",
        )

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(data) > settings.max_file_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds {settings.max_file_size_mb} MB limit.",
        )

    content_hash = hashlib.sha256(data).hexdigest()

    existing = (
        await session.execute(
            select(Document).where(Document.content_hash == content_hash)
        )
    ).scalar_one_or_none()

    if existing is not None:
        if existing.status == DocumentStatus.failed:
            # Previous run failed — clear prior artifacts and re-queue.
            await session.execute(
                delete(Clause).where(Clause.document_id == existing.id)
            )
            existing.status = DocumentStatus.pending
            existing.error = None
            existing.doc_metadata = None
            existing.raw_text = None
            existing.completed_at = None
            await session.commit()
            background_tasks.add_task(run_extraction, existing.id, data)
            response.status_code = status.HTTP_202_ACCEPTED
            return DocumentCreateResponse(
                document_id=existing.id, status=existing.status, existing=True
            )

        # pending / processing / completed — return existing, start nothing new.
        response.status_code = status.HTTP_200_OK
        return DocumentCreateResponse(
            document_id=existing.id, status=existing.status, existing=True
        )

    doc = Document(
        filename=file.filename or "unnamed",
        content_type=file.content_type,
        size_bytes=len(data),
        content_hash=content_hash,
        status=DocumentStatus.pending,
    )
    session.add(doc)
    await session.commit()
    await session.refresh(doc)

    background_tasks.add_task(run_extraction, doc.id, data)

    return DocumentCreateResponse(document_id=doc.id, status=doc.status)


@router.get("/extractions/{document_id}", response_model=DocumentDetailRead)
async def get_extraction(
    document_id: str,
    session: AsyncSession = Depends(get_db),
) -> DocumentDetailRead:
    stmt = (
        select(Document)
        .where(Document.id == document_id)
        .options(selectinload(Document.clauses))
    )
    doc = (await session.execute(stmt)).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    base = _to_read(doc, clause_count=len(doc.clauses))
    return DocumentDetailRead(
        **base.model_dump(),
        clauses=[ClauseRead.model_validate(c) for c in doc.clauses],
    )


@router.get("/extractions", response_model=PageResponse[DocumentRead])
async def list_extractions(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_db),
) -> PageResponse[DocumentRead]:
    total = int(
        (await session.execute(select(func.count(Document.id)))).scalar_one()
    )

    stmt = (
        select(Document)
        .order_by(Document.created_at.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    docs = list((await session.execute(stmt)).scalars().all())

    # Get clause counts in one query instead of N+1.
    counts: dict[str, int] = {}
    if docs:
        count_stmt = (
            select(Clause.document_id, func.count(Clause.id))
            .where(Clause.document_id.in_([d.id for d in docs]))
            .group_by(Clause.document_id)
        )
        for doc_id, c in (await session.execute(count_stmt)).all():
            counts[doc_id] = int(c)

    items = [_to_read(d, clause_count=counts.get(d.id, 0)) for d in docs]
    pages = ceil(total / size) if total else 0
    return PageResponse[DocumentRead](
        items=items, total=total, page=page, size=size, pages=pages
    )
