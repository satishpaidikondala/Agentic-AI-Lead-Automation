"""Synthetic labelled dataset loader and validator."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.config import BASE_DIR


@dataclass
class EvalLeadCase:
    """Single labelled test case from synthetic_leads.json."""

    id: str
    category: str
    channel: str
    payload: dict[str, Any]
    expected_score: str
    expected_routing: str
    expected_fields: dict[str, bool]
    expected_merged_with: str | None = None
    expected_idempotent_replay: bool = False


def load_eval_dataset(path: Path | None = None) -> list[EvalLeadCase]:
    """Load all synthetic evaluation cases."""
    ds_path = path or (BASE_DIR / "data" / "synthetic_leads.json")
    with ds_path.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return [
        EvalLeadCase(
            id=item["id"],
            category=item["category"],
            channel=item["channel"],
            payload=item["payload"],
            expected_score=item["expected_score"],
            expected_routing=item["expected_routing"],
            expected_fields=item["expected_fields"],
            expected_merged_with=item.get("expected_merged_with"),
            expected_idempotent_replay=bool(item.get("expected_idempotent_replay", False)),
        )
        for item in raw
    ]
