"""Versioned prompt loader and Jinja2 template renderer."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jinja2 import BaseLoader, Environment

from src.config import BASE_DIR
from src.schemas.lead import LLMExtractionOutput


@dataclass(frozen=True)
class PromptTemplate:
    """Loaded versioned prompt bundle."""

    version: str
    name: str
    description: str
    temperature: float
    system_prompt: str
    user_prompt: str
    repair_prompt: str


@lru_cache(maxsize=8)
def load_prompt_template(prompt_name: str, prompts_dir: Path | None = None) -> PromptTemplate:
    """Load a versioned YAML prompt definition by name."""
    directory = prompts_dir or (BASE_DIR / "prompts")
    path = directory / f"{prompt_name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return PromptTemplate(
        version=str(data["version"]),
        name=str(data["name"]),
        description=str(data.get("description", "")),
        temperature=float(data.get("temperature", 0.0)),
        system_prompt=str(data["system_prompt"]),
        user_prompt=str(data["user_prompt"]),
        repair_prompt=str(data["repair_prompt"]),
    )


def render_extraction_prompts(
    template: PromptTemplate,
    *,
    source: str,
    contact_hints: dict[str, Any],
    company_hint: str | None,
    location_hint: str | None,
    structured_hints: dict[str, Any],
    sanitized_message: str,
) -> tuple[str, str]:
    """Render system and user prompts with JSON schema and untrusted-data wrapping."""
    env = Environment(loader=BaseLoader(), autoescape=False)
    schema_str = json.dumps(LLMExtractionOutput.model_json_schema(), indent=2)
    system_rendered = env.from_string(template.system_prompt).render(json_schema=schema_str)
    user_rendered = env.from_string(template.user_prompt).render(
        source=source,
        contact_hints=json.dumps(contact_hints, ensure_ascii=False),
        company_hint=company_hint or "Unknown",
        location_hint=location_hint or "Unknown",
        structured_hints=json.dumps(structured_hints, ensure_ascii=False),
        sanitized_message=sanitized_message,
    )
    return system_rendered, user_rendered


def render_repair_prompt(template: PromptTemplate, *, error_message: str, raw_output: str) -> str:
    """Render the JSON repair prompt."""
    env = Environment(loader=BaseLoader(), autoescape=False)
    return env.from_string(template.repair_prompt).render(
        error_message=error_message,
        raw_output=raw_output,
    )
