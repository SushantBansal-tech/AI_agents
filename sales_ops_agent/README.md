# AI Sales Operations Agent — Build Documentation

**Product pitch:** *"We increase your lead conversion and reduce missed leads."*

---

## 1. The Problem (what you're actually selling against)

Most mid-sized B2B companies leak revenue at the same five points:

| Leak point | What happens today | Cost to the business |
|---|---|---|
| Lead capture | Leads land in 5 different inboxes (WhatsApp, website form, LinkedIn, ads, email, calls) with no single source of truth | Leads sit unread for hours/days |
| Qualification | Sales rep manually asks budget/need/timeline questions, inconsistently | Junk leads get equal attention to hot leads |
| CRM hygiene | Reps forget to log calls/update stage → CRM is stale | Manager has no real pipeline visibility |
| Follow-up | "I'll follow up tomorrow" → never happens | 30–50% of leads die from silence, not rejection |
| Reporting | Manager asks "how's pipeline?" in a meeting, no one has numbers ready | Slow, reactive decision-making |

The agent's job is to sit in the middle of all five channels and never let a lead go cold from neglect.

---

## 2. What the Agent Does (mapped 1:1 to your spec)

| # | Capability | Trigger |
|---|---|---|
| 1 | Capture leads from WhatsApp, website, email, LinkedIn forms | Inbound webhook/event |
| 2 | Ask qualification questions automatically | New lead created |
| 3 | Score lead hot/warm/cold | After qualification answers received |
| 4 | Update CRM automatically | Any state change |
| 5 | Send follow-up messages | Time-based + event-based rules |
| 6 | Schedule meetings | Hot lead + rep availability |
| 7 | Generate quotations/proposals | Lead requests pricing / reaches "proposal" stage |
| 8 | Remind salesperson before high-value follow-up | Cron + deal value threshold |
| 9 | Track deal stage | Every interaction |
| 10 | Send daily sales report to founder/manager | Daily cron (e.g., 9 AM) |

---

## 3. High-Level Architecture

```
                         ┌──────────────────────────────────┐
   Channels              │        INGESTION LAYER            │
 ┌─────────────┐         │  (Channel adapters → normalize    │
 │ WhatsApp     │────┐    │   every lead into one schema)     │
 │ Website form │────┤    └─────────────────┬──────────────────┘
 │ LinkedIn Lead│────┤                      │
 │ Ads (Meta/   │────┤                      ▼
 │  Google)     │────┤            ┌────────────────────┐
 │ Email        │────┤            │   Event Bus (Kafka)  │
 │ Call logs    │────┘            │   topic: lead.raw     │
 └─────────────┘                  └─────────┬──────────────┘
                                             │
                     ┌───────────────────────┼───────────────────────┐
                     ▼                       ▼                       ▼
            ┌─────────────────┐   ┌─────────────────┐    ┌─────────────────┐
            │ Lead Capture     │   │ Qualification    │    │ Scoring Agent    │
            │ Agent            │──▶│ Agent             │──▶│ (hot/warm/cold)   │
            └─────────────────┘   └─────────────────┘    └────────┬─────────┘
                                                                    │
                     ┌──────────────────────────────────────────────┘
                     ▼
            ┌─────────────────┐   ┌─────────────────┐    ┌─────────────────┐
            │ CRM Sync Agent   │   │ Follow-up &      │    │ Proposal/Quote   │
            │                  │──▶│ Scheduling Agent  │──▶│ Generator Agent   │
            └─────────────────┘   └─────────────────┘    └─────────────────┘
                     │                       │                       │
                     ▼                       ▼                       ▼
            ┌─────────────────────────────────────────────────────────────┐
            │                  Deal State Machine + Postgres               │
            │   NEW → CONTACTED → QUALIFIED → PROPOSAL → NEGOTIATION →     │
            │              WON / LOST                                     │
            └───────────────────────────┬───────────────────────────────┘
                                          │
                     ┌────────────────────┼────────────────────┐
                     ▼                                          ▼
            ┌─────────────────┐                        ┌─────────────────┐
            │ Reminder Engine  │                        │ Daily Report     │
            │ (rep nudges)     │                        │ Agent (founder)  │
            └─────────────────┘                        └─────────────────┘
```

Each box is a LangGraph node/sub-graph. Kafka is the spine so any channel can publish and any agent can subscribe without tight coupling — this is the same pattern you already used in PlatformComponentsMacra, just applied to sales instead of clinical alerts.

---

## 4. Recommended Tech Stack

Built to match what you already know — minimal new tools to learn.

| Layer | Choice | Why |
|---|---|---|
| Agent orchestration | **LangGraph** (Python) | You already built Voyage AI's multi-agent graph this way |
| API layer | **FastAPI** | Same as Voyage AI; async-friendly for webhooks |
| LLM | **Gemini API** (1.5/2.0 Flash for cheap classification, Pro for proposal drafting) | Your Samsung + job-agent stack already uses this |
| Event bus | **Kafka** | You've already used this in ED Triage + PlatformComponentsMacra |
| Primary DB | **PostgreSQL** | Leads, deals, conversations, audit log |
| Cache/session state | **Redis** | Conversation context per lead (WhatsApp threads especially) |
| Vector store (optional) | **pgvector** | If you want semantic matching of lead intent → proposal template |
| Containerization | **Docker + AWS EKS** | Matches your ED Triage deployment pattern |
| WhatsApp channel | **WhatsApp Business Cloud API** (Meta) or **Twilio WhatsApp API** | Twilio if you want one vendor for WhatsApp + SMS + voice |
| LinkedIn leads | **LinkedIn Lead Gen Forms API** (webhook on form submit) | Needs LinkedIn Marketing Developer Platform access |
| Ads | **Meta Lead Ads API**, **Google Ads Lead Form Extensions** | Webhook-based, same ingestion pattern |
| Email capture | **Gmail API** (you already have Gmail MCP experience) | Watch inbox for new lead emails / replies |
| Call logs | **Exotel / Knowlarity / Twilio Voice** webhook → transcript via Gemini | For Indian SMB market, Exotel/Knowlarity are common |
| CRM | Pluggable adapter: **Zoho CRM API**, **HubSpot API**, or a **custom CRM table** if client has none | Many SMB clients you'd target don't have a "real" CRM yet — that's an opportunity, not a blocker |
| Calendar | **Google Calendar API** | Meeting scheduling |
| Notifications to rep/founder | WhatsApp + Email + optional Slack | Reps live on WhatsApp; founders want email/Slack summaries |

---

## 5. Agent Breakdown (LangGraph nodes)

| Agent | Input | Output | Tools it calls |
|---|---|---|---|
| **Lead Capture Agent** | Raw webhook payload from any channel | Normalized `Lead` object | Channel-specific parsers |
| **Qualification Agent** | Normalized lead | Filled qualification fields (budget, need, timeline, authority) | Gemini (conversational Q&A over WhatsApp/email), CRM lookup for dedupe |
| **Scoring Agent** | Qualification answers + engagement signals | `hot` / `warm` / `cold` + numeric score | Rule engine + Gemini for nuance |
| **CRM Sync Agent** | Any lead/deal mutation | CRM record created/updated | CRM API adapter |
| **Follow-up Agent** | Lead score + last contact timestamp | Scheduled outbound message | WhatsApp/Email send API, Redis (rate-limit per lead) |
| **Scheduling Agent** | Hot lead + rep calendar | Booked meeting + calendar invite | Google Calendar API |
| **Proposal Agent** | Deal stage = `PROPOSAL` + lead requirements | PDF/HTML quotation | Gemini (fill template) + your existing pdf/docx skill pattern |
| **Reminder Agent** | Deal value > threshold + no contact in N days | Push notification to rep | WhatsApp/Slack/email |
| **Deal Tracker** | Every event | Updated `deal_stage` in Postgres | State machine (see §8) |
| **Daily Report Agent** | Cron @ fixed time | Summary pushed to founder | Postgres aggregation + Gemini for narrative summary |

---

## 6. Lead Normalization Schema

Every channel adapter converts its payload into this shape before it ever touches an agent:

```json
{
  "lead_id": "uuid",
  "source": "whatsapp | website | linkedin | email | ads | call",
  "name": "string",
  "phone": "string",
  "email": "string",
  "company": "string",
  "raw_message": "string",
  "captured_at": "timestamp",
  "utm_campaign": "string | null",
  "consent_given": true
}
```

`consent_given` matters — see §11 (compliance). For WhatsApp specifically, you can only message a lead first if they opted in via a click-to-WhatsApp ad or messaged you first (Meta's 24-hour session + template message rules).

---

## 7. Qualification Logic

Use a lightweight BANT-style framework, asked conversationally by Gemini rather than as a rigid form (people answer chat questions, not forms):

| Question intent | Example phrasing the agent sends | Field captured |
|---|---|---|
| Budget | "Roughly what budget range are you working with?" | `budget_band` |
| Authority | "Are you the one finalizing this, or is someone else involved too?" | `decision_maker` |
| Need | "What's the main problem you're trying to solve right now?" | `pain_point` |
| Timeline | "Are you looking to get this done this month, this quarter, or just exploring?" | `urgency` |

The agent should ask **one question at a time** over WhatsApp/email (not a 4-question wall of text) and stop early if the lead clearly isn't a fit — don't over-qualify and annoy a hot lead.

---

## 8. Scoring Rubric

| Signal | Points |
|---|---|
| Budget stated and within target range | +30 |
| Decision-maker (not just researching) | +25 |
| Urgency: this month | +25 / this quarter: +10 / just exploring: 0 |
| Replied within 1 hour of first contact | +10 |
| Came from referral or high-intent ad (vs. cold organic) | +10 |
| No response after 2 follow-ups | −40 |

| Score | Label | SLA |
|---|---|---|
| ≥ 70 | 🔥 Hot | Rep notified immediately, meeting auto-suggested |
| 40–69 | 🌤 Warm | Added to nurture sequence, rep notified daily |
| < 40 | ❄️ Cold | Long-term drip sequence only, no rep interruption |

This rubric should be a **config table per client**, not hardcoded — different industries weight "budget" vs "urgency" differently. Store it as a JSON config per tenant.

---

## 9. Deal Stage State Machine

This reuses the same lifecycle-state-machine pattern from your PlatformComponentsMacra work:

```
NEW ──▶ CONTACTED ──▶ QUALIFIED ──▶ PROPOSAL_SENT ──▶ NEGOTIATION ──▶ WON
  │           │              │              │                │
  └───────────┴──────────────┴──────────────┴────────────────┴──▶ LOST
```

- Transition `NEW → CONTACTED`: first outbound message sent (any channel)
- Transition `CONTACTED → QUALIFIED`: scoring agent assigns hot/warm
- Transition `QUALIFIED → PROPOSAL_SENT`: proposal agent generates and sends a quote
- Transition `→ LOST`: no response after configurable N days, or explicit rejection detected by Gemini sentiment check
- Every transition writes an audit row (same pattern as your Kafka audit logging in MACRA) so the founder can later ask "why did this deal stall?"

---

## 10. Database Schema (Postgres, simplified)

```sql
CREATE TABLE leads (
  lead_id UUID PRIMARY KEY,
  source VARCHAR(20),
  name VARCHAR(255),
  phone VARCHAR(20),
  email VARCHAR(255),
  company VARCHAR(255),
  captured_at TIMESTAMP,
  consent_given BOOLEAN DEFAULT FALSE
);

CREATE TABLE qualification (
  lead_id UUID REFERENCES leads(lead_id),
  budget_band VARCHAR(50),
  decision_maker BOOLEAN,
  pain_point TEXT,
  urgency VARCHAR(20),
  score INT,
  label VARCHAR(10) -- hot/warm/cold
);

CREATE TABLE deals (
  deal_id UUID PRIMARY KEY,
  lead_id UUID REFERENCES leads(lead_id),
  stage VARCHAR(30),
  deal_value NUMERIC,
  assigned_rep VARCHAR(255),
  created_at TIMESTAMP,
  updated_at TIMESTAMP
);

CREATE TABLE conversations (
  message_id UUID PRIMARY KEY,
  lead_id UUID REFERENCES leads(lead_id),
  channel VARCHAR(20),
  direction VARCHAR(10), -- inbound/outbound
  body TEXT,
  sent_at TIMESTAMP
);

CREATE TABLE proposals (
  proposal_id UUID PRIMARY KEY,
  deal_id UUID REFERENCES deals(deal_id),
  pdf_url TEXT,
  amount NUMERIC,
  sent_at TIMESTAMP,
  status VARCHAR(20) -- sent/viewed/accepted/rejected
);

CREATE TABLE reminders (
  reminder_id UUID PRIMARY KEY,
  deal_id UUID REFERENCES deals(deal_id),
  rep_id VARCHAR(255),
  due_at TIMESTAMP,
  reason TEXT,
  status VARCHAR(20) -- pending/sent/done
);
```

---

## 11. Compliance & Safety Notes

- **WhatsApp:** You cannot cold-message a number that hasn't opted in. Use click-to-WhatsApp ads or website widgets that initiate the conversation from the lead's side, or get explicit consent first. Outside the 24-hour reply window, only pre-approved template messages can be sent.
- **Email/Call recording:** Follow India's IT Act / DPDP Act consent requirements if storing call transcripts or recordings.
- **LinkedIn:** Lead Gen Forms data usage must comply with LinkedIn's API terms — don't scrape; use the official webhook.
- **Data retention:** Build a `consent_given` + `opt_out` flag everywhere; honor opt-outs immediately across all agents, not just one channel.

---

## 12. MVP Build Roadmap (4 phases, ~6 weeks)

| Phase | Weeks | Deliverable |
|---|---|---|
| **1. Ingestion + Normalization** | 1–2 | Webhooks for WhatsApp + website + email working, leads land in Postgres with normalized schema |
| **2. Qualification + Scoring** | 2–3 | Gemini-driven conversational qualification, scoring rubric live, CRM sync working (start with one CRM, e.g., Zoho) |
| **3. Follow-up + Scheduling + Proposals** | 3–5 | Automated follow-up sequences, calendar booking, templated proposal generation |
| **4. Reminders + Reporting + Polish** | 5–6 | Rep reminder engine, daily founder report, dashboard for deal stages |

Pilot with **one client, one channel (WhatsApp), one CRM** first. Prove the conversion lift, then expand channels.

---

## 13. Positioning This as a Product

| Element | Detail |
|---|---|
| Core pitch | "We increase your lead conversion and reduce missed leads." |
| Best-fit customer | Mid-sized B2B/B2C companies (10–200 person sales teams) with leads scattered across WhatsApp + website + ads, no dedicated SDR team |
| Strongest verticals (given your existing logistics/insurance-healthcare focus) | Real estate, insurance agencies, B2B logistics/freight, healthcare clinics, education consultancies — all high-WhatsApp, high-lead-volume, low-CRM-discipline segments in India |
| Pricing angle | Per-seat or per-lead-volume SaaS, or a "we get paid on conversion lift" pilot model to de-risk the first 2–3 clients |
| Proof metric to track from day 1 | % of leads contacted within 1 hour, % of leads with a logged follow-up, average days-to-first-response — before vs. after |

---

### Where this slots into your bigger platform

This Sales Ops Agent can be one **vertical module** inside the broader multi-agent AI Operations Platform you're building — same Kafka/LangGraph/Postgres backbone as your logistics and insurance/healthcare modules, just a different agent graph and a different set of channel adapters. Reusing the orchestration core across verticals is what makes the 90-day roadmap realistic.