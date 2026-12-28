"""Copy the shared grammar into the standalone frontend. brief.test.ts checks freshness."""

from pathlib import Path

root = Path(__file__).resolve().parents[1]
(root / "frontend/src/lib/urgency.json").write_bytes(
    (root / "backend/app/services/urgency.json").read_bytes()
)
