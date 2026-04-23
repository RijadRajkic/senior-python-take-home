"""LLM-backed clause extraction using OpenAI Structured Outputs."""

from __future__ import annotations

import logging
from typing import Protocol

from openai import AsyncOpenAI

from app.core.config import get_settings
from app.schemas.document import ExtractionResult

logger = logging.getLogger(__name__)

# Cap the text we send to the LLM. Good enough for this scope; future work:
# chunk + map/reduce for multi-hundred-page contracts.
MAX_INPUT_CHARS = 60_000

SYSTEM_PROMPT = (
    "You are an expert legal analyst. Given the raw text of a contract, extract:\n"
    "1) High-level document metadata (title, contract type, parties, effective date, "
    "governing law, short summary).\n"
    "2) An ordered, flattened list of the contract's clauses (top-level and any "
    "substantive sub-clauses). For each clause return:\n"
    "   - clause_type: a short canonical category. Prefer one of: confidentiality, "
    "term_and_termination, payment, liability, indemnification, governing_law, "
    "dispute_resolution, ip, warranties, representations, definitions, remedies, "
    "return_of_materials, force_majeure, assignment, notices, entire_agreement, "
    "amendment, severability, counterparts, publicity, compensation, ownership, "
    "miscellaneous. Use 'other' only if none of the above fit.\n"
    "   - title: the heading as written (if any). For lettered sub-clauses such as "
    "'(b) Governing Law.' use the inline heading ('Governing Law'). If a "
    "sub-clause has no heading, synthesize a short 2-5 word descriptive title "
    "from its content rather than returning just '(b)'.\n"
    "   - section_number: ALWAYS populate this when any numbering or lettering is "
    "present. Examples: a clause written as '1. Definitions.' -> '1'; '7.1 Fees' "
    "-> '7.1'; a sub-clause '(b) Governing Law' nested under '18. Miscellaneous' "
    "-> '18(b)'. Only return null if the clause is truly unnumbered.\n"
    "   - text: the clause text, verbatim from the contract\n"
    "   - summary: a 1-2 sentence plain-English summary\n"
    "Always break lettered sub-clauses ((a), (b), (i), (ii)…) out as separate "
    "entries — do not fold them into the parent. Each sub-clause becomes its "
    "own item with section_number like '18(b)' and its own title/text/summary. "
    "Preserve the original reading order via order_index starting at 0. "
    "Do not invent clauses. If a field is unknown, "
    "return null (or an empty list for parties)."
)


class ExtractorProtocol(Protocol):
    async def extract(self, text: str) -> ExtractionResult: ...


class OpenAIExtractor:
    """Calls OpenAI with Pydantic-based structured output parsing."""

    def __init__(
        self,
        client: AsyncOpenAI | None = None,
        model: str | None = None,
    ) -> None:
        settings = get_settings()
        self._client = client or AsyncOpenAI(api_key=settings.openai_api_key)
        self._model = model or settings.openai_model

    async def extract(self, text: str) -> ExtractionResult:
        trimmed = text[:MAX_INPUT_CHARS]
        truncated = len(text) > MAX_INPUT_CHARS
        user_content = trimmed
        if truncated:
            logger.warning(
                "Contract text truncated to %d chars (original %d)",
                MAX_INPUT_CHARS,
                len(text),
            )
            user_content += "\n\n[NOTE: Input was truncated due to length.]"

        # Uses the client.beta.chat.completions.parse helper which validates
        # against the provided Pydantic model via Structured Outputs.
        completion = await self._client.beta.chat.completions.parse(
            model=self._model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            response_format=ExtractionResult,
            temperature=0,
        )
        parsed = completion.choices[0].message.parsed
        if parsed is None:
            raise RuntimeError("LLM returned no parsed result.")
        return parsed
