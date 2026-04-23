"""Orchestrates the end-to-end extraction pipeline for a single document."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.db.base import SessionLocal
from app.db.models import Clause, Document, DocumentStatus
from app.services.llm import ExtractorProtocol, OpenAIExtractor
from app.services.parsers import ParseError, UnsupportedFormatError, extract_text

logger = logging.getLogger(__name__)


# Module-level singleton so tests can monkey-patch it with a fake extractor.
_extractor: ExtractorProtocol | None = None


def get_extractor() -> ExtractorProtocol:
    global _extractor
    if _extractor is None:
        _extractor = OpenAIExtractor()
    return _extractor


def set_extractor(extractor: ExtractorProtocol | None) -> None:
    """Override the extractor (used by tests)."""
    global _extractor
    _extractor = extractor


async def run_extraction(document_id: str, file_bytes: bytes) -> None:
    """Run the full pipeline: parse -> LLM -> persist.

    Always updates the document's status; never raises (errors are recorded on the row).
    """
    async with SessionLocal() as session:
        doc = await session.get(Document, document_id)
        if doc is None:
            logger.error("Document %s not found in run_extraction", document_id)
            return
        doc.status = DocumentStatus.processing
        await session.commit()

        try:
            text = extract_text(
                file_bytes,
                content_type=doc.content_type,
                filename=doc.filename,
            )
            if not text.strip():
                raise ParseError("Extracted text is empty.")

            result = await get_extractor().extract(text)

            doc.raw_text = text
            doc.doc_metadata = result.metadata.model_dump()
            for c in sorted(result.clauses, key=lambda x: x.order_index):
                session.add(
                    Clause(
                        document_id=doc.id,
                        order_index=c.order_index,
                        clause_type=c.clause_type,
                        title=c.title,
                        section_number=c.section_number,
                        text=c.text,
                        summary=c.summary,
                    )
                )
            doc.status = DocumentStatus.completed
            doc.completed_at = datetime.now(timezone.utc)
            doc.error = None
            await session.commit()
            logger.info(
                "Extraction completed for %s (%d clauses)",
                document_id,
                len(result.clauses),
            )

        except (UnsupportedFormatError, ParseError) as exc:
            await _mark_failed(session, doc, f"Parse error: {exc}")
        except Exception as exc:  # noqa: BLE001 - we want to catch everything here
            logger.exception("Extraction failed for %s", document_id)
            await _mark_failed(session, doc, f"{type(exc).__name__}: {exc}")


async def _mark_failed(session, doc: Document, msg: str) -> None:
    doc.status = DocumentStatus.failed
    doc.error = msg
    await session.commit()
