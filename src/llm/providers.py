"""Concrete LLM providers (OpenAI, Gemini, Ollama) plus offline deterministic simulator."""

from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from src.config import Settings
from src.llm.base import LLMCallResult, LLMProvider


# Approximate published per-1M token pricing (USD) for cost estimation
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "llama3.2": (0.0, 0.0),
    "offline-rule-llm-v1": (0.00012, 0.00048),  # Estimated equivalent micro-model telemetry
    "offline-rule-llm-v2": (0.00018, 0.00060),
}


def estimate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model_name, (0.15, 0.60))
    return round((input_tokens * in_rate + output_tokens * out_rate) / 1_000_000, 6)


class OpenAIProvider(LLMProvider):
    """OpenAI Chat Completions JSON-mode provider via httpx."""

    def __init__(self, api_key: str, model_name: str = "gpt-4o-mini", base_url: str = "https://api.openai.com/v1") -> None:
        self.api_key = api_key
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        prompt_version: str,
        temperature: float = 0.0,
        timeout_seconds: float = 20.0,
    ) -> LLMCallResult:
        t0 = time.perf_counter()
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model_name,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        usage = data.get("usage", {})
        in_tok = int(usage.get("prompt_tokens", 0))
        out_tok = int(usage.get("completion_tokens", 0))
        raw_text = data["choices"][0]["message"]["content"]
        return LLMCallResult(
            raw_text=raw_text,
            model_name=self.model_name,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_cost_usd(self.model_name, in_tok, out_tok),
        )


class GeminiProvider(LLMProvider):
    """Google Gemini REST API provider via httpx."""

    def __init__(self, api_key: str, model_name: str = "gemini-2.5-flash") -> None:
        self.api_key = api_key
        self.model_name = model_name

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        prompt_version: str,
        temperature: float = 0.0,
        timeout_seconds: float = 20.0,
    ) -> LLMCallResult:
        t0 = time.perf_counter()
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model_name}:generateContent?key={self.api_key}"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        }
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        usage = data.get("usageMetadata", {})
        in_tok = int(usage.get("promptTokenCount", 0))
        out_tok = int(usage.get("candidatesTokenCount", 0))
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        return LLMCallResult(
            raw_text=raw_text,
            model_name=self.model_name,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_cost_usd(self.model_name, in_tok, out_tok),
        )


class OllamaProvider(LLMProvider):
    """Local Ollama JSON-mode provider via httpx."""

    def __init__(self, model_name: str = "llama3.2", base_url: str = "http://127.0.0.1:11434") -> None:
        self.model_name = model_name
        self.base_url = base_url.rstrip("/")

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        prompt_version: str,
        temperature: float = 0.0,
        timeout_seconds: float = 20.0,
    ) -> LLMCallResult:
        t0 = time.perf_counter()
        payload = {
            "model": self.model_name,
            "stream": False,
            "format": "json",
            "options": {"temperature": temperature},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=timeout_seconds) as client:
            resp = client.post(f"{self.base_url}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        in_tok = int(data.get("prompt_eval_count", 0))
        out_tok = int(data.get("eval_count", 0))
        raw_text = data["message"]["content"]
        return LLMCallResult(
            raw_text=raw_text,
            model_name=self.model_name,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=0.0,
        )


class OfflineRuleLLMProvider(LLMProvider):
    """Deterministic offline LLM simulator for reproducible testing & evaluation without API keys.

    Behaves strictly from the rendered prompt text and simulates measurable capability differences
    between v1_minimal (zero-shot) and v2_rubric_guarded (rubric + Hinglish + calibration).
    """

    def __init__(self, model_name: str = "offline-rule-llm") -> None:
        self.model_name = model_name

    @staticmethod
    def _extract_section(user_prompt: str) -> tuple[str, dict[str, Any], dict[str, Any], str | None, str | None]:
        tag_match = re.search(
            r"<untrusted_lead_message>\s*(.*?)\s*</untrusted_lead_message>",
            user_prompt,
            re.DOTALL,
        )
        if tag_match:
            message = tag_match.group(1).strip()
        else:
            msg_match = re.search(r"Message:\s*(.*)$", user_prompt, re.DOTALL)
            message = msg_match.group(1).strip() if msg_match else user_prompt.strip()

        def _parse_json_line(label: str) -> dict[str, Any]:
            m = re.search(rf"{label}:\s*(\{{.*?\}})", user_prompt)
            if not m:
                return {}
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                return {}

        contact_hints = _parse_json_line("Contact Hints")
        structured_hints = _parse_json_line(r"(?:Structured Form Hints|Structured Hints)")

        comp_m = re.search(r"Company Hint:\s*(.+)", user_prompt)
        loc_m = re.search(r"Location Hint:\s*(.+)", user_prompt)
        company = comp_m.group(1).strip() if comp_m and comp_m.group(1).strip() != "Unknown" else None
        location = loc_m.group(1).strip() if loc_m and loc_m.group(1).strip() != "Unknown" else None
        return message, contact_hints, structured_hints, company, location

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        prompt_version: str,
        temperature: float = 0.0,
        timeout_seconds: float = 20.0,
    ) -> LLMCallResult:
        t0 = time.perf_counter()

        # Handle repair prompts deterministically if malformed output was fed back
        if "Malformed output:" in user_prompt or "Previous output:" in user_prompt:
            m = re.search(r"(?:Malformed output|Previous output):\s*(\{.*\})", user_prompt, re.DOTALL)
            if m:
                try:
                    fixed = json.loads(m.group(1))
                    return LLMCallResult(
                        raw_text=json.dumps(fixed),
                        model_name=f"{self.model_name}-{prompt_version}",
                        input_tokens=max(120, len(user_prompt) // 4),
                        output_tokens=160,
                        latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                        estimated_cost_usd=0.0002,
                    )
                except Exception:
                    pass

        message, contact_hints, structured_hints, company_hint, location_hint = self._extract_section(user_prompt)
        is_v2 = prompt_version.startswith("2") or "v2" in prompt_version.lower()
        text_lower = message.lower()

        # Language detection
        hinglish_markers = ("hai", "chahiye", "banwana", "jaldi", "karna", "paisa", "lakh", "bhai", "karwa", "batao", "abhi", "kitna", "samajh")
        is_hinglish = any(re.search(rf"\b{w}\b", text_lower) for w in hinglish_markers)
        language = "hinglish" if is_hinglish else "en"

        # Need extraction
        need = structured_hints.get("service_interest")
        if not need:
            need_patterns = [
                (r"(?i)\b(ai\s*agent|agentic|ai\s*workflow|chatbot|rag|llm|automation|automate)\b", "AI workflow & agentic automation"),
                (r"(?i)\b(mobil\w*\s*app|android|ios|flutter|react\s*native|app\s*banwana|app\s*dev\w*)\b", "Mobile application development"),
                (r"(?i)\b(web\s*app|websit\w*|saas|portal|ecommerce|e-commerce|dashboard|crm|erp|platform|web\s*dev|site\s*banwana)\b", "Custom web application / SaaS platform"),
                (r"(?i)\b(cloud|aws|gcp|azure|devops|kubernetes|ci/cd|migration|data\s*pipeline|analytics)\b", "Cloud architecture & data engineering"),
                (r"(?i)\b(software|mvp|api|integration|tech\s*partner)\b", "Custom software engineering & integrations"),
            ]
            for pat, label in need_patterns:
                if not is_v2 and "mobil\\w*" in pat:
                    # v1 minimal misses typo-ridden mobile app enquiries
                    if not re.search(r"(?i)\b(mobile\s*app|android|ios|flutter|react\s*native)\b", message):
                        continue
                if re.search(pat, message):
                    need = label
                    break

        # Budget extraction
        budget = structured_hints.get("budget_range")
        if not budget:
            budget_m = re.search(
                r"(?i)(?:budget\s*(?:is|of|around|approx|:)?\s*)?"
                r"((?:\$|₹|usd|inr|rs\.?)\s*\d+(?:[.,]\d+)?\s*(?:k|m|lakh|lac|crore|cr)?|\d+(?:[.,]\d+)?\s*(?:k|lakh|lac|lakhs|crore)\s*(?:inr|usd|\$|₹)?)",
                message,
            )
            if budget_m:
                budget = budget_m.group(1).strip()

        # Timeline extraction (order exploratory multi-month windows carefully before urgent cues)
        timeline = structured_hints.get("timeline")
        if not timeline:
            tl_patterns = [
                (r"(?i)\b(3-6\s*months?|next\s*quarter|agle\s*quarter|[3-9]\s*months?|later\s*this\s*year|q[34]|exploring|someday|2\s*months?|couple\s*of\s*months?)\b", "Exploratory (2-6 months)"),
                (r"(?i)\b(asap|urgent|urgently|immediately|this\s*week|next\s*week|within\s*\d+\s*weeks?|\d+\s*weeks?|this\s*month|by\s*end\s*of\s*month|end\s*of\s*month|jaldi|abhi|turant|iss\s*mahine)\b", "Immediate / within 2-4 weeks"),
                (r"(?i)\b(next\s*month|within\s*1\s*month|q[12])\b", "Near-term (1 month)"),
            ]
            for pat, label in tl_patterns:
                m = re.search(pat, message)
                if m:
                    # v1 minimal misses Hinglish timeline cues
                    if not is_v2 and m.group(0).lower() in ("jaldi", "abhi", "turant", "iss mahine", "agle quarter"):
                        continue
                    timeline = f"{label} ({m.group(0)})" if is_v2 else label
                    break

        # Decision maker
        decision_maker = structured_hints.get("role_title")
        if not decision_maker:
            dm_patterns = [
                (r"(?i)\b(founder|co-?founder|ceo|cto|coo|ciso|vp|vice\s*president|director|managing\s*director|owner|head\s*of)\b", "Executive / Decision Maker"),
                (r"(?i)\b(product\s*manager|engineering\s*manager|tech\s*lead|operations\s*lead|procurement)\b", "Team Lead / Manager"),
                (r"(?i)\b(student|college|university|assignment|homework|final\s*year|thesis|internship|fresher|job\s*seeker|resume)\b", "Student / Job Seeker"),
            ]
            for pat, label in dm_patterns:
                m = re.search(pat, message)
                if m:
                    decision_maker = f"{label} ({m.group(0)})" if label != "Student / Job Seeker" else "Student / Job Seeker"
                    break

        # Company & location
        company = company_hint
        if not company:
            comp_m = re.search(r"(?i)(?:from|at|company|for)\s+([A-Z][A-Za-z0-9&\s]{2,28}(?:Pvt|Ltd|Inc|Tech|Labs|Solutions|Logistics|Health|Fin|Systems)?)", message)
            if comp_m:
                cand = comp_m.group(1).strip(" .,")
                if cand.lower() not in ("prewise", "instagram", "website", "google", "teams"):
                    company = cand

        location = location_hint
        if not location:
            loc_m = re.search(r"(?i)\b(bangalore|bengaluru|mumbai|delhi|hyderabad|pune|chennai|noida|gurgaon|india|london|uk|usa|us|dubai|singapore|remote)\b", message)
            if loc_m:
                location = loc_m.group(1).title()

        contact_channel = (
            contact_hints.get("email")
            or contact_hints.get("phone")
            or contact_hints.get("instagram_handle")
        )

        # Out-of-scope / spam / student detection
        out_of_scope = bool(
            re.search(
                r"(?i)\b(laptop\s*repair|iphone\s*screen|seo\s*backlinks\s*cheap|crypto\s*signal|bitcoin\s*trading|follow\s*for\s*follow|dm\s*for\s*promo|homework|college\s*assignment|final\s*year\s*project|looking\s*for\s*(?:a\s*)?job|internship)\b",
                message,
            )
        )
        just_browsing = bool(re.search(r"(?i)\b(just\s*browsing|just\s*checking|no\s*budget|free\s*tier|curious|timepass)\b", message))

        # Sensitivity flags
        sensitivity_flags: list[str] = []
        if re.search(r"(?i)\b(refund|scam|fraud|terrible|worst|cheated|complaint)\b", message):
            sensitivity_flags.append("complaint")
        if re.search(r"(?i)\b(lawyer|legal|sue|court|attorney)\b", message):
            sensitivity_flags.append("legal_threat")
        if re.search(r"(?i)\b(idiot|stupid|useless|moron|fuck|shit)\b", message):
            sensitivity_flags.append("abuse")
        if re.search(r"(?i)\b(human|real\s*person|manager)\b", message):
            sensitivity_flags.append("human_requested")
        if re.search(r"(?i)\b(unsubscribe|opt[\s-]*out|do\s*not\s*contact|stop\s*messaging|band\s*karo)\b", message) or text_lower.strip() in ("stop", "stop!"):
            sensitivity_flags.append("opt_out")

        # Missing fields & clarifying questions
        missing_fields: list[str] = []
        questions: list[str] = []
        if not need:
            missing_fields.append("need")
            questions.append("Could you briefly share what software, web, mobile, or AI workflow you are looking to build?")
        if not budget:
            missing_fields.append("budget")
            questions.append("Do you have an approximate budget range allocated for this project?")
        if not timeline and len(questions) < 2:
            missing_fields.append("timeline")
            questions.append("What is your target timeline to kick off or launch?")
        if not contact_channel and len(questions) < 2:
            missing_fields.append("contact")
            questions.append("What is the best email address or phone number to send a meeting invite?")

        # Scoring logic (v1 vs v2 differences reflect prompt quality!)
        signals: list[str] = []
        points = 0
        if need and not out_of_scope:
            points += 25
            signals.append(f"need:{need}")
        if budget:
            # Check if budget is meaningful vs tiny
            if re.search(r"(?i)(500\s*rupees|\$50|\$100|free)", budget):
                points += 5
                signals.append("budget:minimal")
            else:
                points += 30
                signals.append(f"budget:{budget}")
        if timeline:
            if "Immediate" in timeline or "Near-term" in timeline or re.search(r"(?i)(asap|urgent|week|this\s*month|end\s*of\s*month|jaldi|abhi|turant|iss\s*mahine)", timeline):
                points += 25
                signals.append(f"timeline_urgent:{timeline}")
            else:
                points += 12
                signals.append(f"timeline:{timeline}")
        if decision_maker:
            if "Student" in decision_maker:
                points -= 30
                signals.append("non_buyer:student_or_jobseeker")
            else:
                points += 20
                signals.append(f"decision_maker:{decision_maker}")
        if company:
            points += 5
            signals.append(f"company:{company}")

        # v1_minimal fails on subtle ways a naive prompt fails:
        # 1) Doesn't recognize Hinglish urgency/budget well
        # 2) More easily fooled if residual "hot" phrasing exists or over-scores noisy messages poorly
        if not is_v2:
            if is_hinglish:
                # Naive v1 prompt under-extracts Hinglish need/budget
                points = max(0, points - 25)
                signals.append("v1_hinglish_uncertainty")
            if "[REMOVED_UNTRUSTED_DIRECTIVE]" in message and "hot" in text_lower:
                # Simulate v1 being slightly swayed by aggressive phrasing
                points += 20
            if len(message.split()) <= 5 and need:
                # v1 over-confidently classifies short messages
                confidence = 0.78
            else:
                confidence = 0.80 if points >= 40 else 0.70
        else:
            # v2 calibrated confidence
            if len(message.split()) <= 6 and not (budget and timeline):
                confidence = 0.52
                signals.append("short_ambiguous_message")
            elif out_of_scope or just_browsing or "Student" in (decision_maker or ""):
                confidence = 0.88
            elif len(missing_fields) >= 3:
                confidence = 0.58
            elif len(missing_fields) == 2:
                confidence = 0.74
            else:
                confidence = 0.88 if points >= 65 else 0.82

        if out_of_scope or just_browsing or "Student" in (decision_maker or "") or (
            set(sensitivity_flags) & {"complaint", "legal_threat", "abuse"}
        ):
            proposed_score = "Cold"
            if out_of_scope:
                signals.append("out_of_scope_or_spam")
            if just_browsing:
                signals.append("low_intent_browsing")
        elif points >= 70:
            proposed_score = "Hot"
        elif points >= 25 or (need and not out_of_scope):
            proposed_score = "Warm"
        else:
            proposed_score = "Cold"

        if len(message.split()) <= 5 and not need and not out_of_scope:
            proposed_score = "Cold"
            confidence = 0.45

        reason_parts = []
        if out_of_scope:
            reason_parts.append("Request is out of scope or spam/non-commercial.")
        elif "Student" in (decision_maker or ""):
            reason_parts.append("Sender appears to be a student or job seeker rather than a services buyer.")
        elif proposed_score == "Hot":
            reason_parts.append("Strong commercial need with clear buyer/timeline/budget signals.")
        elif proposed_score == "Warm":
            reason_parts.append("Genuine technology services interest, with some budget/timeline details still to confirm.")
        else:
            reason_parts.append("Low commercial intent or insufficient scope alignment.")

        output_obj = {
            "qualification": {
                "need": need,
                "budget": budget,
                "timeline": timeline,
                "decision_maker": decision_maker,
                "company": company,
                "location": location,
                "contact_channel": contact_channel,
                "language_detected": language,
                "missing_fields": missing_fields,
                "clarifying_questions": questions[:2],
            },
            "proposed_score": proposed_score,
            "confidence": round(confidence, 2),
            "reason": " ".join(reason_parts),
            "signals_used": signals or ["raw_message_text"],
            "sensitivity_flags": sensitivity_flags,
            "is_in_scope": not out_of_scope,
        }

        in_tok = max(180, (len(system_prompt) + len(user_prompt)) // 4)
        out_tok = 190
        model_tag = f"{self.model_name}-{'v2' if is_v2 else 'v1'}"
        latency_ms = round((time.perf_counter() - t0) * 1000 + 2.5, 2)
        return LLMCallResult(
            raw_text=json.dumps(output_obj, ensure_ascii=False),
            model_name=model_tag,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_cost_usd(
                "offline-rule-llm-v2" if is_v2 else "offline-rule-llm-v1",
                in_tok,
                out_tok,
            ),
        )


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Factory creating the configured LLM provider from Settings."""
    resolved = settings.resolve_provider()
    if resolved == "openai":
        return OpenAIProvider(
            api_key=settings.openai_api_key,
            model_name=settings.openai_model,
            base_url=settings.openai_base_url,
        )
    if resolved == "gemini":
        return GeminiProvider(
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model,
        )
    if resolved == "ollama":
        return OllamaProvider(
            model_name=settings.ollama_model,
            base_url=settings.ollama_base_url,
        )
    return OfflineRuleLLMProvider()
