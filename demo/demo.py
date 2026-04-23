"""End-to-end demo: submit a contract, poll for completion, print a summary.

Usage:
    python demo/demo.py [path-to-contract.pdf]

Requires the API to be running (e.g. `uvicorn app.main:app` or `docker compose up`).
"""

from __future__ import annotations

import json
import mimetypes
import sys
import time
from pathlib import Path

import httpx

API = "http://localhost:8000"
DEFAULT_SAMPLE = (
    Path(__file__).resolve().parent.parent
    / "Python TakeHome task"
    / "DELACE (PTY) LTD-Sales - RoW Non-Disclosure Agreement (NDA) (091123).pdf"
)


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SAMPLE
    if not path.exists():
        print(f"File not found: {path}", file=sys.stderr)
        return 1

    mime, _ = mimetypes.guess_type(path.name)
    mime = mime or "application/octet-stream"
    print(f"Submitting {path.name} ({mime}) to {API}/api/extract ...")

    with httpx.Client(timeout=60) as client:
        with path.open("rb") as f:
            r = client.post(
                f"{API}/api/extract",
                files={"file": (path.name, f, mime)},
            )
        r.raise_for_status()
        doc_id = r.json()["document_id"]
        print(f"  document_id = {doc_id}")

        print("Polling for completion ...")
        for _ in range(120):
            r = client.get(f"{API}/api/extractions/{doc_id}")
            r.raise_for_status()
            body = r.json()
            status = body["status"]
            print(f"  status = {status}")
            if status in {"completed", "failed"}:
                break
            time.sleep(1)
        else:
            print("Timed out waiting for extraction.", file=sys.stderr)
            return 2

    if body["status"] == "failed":
        print("Extraction failed:", body.get("error"))
        return 3

    print("\n=== Metadata ===")
    print(json.dumps(body.get("doc_metadata"), indent=2))

    clauses = body.get("clauses", [])
    print(f"\n=== Clauses ({len(clauses)}) — first 5 ===")
    for c in clauses[:5]:
        print(f"\n[{c['order_index']}] {c.get('clause_type')} — {c.get('title') or ''}")
        if c.get("summary"):
            print(f"  summary: {c['summary']}")
        snippet = (c.get("text") or "").strip().replace("\n", " ")
        print(f"  text:    {snippet[:200]}{'...' if len(snippet) > 200 else ''}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
