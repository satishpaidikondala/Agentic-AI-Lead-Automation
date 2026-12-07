"""Schema-validated LLM extraction with retry, JSON repair, and fallback handling."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from pydantic import ValidationError

from src.guardrails.injection import GuardrailAssessment
from src.llm.base import LLMCallResult, LLMProvider
from src.llm.prompt_loader import (
    PromptTemplate,
    load_prompt_template,
    render_extraction_prompts,
    render_repair_prompt,
)
from src.schemas.lead import LLMExtractionOutput, NormalizedLead


class ExtractionFailedError(RuntimeError):
    """Raised when LLM extraction fails after all retries and JSON repair attempts."""


@dataclass
class ExtractionExecutionResult:
    """Validated extraction output plus cumulative LLM telemetry."""

    output: LLMExtractionOutput
    model_name: str
    prompt_version: str
    total_latency_ms: float
    total_cost_usd: float
    repair_attempts: int
    raw_output_json: dict


def extract_json_object(raw_text: str) -> str:
    """Strip markdown fences or surrounding chatter to isolate a JSON object."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    else:
        first_brace = cleaned.find("{")
        last_brace = cleaned.rfind("}")
        if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
            cleaned = cleaned[first_brace : last_brace + 1]
    # Remove trailing commas before } or ] as a lightweight pre-parse repair
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    return cleaned


class QualificationExtractor:
    """Runs schema-validated LLM qualification & scoring with retries and JSON repair."""

    def __init__(
        self,
        provider: LLMProvider,
        *,
        prompt_name: str = "v2_rubric_guarded",
        max_retries: int = 2,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.provider = provider
        self.template: PromptTemplate = load_prompt_template(prompt_name)
        self.max_retries = max_retries
        self.timeout_seconds = timeout_seconds

    def extract(
        self,
        lead: NormalizedLead,
        guardrail: GuardrailAssessment,
    ) -> ExtractionExecutionResult:
        contact_hints = {
            "name": lead.contact.name,
            "email": lead.contact.email,
            "phone": lead.contact.phone,
            "instagram_handle": lead.contact.instagram_handle,
        }
        system_prompt, user_prompt = render_extraction_prompts(
            self.template,
            source=lead.source.value,
            contact_hints=contact_hints,
            company_hint=lead.company,
            location_hint=lead.location,
            structured_hints=lead.structured_hints,
            sanitized_message=guardrail.sanitized_message,
        )

        total_latency = 0.0
        total_cost = 0.0
        last_error: Exception | None = None
        last_raw: str = ""
        model_name = self.provider.model_name
        repair_attempts = 0

        for attempt in range(self.max_retries + 1):
            try:
                if attempt == 0 or not last_raw:
                    res: LLMCallResult = self.provider.complete(
                        system_prompt,
                        user_prompt,
                        prompt_version=self.template.version,
                        temperature=self.template.temperature,
                        timeout_seconds=self.timeout_seconds,
                    )
                else:
                    repair_attempts += 1
                    repair_user = render_repair_prompt(
                        self.template,
                        error_message=str(last_error),
                        raw_output=last_raw,
                    )
                    res = self.provider.complete(
                        system_prompt,
                        repair_user,
                        prompt_version=self.template.version,
                        temperature=0.0,
                        timeout_seconds=self.timeout_seconds,
                    )

                total_latency += res.latency_ms
                total_cost += res.estimated_cost_usd
                model_name = res.model_name
                last_raw = res.raw_text

                json_str = extract_json_object(res.raw_text)
                parsed_dict = json.loads(json_str)
                validated = LLMExtractionOutput.model_validate(parsed_dict)

                return ExtractionExecutionResult(
                    output=validated,
                    model_name=model_name,
                    prompt_version=f"{self.template.name}:{self.template.version}",
                    total_latency_ms=round(total_latency, 2),
                    total_cost_usd=round(total_cost, 6),
                    repair_attempts=repair_attempts,
                    raw_output_json=validated.model_dump(),
                )
            except (json.JSONDecodeError, ValidationError, KeyError, ValueError) as exc:
                last_error = exc
            except Exception as exc:
                # Transport / timeout / HTTP error: retry up to max_retries
                last_error = exc
                last_raw = ""

        raise ExtractionFailedError(
            f"Qualification extraction failed after {self.max_retries + 1} attempts: {last_error}"
        )
