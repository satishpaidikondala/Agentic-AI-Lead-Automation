# Reflection — Limitations, Cost/Latency, and Next Steps

## Limitations
1. **Offline vs. Live LLM Variance:** The default offline mode (`OfflineRuleLLMProvider`) guarantees deterministic, zero-cost reproducibility in CI and local reviews, whereas live LLMs (`gpt-4o-mini`, `gemini-2.5-flash`) handle broader paraphrasing and nuanced intent at the cost of occasional API latency spikes and non-determinism.
2. **Single-Turn Follow-up State:** Currently, clarifying questions are sent and booking slots are confirmed via API/UI actions (`/api/leads/{id}/book`), rather than maintaining an asynchronous multi-turn Instagram DM / email inbox listener.
3. **Rule-Based Injection/Sensitivity Patterns:** Pre-LLM regex detectors catch common injection and legal/abuse phrases cleanly with zero latency, but sophisticated adversarial obfuscation still relies on the LLM system prompt boundary + deterministic BANT rubric validation.

## Cost & Latency Profile
- **Offline / Deterministic Mode:** `~3.0 ms` mean latency per lead (`3.2 ms` p95) and `$0.00` API cost.
- **Live Micro-LLM Mode (`gpt-4o-mini` / `gemini-2.5-flash`):** ~`400–650` input tokens + `~180` output tokens per lead, costing approximately **`$0.00018 – $0.00025` per lead** (~`$0.20` per 1,000 leads) with `600–1,400 ms` typical end-to-end latency.
- **Failure Overhead:** JSON repair retries add ~1 extra call only on malformed outputs; idempotent replays and opt-out fast-paths incur `0` LLM calls.

## What I Would Do Next
1. **Live Meta Graph API & Calendar Integration:** Connect verified Instagram Messaging webhooks (with `X-Hub-Signature-256` HMAC verification) and Google Calendar / Microsoft Graph APIs to fetch real-time architect availability instead of static approved slots.
2. **Active Feedback-Driven Calibration:** Export `human_feedback_label` corrections from the CRM weekly to automatically expand the `synthetic_leads.json` regression suite and tune rubric thresholds.
3. **Observability & Tracing:** Emit OpenTelemetry / Langfuse spans per pipeline stage (`normalizer`, `guardrails`, `extractor`, `rubric`, `dispatcher`) for production alerting on confidence drift or error-queue spikes.
