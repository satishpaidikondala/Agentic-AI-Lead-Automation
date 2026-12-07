# Workflow Architecture & Failure Paths

```mermaid
flowchart TD
    A1["Instagram Webhook<br/>(DM / Comment / Lead Form)"] --> B["Step 1: Capture & Normalise<br/>(src/ingestion/normalizer.py)"]
    A2["Website Contact Form<br/>(JSON Webhook)"] --> B

    B --> C{"Idempotency Check<br/>processed_events table"}
    C -- "Already Processed" --> Z1["Return Cached Result<br/>(Zero Duplicate Actions)"]
    C -- "New Event" --> D["Pre-LLM Guardrails<br/>(Injection, Opt-out, Sensitive, PII Mask)"]

    D --> E{"CRM De-duplication<br/>Match email / phone / @handle / external_id"}
    E -- "Match Found" --> F1["Merge Contact & Sources<br/>Append Activity History"]
    E -- "New Person" --> F2["Create LeadRecord (Status: New)"]
    F1 --> G{"Opt-Out Requested<br/>or Already Opted-out?"}
    F2 --> G

    G -- "Yes" --> Z2["Status -> Opted-out<br/>Block All Sales Messages"]
    G -- "No" --> H["Status -> Qualifying<br/>Step 2: Schema-Validated LLM Extractor"]

    H --> I{"Valid JSON +<br/>Pydantic Schema?"}
    I -- "Malformed / Invalid" --> J["Retry with JSON Repair Prompt<br/>(Up to LLM_MAX_RETRIES)"]
    J -- "Repaired" --> K
    J -- "Exhausted / Timeout" --> ERR1["Enqueue in error_queue<br/>Fallback -> Handed Over (human_sales)"]

    I -- "Valid" --> K["Step 4: Deterministic Rubric &<br/>Hot-Lead Recall Guard (Status -> Scored)"]

    K --> L{"Sensitive Flag,<br/>Injection, or Conf < 0.65?"}
    L -- "Yes" --> M1["Status -> Handed Over<br/>Owner: human_support / human_sales"]
    L -- "No" --> N{"Automated Messages<br/>< MAX_PER_LEAD?"}
    N -- "Limit Reached" --> M1
    N -- "Allowed" --> O{"Lead Score"}

    O -- "Hot" --> P1["Booking Conversation<br/>Approved Google Meet / Teams Slots<br/>Status -> Follow-up Sent -> Booked"]
    O -- "Warm" --> P2["Personalised Follow-up<br/>Need + 1-2 Clarifying Questions<br/>Status -> Follow-up Sent"]
    O -- "Cold" --> P3["Low-Touch Nurture / Park<br/>Status -> Nurture"]

    P1 --> Q{"Delivery + Output<br/>Guardrail Check"}
    P2 --> Q
    Q -- "Success" --> R["Persist Lead, Masked Audit Log<br/>& Idempotency Key"]
    Q -- "Delivery Failed After Retries" --> ERR2["Enqueue in error_queue<br/>Fallback -> Handed Over (human_sales)"]
    M1 --> R
    P3 --> R
    ERR1 --> R
    ERR2 --> R
```
