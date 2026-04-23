from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import DocumentStatus
from app.schemas.clause import ClauseExtracted, ClauseRead


class DocumentMetadata(BaseModel):
    title: str | None = None
    doc_type: str | None = Field(
        None, description="Type of contract, e.g. NDA, MSA, Service Agreement."
    )
    parties: list[str] = Field(default_factory=list)
    effective_date: str | None = Field(
        None, description="Effective date as written in the document (free text)."
    )
    governing_law: str | None = None
    summary: str | None = Field(None, description="Short overall summary of the contract.")


class ExtractionResult(BaseModel):
    """Structured output the LLM must return."""

    metadata: DocumentMetadata
    clauses: list[ClauseExtracted]


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    content_type: str | None
    size_bytes: int
    status: DocumentStatus
    error: str | None
    doc_metadata: DocumentMetadata | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    clause_count: int = 0


class DocumentDetailRead(DocumentRead):
    clauses: list[ClauseRead] = Field(default_factory=list)


class DocumentCreateResponse(BaseModel):
    document_id: str
    status: DocumentStatus
    existing: bool = Field(
        False,
        description=(
            "True if this document was already submitted previously (same file "
            "content). No new extraction run was started unless the prior run "
            "had failed."
        ),
    )
