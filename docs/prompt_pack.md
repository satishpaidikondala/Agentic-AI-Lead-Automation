# Prompt Pack & Structured Schemas

All prompts are stored as versioned YAML bundles in [`prompts/`](../prompts) and validated against Pydantic schemas in [`src/schemas/lead.py`](../src/schemas/lead.py).

## 1. Output JSON Schema Contract (`LLMExtractionOutput`)

Every LLM call is forced into JSON mode and validated against `LLMExtractionOutput`:
- `qualification`:
  - `need`: `string | null`
  - `budget`: `string | null`
  - `timeline`: `string | null`
  - `decision_maker`: `string | null`
  - `company`: `string | null`
  - `location`: `string | null`
  - `contact_channel`: `string | null`
  - `language_detected`: `string` (`en`, `hinglish`, `mixed`)
  - `missing_fields`: `string[]`
  - `clarifying_questions`: `string[]` (max length `2`)
- `proposed_score`: `"Hot" | "Warm" | "Cold"`
- `confidence`: `float` (`0.0` to `1.0`)
- `reason`: `string` (concise 1–2 sentence rationale)
- `signals_used`: `string[]`
- `sensitivity_flags`: `string[]` (`complaint`, `legal_threat`, `abuse`, `human_requested`, `opt_out`)
- `is_in_scope`: `boolean`

## 2. Versioned Prompt Variants

### `v1_minimal` (`1.0.0`) — Baseline
- **File:** [`prompts/v1_minimal.yaml`](../prompts/v1_minimal.yaml)
- **Design:** Minimal zero-shot instruction asking the LLM to extract fields and classify `Hot` / `Warm` / `Cold` matching the JSON schema.
- **Limitations observed in eval:** Under-scores Hinglish urgency/budget cues, lacks explicit confidence calibration for 1-line messages, and provides no structural delimiter around untrusted user input.

### `v2_rubric_guarded` (`2.0.0`) — Production
- **File:** [`prompts/v2_rubric_guarded.yaml`](../prompts/v2_rubric_guarded.yaml)
- **Design improvements:**
  1. **Prompt-injection isolation:** Wraps inbound message in `<untrusted_lead_message>...</untrusted_lead_message>` after deterministic directive sanitization, instructing the model to treat it strictly as data.
  2. **Explicit services ICP & rubric:** Defines Prewise's 4 service lines and BANT criteria inside the system prompt.
  3. **Hinglish & noisy-text normalization:** Instructs normalization of phrases like `"website banwana hai"`, `"jaldi"`, `"budget 5 lakh hai"`.
  4. **Calibrated confidence bands:** Anchors `>= 0.80`, `0.65–0.79`, and `< 0.65` (which routes to human handover).
  5. **Constrained clarifying questions:** Caps generated questions at `<= 2` when critical fields are missing.

## 3. JSON Repair Prompt

Both variants include a dedicated `repair_prompt` executed by `QualificationExtractor` (`src/llm/extractor.py`) whenever JSON parsing or `LLMExtractionOutput.model_validate()` raises an error:
- Supplies the exact Pydantic `ValidationError` / `JSONDecodeError` message and the malformed output back to the model at `temperature=0.0`.
- Preceded by lightweight deterministic cleanup (`extract_json_object` stripping Markdown fences and trailing commas).
- If retries (`LLM_MAX_RETRIES`) are exhausted or timeouts persist, the pipeline records the event in `error_queue` and hands the lead safely to `human_sales`.
