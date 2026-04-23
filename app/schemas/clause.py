from pydantic import BaseModel, ConfigDict, Field


class ClauseBase(BaseModel):
    clause_type: str = Field(
        ...,
        description=(
            "Canonical clause category. Prefer one of: confidentiality, "
            "term_and_termination, payment, liability, indemnification, "
            "governing_law, dispute_resolution, ip, warranties, representations, "
            "definitions, remedies, return_of_materials, force_majeure, "
            "assignment, notices, entire_agreement, amendment, severability, "
            "counterparts, publicity, compensation, ownership, miscellaneous. "
            "Falls back to 'other' when no category fits."
        ),
    )
    title: str | None = Field(None, description="Clause heading as it appears in the document.")
    section_number: str | None = Field(
        None,
        description=(
            "Original numbering from the contract, e.g. '1', '7.1', '18(b)'. "
            "Null only for truly unnumbered clauses."
        ),
    )
    text: str = Field(..., description="Verbatim clause text.")
    summary: str | None = Field(None, description="Short 1-2 sentence plain-English summary.")


class ClauseRead(ClauseBase):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_index: int


class ClauseExtracted(ClauseBase):
    """A clause as returned directly by the LLM (no DB ids yet)."""

    order_index: int = Field(..., ge=0)
