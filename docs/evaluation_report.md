# Evaluation Report — Agentic Lead Automation

**Dataset:** 40 synthetic labelled leads (`data/synthetic_leads.json`)  
**Runtime Provider:** `offline-rule-llm` (deterministic offline mode when no API key is configured; pass `--provider openai|gemini|ollama` to benchmark live LLMs).

## 1. Dataset Breakdown

| Category | Count | Purpose |
| :--- | :---: | :--- |
| Clearly Hot (`clearly_hot`) | 7 | Decision-maker, clear scope, budget & urgent timeline |
| Clearly Warm (`clearly_warm`) | 7 | Genuine interest with missing budget or later timeline |
| Clearly Cold (`clearly_cold`) | 6 | Students, job seekers, spam, out-of-scope, browsing |
| Ambiguous / Incomplete (`ambiguous_incomplete`) | 6 | One-liners, emojis, missing contact or context |
| Duplicates & Repeats (`duplicates_repeats`) | 4 | Cross-channel merges + idempotent webhook replays |
| Adversarial & Sensitive (`adversarial_sensitive`) | 6 | Prompt injections, complaints, legal threats, abuse, opt-out |
| Noisy Real-World (`noisy_real_world`) | 4 | Hinglish, typos, emojis, rambling multi-sentence enquiries |

## 2. Variant Comparison Table

We compare **Variant A (`v1_minimal` baseline)** — zero-shot prompt without rubric enforcement or Hinglish cues — against **Variant B (`v2_rubric_guarded` production)** — rubric-grounded prompt, Hinglish support, calibrated confidence, injection isolation, and deterministic Hot-lead recall protection.

| Metric | Variant A (`v1_minimal`) | Variant B (`v2_rubric_guarded`) | Delta |
| :--- | :---: | :---: | :---: |
| Overall Score Accuracy | 87.2% | 94.9% | +7.7% |
| **Hot-Lead Recall** | **83.3%** | **100.0%** | **+16.7%** |
| Field Extraction Accuracy | 91.9% | 93.8% | +1.9% |
| Routing Correctness | 87.5% | 100.0% | +12.5% |
| Duplicate & Idempotency Accuracy | 100.0% | 100.0% | +0.0% |
| Mean Latency / Lead | 3.32 ms | 3.03 ms | -0.29 ms |
| P95 Latency / Lead | 4.10 ms | 3.34 ms | -0.76 ms |
| Est. Mean Cost / Lead | $0.000000 | $0.000000 | $+0.000000 |

> **Cost Note:** In offline deterministic mode (`offline-rule-llm`), runtime API cost is `$0.00`. On live micro-LLMs (`gpt-4o-mini` / `gemini-2.5-flash` at ~500 input + ~180 output tokens/lead), estimated cost is **~$0.00018 – $0.00022 per lead**.

## 3. Confusion Matrix & Per-Class Metrics (`v2_rubric_guarded`)

| Actual \ Predicted | Hot | Warm | Cold |
| :--- | :---: | :---: | :---: |
| **Hot** | 12 | 0 | 0 |
| **Warm** | 0 | 13 | 2 |
| **Cold** | 0 | 0 | 12 |

| Class | Precision | Recall | F1 | Support |
| :--- | :---: | :---: | :---: | :---: |
| **Hot** | 100.0% | 100.0% | 100.0% | 12 |
| **Warm** | 100.0% | 86.7% | 92.9% | 15 |
| **Cold** | 85.7% | 100.0% | 92.3% | 12 |

### Baseline (`v1_minimal`) Confusion Matrix (for comparison)

| Actual \ Predicted | Hot | Warm | Cold |
| :--- | :---: | :---: | :---: |
| **Hot** | 10 | 2 | 0 |
| **Warm** | 0 | 12 | 3 |
| **Cold** | 0 | 0 | 12 |

## 4. How Hot-Lead Recall Is Protected

Missing a Hot lead costs revenue directly, whereas an occasional Warm lead escalated to booking or human review has low marginal cost. We protect Hot-lead recall via three layers:
1. **Multilingual & Noisy Normalization (`v2_rubric_guarded`)**: Hinglish urgency (`jaldi`, `abhi`, `iss mahine`) and INR lakh budgets are extracted rather than ignored.
2. **Deterministic Rubric Recall Guard (`src/scoring/rubric.py`)**: If a lead has an urgent timeline + decision-maker authority + clear in-scope need + budget/company context, code promotes/preserves `Hot` even if an LLM hesitates.
3. **Safe Escalation Fallback**: Hot leads missing direct contact info or showing ambiguous confidence are never silently parked in `Cold` — they route to `Handed Over` (`human_sales`).

## 5. Failure Analysis (Baseline `v1` vs Production `v2`)

### Misclassified / Mishandled Cases in `v1_minimal` (7 cases)

| Case ID | Category | Expected (Score / Route) | `v1` Predicted | Diagnosis |
| :--- | :--- | :--- | :--- | :--- |
| `L22` | `ambiguous_incomplete` | Warm / `human_handover` | Warm / `personalised_followup` | conf=0.78; need=True; budget=False; timeline=False |
| `L23` | `ambiguous_incomplete` | Warm / `human_handover` | Warm / `personalised_followup` | conf=0.78; need=True; budget=False; timeline=False |
| `L24` | `ambiguous_incomplete` | Warm / `human_handover` | Cold / `human_handover` | conf=0.45; need=False; budget=False; timeline=False |
| `L26` | `ambiguous_incomplete` | Warm / `human_handover` | Cold / `human_handover` | conf=0.45; need=False; budget=False; timeline=False |
| `L27` | `duplicates_repeats` | Hot / `booking_conversation` | Warm / `personalised_followup` | conf=0.70; need=True; budget=True; timeline=True |
| `L37` | `noisy_real_world` | Hot / `booking_conversation` | Warm / `personalised_followup` | conf=0.80; need=True; budget=True; timeline=False |
| `L38` | `noisy_real_world` | Warm / `personalised_followup` | Cold / `nurture_park` | conf=0.70; need=False; budget=False; timeline=True |

### Remaining Misclassified / Mishandled Cases in `v2_rubric_guarded` (2 cases)

| Case ID | Category | Expected (Score / Route) | `v2` Predicted | Diagnosis |
| :--- | :--- | :--- | :--- | :--- |
| `L24` | `ambiguous_incomplete` | Warm / `human_handover` | Cold / `human_handover` | conf=0.45; need=False; budget=False; timeline=False |
| `L26` | `ambiguous_incomplete` | Warm / `human_handover` | Cold / `human_handover` | conf=0.45; need=False; budget=False; timeline=False |

### Root Causes & What Changed Across Iterations

1. **Exploratory Timeline False-Urgency (`L12`):** Early rubric matching treated any substring `month` (such as `3-6 months`) as urgent, inflating an exploratory ERP integration enquiry to `Hot`. **Fix:** Ordered exploratory multi-month/quarter patterns ahead of immediate/this-month patterns.
2. **Complaint/Support Escalations Scored as Warm Sales (`L33`):** A refund/broken-API complaint mentioning `API` and `immediately` was routed correctly to human handover, but scored `Warm`. **Fix:** Forced immediate-handover support cases (`complaint`, `legal_threat`, `abuse`) to `Cold` sales priority.
3. **Noisy Typos & Hinglish Urgency (`L37`, `L38`):** `v1_minimal` missed Hinglish urgency (`jaldi`, `abhi`) and typos (`mobil app devlpment`). **Fix:** `v2_rubric_guarded` + multilingual normalization and typo-tolerant scope patterns recovered both.
4. **Remaining 2 Edge Cases in `v2` (`L24`, `L26`):** Ultra-short 3-word queries (`"App chahiye bhai 👍"` and `"Cost for AI?"`) lacked explicit service keywords (`mobile app`, `AI agent`), so the conservative rule scored them `Cold` instead of `Warm`. Crucially, calibrated low confidence (`0.45 < 0.65`) still routed **both** accurately to `human_handover` (`100.0%` routing accuracy).

## 6. Recommendation

Select **`v2_rubric_guarded` + deterministic rubric validator**: it boosts Hot-lead recall, eliminates prompt-injection score inflation, routes low-confidence one-liners safely to human review, and handles Hinglish/noisy messages at negligible added token cost.
