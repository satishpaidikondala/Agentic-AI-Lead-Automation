# Prewise Agentic AI Lead Automation

An end-to-end agentic lead capture, qualification, CRM storage, scoring, routing, and human-handover workflow built for **Prewise** (AI Engineer Evaluation Assignment).

---

## Architecture & Flow

1. **Capture & Normalise (`src/ingestion/normalizer.py`)**: Accepts Instagram (`dm`, `comment`, `lead_form`) and Website form webhook payloads, extracts inline contact clues, normalises emails/phones/handles, and produces a canonical `NormalizedLead` with a deterministic `idempotency_key`.
2. **Pre-LLM Guardrails (`src/guardrails/`)**: Detects prompt injections, opt-out requests, complaints, legal threats, abuse, and human-escalation requests; strips untrusted directives; and masks PII (`mask_dict`) before logging.
3. **Qualify (`src/llm/extractor.py`)**: Uses versioned YAML prompts (`prompts/v2_rubric_guarded.yaml`) wrapped with `<untrusted_lead_message>` boundaries to extract `LLMExtractionOutput` (Pydantic-validated JSON) with automatic retry and JSON repair on malformed outputs.
4. **Store & Deduplicate (`src/crm/`)**: Persists leads, `processed_events` (idempotency), `audit_logs`, and `error_queue` in SQLite (zero-config default) or Supabase (`supabase/migrations/001_init.sql`). Enforces valid `LeadStatus` transitions strictly in Python (`src/crm/state_machine.py`) and merges cross-channel duplicates by normalized email, phone, handle, or external ID.
5. **Score (`src/scoring/rubric.py`)**: Validates LLM proposals against a 100-point technology-services BANT rubric, calibrates confidence, prevents injection score inflation, and protects Hot-lead recall.
6. **Act (`src/actions/dispatcher.py`)**:
   - **Hot**: Initiates consultation booking with approved Google Meet / Microsoft Teams slots.
   - **Warm**: Sends constrained personalised follow-up with 1–2 clarifying questions.
   - **Cold**: Parks in low-touch nurture.
   - **Low Confidence (`< 0.65`) / Sensitive / Injection / Rate-Limited**: Escalates immediately to `Handed Over` (`human_sales` or `human_support`).
   - **Opted-out**: Transitions to `Opted-out` and blocks all outbound sales messages.

See [`docs/workflow_diagram.md`](docs/workflow_diagram.md) for the full Mermaid architecture and failure-path diagram.

---

## Stack Justification

- **Python 3.11+ / FastAPI / Pydantic v2**: Strong runtime schema validation (`LLMExtractionOutput`, webhook payloads), clean dependency injection, and instant REST + HTML dashboard hosting without separate frontend build tooling.
- **Direct `httpx` Multi-Provider LLM Adapter (`OpenAI` / `Gemini` / `Ollama` + `OfflineRuleLLMProvider`)**: Zero lock-in to heavy agent frameworks; supports real cloud/local models via `.env` while keeping tests and the 40-lead evaluation suite 100% reproducible offline.
- **SQLite + Supabase Migration (`supabase/migrations/001_init.sql`)**: Zero-config local persistence out of the box with a drop-in Supabase PostgREST adapter (`STORAGE_BACKEND=supabase`) for production deployment.
- **Simulated Notifier + Webhook Relay**: Meta Instagram Messaging API requires business app review; simulated delivery logs every message cleanly for local demos and can switch to an HTTP relay (`DELIVERY_MODE=webhook`) via environment variables.

---

## Key Assumptions

- **Confidence Handover Threshold:** `0.65` (`CONFIDENCE_HANDOVER_THRESHOLD`). Any lead below this threshold goes to human review rather than automated outreach.
- **Clarifying Questions Limit:** Maximum `2` questions per message so leads are not overwhelmed on Instagram DMs or email.
- **Automated Outreach Rate Limit:** Maximum `3` automated messages per lead (`MAX_AUTOMATED_MESSAGES_PER_LEAD=3`); a 4th trigger automatically hands over to a human.
- **Conservative Missing-Info Rule:** Leads missing `3+` critical fields (`need`, `budget`, `timeline`, `contact`) cannot be auto-scored `Hot` or auto-booked.
- **Synthetic Data Only:** All test cases, sample webhooks, and `.example` addresses are synthetic.

---

## Quick Start

### 1. Setup Environment
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```
*(Optional)* Set `OPENAI_API_KEY`, `GEMINI_API_KEY`, or `OLLAMA_MODEL` in `.env` to run against a live LLM. By default (`LLM_PROVIDER=auto`), the system uses `OpenAI` or `Gemini` if keys are present, otherwise falls back to the deterministic offline mode.

### 2. Run Automated Tests
```powershell
pytest -v
```

### 3. Run the 40-Lead Evaluation Harness
```powershell
python -m src.eval.run_eval
```
Outputs structured metrics to `reports/eval_results.json` and the comparative report to [`docs/evaluation_report.md`](docs/evaluation_report.md). To evaluate with a live provider:
```powershell
python -m src.eval.run_eval --provider openai
```

### 4. Launch Web Dashboard & Webhook Simulator
```powershell
uvicorn src.api.app:app --reload
```
Open **http://127.0.0.1:8000** in your browser to replay Hot, Warm, Cold, Hinglish, Cross-Channel Duplicate, and Adversarial Injection leads interactively, inspect PII-masked audit logs, confirm Meet bookings, and submit human-review feedback.

### 5. Run with Docker (Optional)
```powershell
docker compose up --build
```
The containerized FastAPI server + dashboard listens on **http://127.0.0.1:8000** with persistent SQLite storage mounted to `lead_storage` (`/app/storage/prewise_leads.db`). You can also run tests or the evaluation harness inside the container:
```powershell
docker compose run --rm lead-agent pytest -v
docker compose run --rm lead-agent python -m src.eval.run_eval
```

---

## Project Deliverables Index

| Deliverable | Location |
| :--- | :--- |
| Codebase & Tests | `src/`, `tests/`, `supabase/migrations/001_init.sql` |
| Workflow Diagram | [`docs/workflow_diagram.md`](docs/workflow_diagram.md) |
| Prompt Pack | [`prompts/`](prompts) & [`docs/prompt_pack.md`](docs/prompt_pack.md) |
| Scoring Rubric | [`docs/scoring_rubric.md`](docs/scoring_rubric.md) |
| Evaluation Harness & Report | [`src/eval/run_eval.py`](src/eval/run_eval.py) & [`docs/evaluation_report.md`](docs/evaluation_report.md) |
| Mini PRD | [`docs/mini_prd.md`](docs/mini_prd.md) |
| Reflection | [`docs/reflection.md`](docs/reflection.md) |

---

## AI Coding Assistant Disclosure
An AI coding assistant was used during development to scaffold boilerplate modules, structure the synthetic evaluation dataset, and draft documentation and unit tests. All architecture decisions, state-machine rules, scoring weights, guardrail patterns, evaluation metrics, and failure analyses were reviewed, executed, and verified directly against the test suite and evaluation harness.
