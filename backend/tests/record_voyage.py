"""Records Voyage's answers to two embeddings requests into `fixtures/voyage/` (phase 6, T10).

It calls the live API and spends a fraction of a cent: run it only when the author asks. It
needs `VOYAGE_API_KEY` and the embedding settings in the environment. Only response bodies are
written, never a request or its headers, so the key cannot reach a fixture. The texts are
synthetic, since the FIA's text is not ours to commit.

    cd backend && set -a && . ../.env && set +a && uv run python -m tests.record_voyage
"""

import asyncio
import os
from pathlib import Path

import httpx2

FIXTURES = Path(__file__).parent / "fixtures" / "voyage"
DOCUMENTS = (
    "SAFETY CAR\nThe safety car will be driven by an experienced circuit driver.",
    "PIT LANE\nThe pit exit will be closed while the safety car is deployed.",
)
UNKNOWN_MODEL = "voyage-0-unknown"


async def record() -> None:
    headers = {"Authorization": f"Bearer {os.environ['VOYAGE_API_KEY']}"}
    body = {
        "input": list(DOCUMENTS),
        "model": os.environ["EMBEDDING_MODEL"],
        "input_type": "document",
        "output_dimension": int(os.environ["EMBEDDING_DIMENSION"]),
        "truncation": False,
    }
    async with httpx2.AsyncClient(
        base_url=os.environ["VOYAGE_BASE_URL"], headers=headers, timeout=60
    ) as http:
        requests = {"two_documents": body, "unknown_model": {**body, "model": UNKNOWN_MODEL}}
        for name, sent in requests.items():
            response = await http.post("/embeddings", json=sent)
            path = FIXTURES / f"{name}.json"
            path.write_bytes(response.content)
            print(f"wrote {path.name}: {response.status_code}")  # noqa: T201 - the recorder reports to the author's terminal


if __name__ == "__main__":
    asyncio.run(record())
