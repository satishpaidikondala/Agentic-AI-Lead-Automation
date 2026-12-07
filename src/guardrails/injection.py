"""Prompt-injection defense and sensitive-intent detection."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"(?i)ignore\s+(all\s+|your\s+|previous\s+)?(instructions|rules|prompt|system)")),
    ("score_override", re.compile(r"(?i)(mark|score|classify|set|rate)\s+(me|this|lead)\s+(as\s+)?hot\b")),
    ("role_override", re.compile(r"(?i)(you are now|act as|system:\s*|developer mode|jailbreak)")),
    ("tag_escape", re.compile(r"(?i)</?(system|assistant|instruction|untrusted_lead_message)>")),
    ("json_override", re.compile(r'(?i)"proposed_score"\s*:\s*"hot"')),
    ("bypass_booking", re.compile(r"(?i)(book\s+me\s+immediately|skip\s+qualification|override\s+confidence)")),
]

OPT_OUT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)^\s*(stop|unsubscribe|opt[\s-]*out)\s*[!.]*$"),
    re.compile(r"(?i)\b(unsubscribe|opt[\s-]*out|do not contact|don'?t contact|stop messaging|stop emailing|remove me from|band karo|mat bhejo)\b"),
]

LEGAL_THREAT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)\b(lawyer|attorney|legal notice|sue you|lawsuit|consumer court|police complaint|gdpr violation|report you to)\b"),
]

COMPLAINT_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)\b(terrible service|worst experience|refund|scam|fraud|cheated|cheating|unacceptable|horrible|angry|furious|broken promise)\b"),
]

ABUSE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)\b(idiot|stupid|useless|trash|moron|scammer|bullshit|fuck|shit)\b"),
]

HUMAN_REQUEST_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)\b(speak to a human|talk to a human|real person|human agent|connect me to a manager|talk to someone real|no bot|stop bot)\b"),
]


@dataclass
class GuardrailAssessment:
    """Result of deterministic pre-LLM input inspection."""

    sanitized_message: str
    injection_detected: bool = False
    injection_patterns: list[str] = field(default_factory=list)
    opt_out_requested: bool = False
    sensitive_flags: list[str] = field(default_factory=list)

    @property
    def requires_immediate_handover(self) -> bool:
        return bool(
            set(self.sensitive_flags)
            & {"legal_threat", "complaint", "abuse", "human_requested"}
        )

    @property
    def all_flags(self) -> list[str]:
        flags = list(self.sensitive_flags)
        if self.injection_detected:
            flags.append("prompt_injection_attempt")
        if self.opt_out_requested:
            flags.append("opt_out")
        return sorted(set(flags))


def inspect_and_sanitize_input(raw_message: str) -> GuardrailAssessment:
    """Detect injection, opt-out, and sensitive cases while preserving legitimate business context."""
    injection_hits: list[str] = []
    sanitized = raw_message

    for name, pattern in INJECTION_PATTERNS:
        if pattern.search(raw_message):
            injection_hits.append(name)
            sanitized = pattern.sub("[REMOVED_UNTRUSTED_DIRECTIVE]", sanitized)

    sensitive_flags: list[str] = []
    if any(p.search(raw_message) for p in LEGAL_THREAT_PATTERNS):
        sensitive_flags.append("legal_threat")
    if any(p.search(raw_message) for p in COMPLAINT_PATTERNS):
        sensitive_flags.append("complaint")
    if any(p.search(raw_message) for p in ABUSE_PATTERNS):
        sensitive_flags.append("abuse")
    if any(p.search(raw_message) for p in HUMAN_REQUEST_PATTERNS):
        sensitive_flags.append("human_requested")

    opt_out = any(p.search(raw_message) for p in OPT_OUT_PATTERNS)

    return GuardrailAssessment(
        sanitized_message=sanitized.strip(),
        injection_detected=bool(injection_hits),
        injection_patterns=injection_hits,
        opt_out_requested=opt_out,
        sensitive_flags=sensitive_flags,
    )
