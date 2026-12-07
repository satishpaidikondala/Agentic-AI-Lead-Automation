"""Outbound message templates and anti-hallucination guardrails."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jinja2 import BaseLoader, Environment

from src.config import BASE_DIR


@lru_cache(maxsize=1)
def load_approved_config(path: Path | None = None) -> dict[str, Any]:
    """Load approved templates, services, slots, and forbidden patterns from YAML."""
    cfg_path = path or (BASE_DIR / "config" / "approved_responses.yaml")
    with cfg_path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def validate_outbound_message(message: str) -> tuple[bool, list[str]]:
    """Verify an outbound message contains no unapproved prices, discounts, or guarantees."""
    cfg = load_approved_config()
    violations: list[str] = []
    for raw_pattern in cfg.get("forbidden_patterns", []):
        if re.search(raw_pattern, message):
            violations.append(f"forbidden_pattern:{raw_pattern}")
    return (len(violations) == 0, violations)


def render_approved_template(template_key: str, context: dict[str, Any]) -> str:
    """Render a constrained response template and validate against anti-hallucination rules."""
    cfg = load_approved_config()
    templates = cfg.get("templates", {})
    if template_key not in templates:
        raise KeyError(f"Unknown approved template: {template_key}")

    env = Environment(loader=BaseLoader(), autoescape=False)
    rendered = env.from_string(templates[template_key]).render(**context)
    # Collapse extra blank lines cleanly
    cleaned = re.sub(r"\n{3,}", "\n\n", rendered).strip()
    is_valid, violations = validate_outbound_message(cleaned)
    if not is_valid:
        raise ValueError(f"Outbound message failed guardrail validation: {violations}")
    return cleaned
