"""End-to-end API tests using an overridden DB and a fake LLM extractor."""

from __future__ import annotations

import asyncio
import io

from docx import Document as DocxDocument


def _docx_bytes(text: str = "Hello contract.") -> bytes:
    doc = DocxDocument()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


async def _wait_completed(client, doc_id: str, tries: int = 20):
    for _ in range(tries):
        r = await client.get(f"/api/extractions/{doc_id}")
        assert r.status_code == 200
        body = r.json()
        if body["status"] in {"completed", "failed"}:
            return body
        await asyncio.sleep(0.05)
    raise AssertionError("extraction did not finish in time")


async def test_health(client):
    r = await client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_extract_happy_path(client):
    files = {"file": ("sample.docx", _docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")}
    r = await client.post("/api/extract", files=files)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "pending"
    doc_id = body["document_id"]

    detail = await _wait_completed(client, doc_id)
    assert detail["status"] == "completed"
    assert detail["clause_count"] == 2
    assert len(detail["clauses"]) == 2
    assert detail["doc_metadata"]["doc_type"] == "NDA"
    assert detail["clauses"][0]["clause_type"] == "confidentiality"


async def test_get_unknown_document_returns_404(client):
    r = await client.get("/api/extractions/does-not-exist")
    assert r.status_code == 404


async def test_list_pagination(client):
    for i in range(3):
        r = await client.post(
            "/api/extract",
            files={"file": (f"s{i}.docx", _docx_bytes(f"Contract {i}"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert r.status_code == 202

    r = await client.get("/api/extractions?page=1&size=2")
    assert r.status_code == 200
    body = r.json()
    assert body["page"] == 1
    assert body["size"] == 2
    assert body["total"] >= 3
    assert len(body["items"]) == 2
    assert body["pages"] >= 2


async def test_duplicate_upload_is_deduplicated(client):
    payload = _docx_bytes("Same content here.")
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    r1 = await client.post("/api/extract", files={"file": ("a.docx", payload, mime)})
    assert r1.status_code == 202
    first = r1.json()
    assert first["existing"] is False
    doc_id = first["document_id"]

    # Second upload of the identical bytes returns the same id and existing=True.
    r2 = await client.post("/api/extract", files={"file": ("b.docx", payload, mime)})
    assert r2.status_code in (200, 202)
    second = r2.json()
    assert second["existing"] is True
    assert second["document_id"] == doc_id

    r3 = await client.get("/api/extractions")
    assert r3.status_code == 200
    ids = [item["id"] for item in r3.json()["items"]]
    assert ids.count(doc_id) == 1


async def test_unsupported_file_type_rejected(client):
    r = await client.post(
        "/api/extract",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 415
