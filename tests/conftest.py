"""Shared test fixtures.

Overrides the DB to a file-based sqlite (async) and replaces the LLM extractor
with a deterministic fake so tests don't hit the network.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Ensure settings are loaded with a safe default before the app imports them.
os.environ.setdefault("OPENAI_API_KEY", "test-key")

from app.schemas.clause import ClauseExtracted  # noqa: E402
from app.schemas.document import DocumentMetadata, ExtractionResult  # noqa: E402


class FakeExtractor:
    """Deterministic stand-in for the OpenAI extractor."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def extract(self, text: str) -> ExtractionResult:
        self.calls.append(text)
        return ExtractionResult(
            metadata=DocumentMetadata(
                title="Test Contract",
                doc_type="NDA",
                parties=["Acme Corp", "Beta LLC"],
                effective_date="2024-01-01",
                governing_law="State of Delaware",
                summary="A test NDA.",
            ),
            clauses=[
                ClauseExtracted(
                    order_index=0,
                    clause_type="confidentiality",
                    title="1. Confidentiality",
                    section_number="1",
                    text="Each party shall keep the other's information confidential.",
                    summary="Keep info confidential.",
                ),
                ClauseExtracted(
                    order_index=1,
                    clause_type="term_and_termination",
                    title="2. Term",
                    section_number="2",
                    text="This agreement is effective for two years.",
                    summary="Two-year term.",
                ),
            ],
        )


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    # Use an isolated sqlite DB per test session run.
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".sqlite")
    tmp.close()
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{tmp.name}"

    # Clear cached settings and rebuild engine with the new URL.
    from app.core.config import get_settings

    get_settings.cache_clear()

    # Re-import modules that captured the engine at import-time.
    import importlib

    from app import db
    from app.db import base as db_base

    importlib.reload(db_base)
    from app.db import models as db_models  # noqa: F401

    importlib.reload(db_models)
    # Rebind services/routes that imported SessionLocal from db.base.
    from app.services import extraction as extraction_mod

    importlib.reload(extraction_mod)
    from app.api.routes import extractions as routes_mod

    importlib.reload(routes_mod)
    from app import main as main_mod

    importlib.reload(main_mod)

    # Install fake extractor.
    fake = FakeExtractor()
    extraction_mod.set_extractor(fake)

    await db_base.init_db()

    transport = ASGITransport(app=main_mod.app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        ac.fake_extractor = fake  # type: ignore[attr-defined]
        yield ac

    try:
        os.unlink(tmp.name)
    except OSError:
        pass
