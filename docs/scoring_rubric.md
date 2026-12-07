# Lead Scoring Rubric (One-Page Definition)

## Why This Rubric Fits a Technology-Services Business
Unlike high-volume SaaS self-serve products, a technology-services agency sells scoped engineering engagements (custom apps, AI workflows, cloud/data projects) where delivery capacity is finite and discovery calls consume senior architect time. A useful services rubric must prioritize **commercial scope fit + buyer authority + urgency + budget readiness**, while avoiding two costly failures:
1. **Losing urgent, funded buyers** because their message arrived informally via Instagram DM or Hinglish.
2. **Wasting architect calls** on student assignments, job seekers, spam, or uncalibrated one-liners.

---

## Signal Weights (0–100 Points)

| Dimension | Max Points | Scoring Criteria |
| :--- | :---: | :--- |
| **1. In-Scope Service Need** | **25** | Clear match to Web/Mobile Apps, AI Workflows/Agents, Cloud/DevOps, or Data/Analytics (+25). Out-of-scope / spam forces **0 total** and `Cold`. |
| **2. Budget Readiness** | **25** | Meaningful commercial budget stated e.g. `$15k+`, `₹5 lakh+` (+25). Minimal/hobby budget e.g. `₹500`, `free` (+5). Unstated (+0). |
| **3. Timeline / Urgency** | **25** | Immediate / near-term (`ASAP`, `this week`, `this month`, `3-4 weeks`, `jaldi`, `abhi`) (+25). Exploratory (`next quarter`, `3-6 months`) (+12). |
| **4. Decision-Maker Authority** | **15** | Founder, CEO, CTO, VP, Director, Head/Lead (+15). Student / intern / job seeker forces `Cold`. |
| **5. Company & Reachability** | **10** | Named business/company (+5) + verified email, phone, or handle (+5). |

---

## Classification Thresholds & Routing

| Score | Rubric & Signal Conditions | Default Route |
| :--- | :--- | :--- |
| **Hot** | `>= 70 points` (or urgent timeline + decision-maker + clear need + budget/company context via Hot-lead recall protection) AND `confidence >= 0.65`. | Automated consultation booking conversation with approved **Google Meet / Microsoft Teams** slots. |
| **Warm** | `25–69 points` — genuine in-scope interest, typically missing budget or targeting a 2–6 month exploratory horizon. | Automated personalised follow-up acknowledging need + asking **1–2 targeted clarifying questions**. |
| **Cold** | `< 25 points`, out-of-scope, student/job seeker, spam, or `"just browsing"`. | Low-touch resource nurture / parked (`Nurture`). |

---

## Guardrail Overrides (Enforced in Code)
- **Low Confidence (`< 0.65`):** Routed immediately to **Human Review (`Handed Over`)** regardless of score label.
- **Missing Info Conservative Rule:** Leads missing `>= 3` of `{need, budget, timeline, contact}` are capped at `Warm`/`Cold` and routed to clarifying questions or human review — never auto-booked.
- **Sensitive Cases (`complaint`, `legal_threat`, `abuse`, `human_requested`):** Forced to `Handed Over` (`human_support` or `human_sales`).
- **Prompt-Injection Attempts:** Score cannot be inflated to `Hot`; confidence is capped `< 0.65` and routed to human review.
- **Opt-Out:** Immediately transitions to `Opted-out` and blocks all automated outbound messages.
