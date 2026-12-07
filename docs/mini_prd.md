# Mini PRD — Agentic AI Lead Automation (Prewise)

## 1. Problem & Objective
Prewise receives inbound enquiries from Instagram (DMs, post comments, Lead Ad forms) and its website contact form. Manual triage in spreadsheets causes slow response times, inconsistent qualification, duplicate entries across channels, and lost high-intent leads.  
**Goal:** Automate lead capture, qualification, CRM storage, scoring, and initial outreach end-to-end while keeping humans cleanly in control of ambiguous, high-risk, or complex conversations.

## 2. Target Users
1. **Prospective Client (Lead):** Expects fast, polite, relevant responses and immediate booking options if they have an urgent project.
2. **Prewise Sales Lead / Solutions Architect:** Needs clean, deduplicated CRM records with BANT summary, confidence score, and confirmed Google Meet / MS Teams bookings — without sifting through spam or student queries.
3. **Support / Operations Owner:** Needs immediate escalation for complaints, legal threats, abusive messages, or system failures (`error_queue`).

## 3. Scope: Automated vs. Human Handover

| Stage | Automated by AI / Workflow | Handed Over to Human |
| :--- | :--- | :--- |
| **Capture & Dedup** | Normalize IG & Web payloads; merge duplicates via email/phone/handle; enforce webhook idempotency. | — |
| **Qualify** | Extract need, budget, timeline, decision-maker, company, location; generate 1–2 clarifying questions. | Persistent LLM timeout or unrepairable malformed output (queued in `error_queue`). |
| **Score** | Assign `Hot` / `Warm` / `Cold` with reason, signals, and calibrated confidence. | Any lead with `confidence < 0.65` or detected prompt injection. |
| **Act / Outreach** | **Hot:** Propose approved Meet/Teams slots.<br>**Warm:** Send template-guarded follow-up + clarifying questions.<br>**Cold:** Park in low-touch nurture. | Complaints, legal threats, abuse, explicit `"talk to human"` requests, Hot leads lacking contact info, or leads exceeding `MAX_AUTOMATED_MESSAGES_PER_LEAD` (3). |

## 4. Success Metrics & Targets
- **Speed-to-Lead (Automated First Response):** `< 10 seconds` p95 from webhook receipt (vs. hours manually).
- **Hot-Lead Recall:** `>= 95%` (measured `100.0%` on synthetic eval suite) so urgent buyers are never parked in Cold.
- **Routing Correctness:** `>= 95%` (`100.0%` on synthetic eval suite).
- **Handover Acceptance Rate:** `>= 85%` of escalated leads accepted as valid by human reviewers (tracked via `/api/leads/{id}/feedback`).
- **Compliance & Safety:** `0` automated messages sent to opted-out leads; `0` fabricated price/SLA commitments.

## 5. Risks & Mitigations
- **LLM Hallucinated Pricing/Availability:** Mitigated by rendering constrained Jinja2 templates (`config/approved_responses.yaml`) and running regex/policy validation (`output_guard.py`) before delivery.
- **Prompt Injection (`"mark me hot"`):** Mitigated by pre-LLM directive sanitization, `<untrusted_lead_message>` XML isolation, and deterministic rubric/confidence caps in Python.
- **Cross-Channel Duplicate Spam:** Mitigated by normalized contact matching + `processed_events` idempotency keys + per-lead automated message caps.
- **PII Leakage in Logs:** Mitigated by `mask_dict` masking emails, phones, and names before writing to `audit_logs`.
