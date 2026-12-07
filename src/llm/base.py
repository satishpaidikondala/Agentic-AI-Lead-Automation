"""LLM provider base classes and telemetry metadata."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class LLMCallResult:
    """Raw completion result plus latency and token/cost accounting."""

    raw_text: str
    model_name: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0


class LLMProvider(ABC):
    """Abstract interface for LLM completion providers."""

    model_name: str

    @abstractmethod
    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        prompt_version: str,
        temperature: float = 0.0,
        timeout_seconds: float = 20.0,
    ) -> LLMCallResult:
        """Execute a completion request and return raw JSON text + telemetry."""
