# Weekly Meal Planner & Mexico Shopping List Agent (`AIin5Days`)

A multi-agent **Concierge AI** built with **Google ADK (Python)** and **`agents-cli`** for the *AI in 5 Days (GEAP AI Coding)* final assessment.

The agent plans **Monday–Thursday** balanced, lower-carb meals (**Breakfast, Lunch, Dinner** = 12 structured meals) plus **between-meal snacks** for a 3-person household (2 adults + 1 youth aged 12) living in **Mexico**, enforces strict weekday prep-time caps and fresh structured dinners (zero leftover repeats), pauses for **Human-in-the-Loop confirmation**, and generates a consolidated **metric shopping list** (`g`, `kg`, `ml`, `L`, `pza`) grouped by Mexican shopping channels (**Mercado / Verdulería**, **Supermercado**, **Club de Precios**) with an **estimated total in MXN**.

> **Privacy & Public-Repo Notice:** This repository is strictly synthetic/educational. No real family names, personal addresses, Google-internal code/URLs, or hardcoded API keys exist anywhere in the codebase.

---

## Architecture

```mermaid
flowchart TD
    User["User (English or Spanish)"] --> Guard["Runner-Wide Plugins<br/>1. SafetyAndGuardrailPlugin (anti-session-poisoning, youth safety, Model Armor)<br/>2. StructuredObservabilityPlugin (JSON Intent/Outcome + OpenTelemetry + PII redaction)"]
    Guard --> Coord["meal_planner_coordinator (Flash Tier)<br/>PreloadMemoryTool + Household Profile + Preferences"]
    Coord --> Menu["weekly_menu_architect (Pro Tier)<br/>Mon-Thu 12 Meals + Snacks, Prep Caps (30/60/30m), Mexico Catalog, Self-Eval Validator"]
    Menu --> HITL{"Human-in-the-Loop Gate<br/>submit_meal_plan_for_human_approval<br/>(ResumabilityConfig + require_confirmation=True)"}
    HITL -- "Swap / Revise" --> Menu
    HITL -- "Approved" --> Shop["shopping_list_specialist (Flash Tier)<br/>Empty-Fridge Metric Consolidation + MXN Estimates<br/>Mercado/Verduleria · Supermercado · Club de Precios"]
    Shop --> Mem["Async Background Callback<br/>PII-scrubbed Memory Consolidation (SQLite FTS / Memory Bank)"]
```

---

## 95-Point AgentOps Rubric Evidence Map

| Category | Criterion (5 pts each) | Implementation & Code Evidence |
|---|---|---|
| **1. Tool & Interface Design** | Comprehensive Tool Docstrings | [`app/tools.py`](app/tools.py) — full purpose, parameter, and return docs on all 6 tools |
| | Descriptive Naming | `lookup_household_dietary_profile`, `search_mexico_meal_catalog`, `validate_weekly_meal_plan`, `submit_meal_plan_for_human_approval`, `build_mexico_consolidated_shopping_list`, `save_household_meal_preferences` |
| | Explicit JSON Schemas | [`app/schemas.py`](app/schemas.py) — strict Pydantic v2 models (`ConfigDict(extra="forbid")`) for every tool input, output, validation report, and shopping list |
| | Guided Error Handling | `GuidedToolError` (`error_code`, `message`, `recovery_action`, `valid_options`) returned across every tool + `on_tool_error_callback` safety net in [`app/guardrails.py`](app/guardrails.py) |
| **2. Context & Memory** | Robust System Instructions | 3-tier system constitutions in `static_instruction` (`COORDINATOR_CONSTITUTION`, `MENU_ARCHITECT_CONSTITUTION`, `SHOPPING_SPECIALIST_CONSTITUTION`) in [`app/agent.py`](app/agent.py) |
| | History Compaction | `EventsCompactionConfig(token_threshold=16_000, event_retention_size=6, summarizer=LlmEventSummarizer(...))` configured on `App` in [`app/agent.py`](app/agent.py) |
| | Persistent Session State | ADK `SqliteSessionService` & `SqliteMemoryService` (with SQLite FTS) locally + `VertexAiSessionService` & `VertexAiMemoryBankService` on GCP in [`app/app_utils/services.py`](app/app_utils/services.py), plus SQLite household store in [`app/persistence.py`](app/persistence.py) |
| | Async Memory Operations | Non-blocking `asyncio.create_task` background consolidation in `schedule_async_memory_consolidation` ([`app/memory_config.py`](app/memory_config.py)) + `PreloadMemoryTool()` on `root_agent` |
| **3. Orchestration & Logic** | Multi-Agent Patterns | Coordinator (`meal_planner_coordinator`) + 2 specialist ADK sub-agents (`weekly_menu_architect`, `shopping_list_specialist`) in [`app/agent.py`](app/agent.py) |
| | Strategic Model Routing | [`app/model_router.py`](app/model_router.py) routes complex planning to **Pro** (`ModelTier.DEEP_PLANNING`), chat/shopping to **Flash** (`ModelTier.FAST_ROUTING`), and compaction to **Flash Lite** (`ModelTier.COMPACTION_SUMMARY`) |
| | Guardrails & Policy Plugins | Runner-wide `SafetyAndGuardrailPlugin(BasePlugin)` in [`app/guardrails.py`](app/guardrails.py) (anti-session-poisoning, prompt-injection defense, youth nutrition safety, optional Google Cloud Model Armor) + deterministic self-eval in [`app/validators.py`](app/validators.py) |
| | Human-in-the-Loop Hooks | `ResumabilityConfig(is_resumable=True)` on `App` + `FunctionTool(submit_meal_plan_for_human_approval, require_confirmation=True)` + code-enforced `APPROVAL_REQUIRED` guard in `build_mexico_consolidated_shopping_list` |
| **4. Observability & Tracing** | Structured JSON Logging | `JsonLogFormatter` (zero `print()`, Cloud Logging-compatible JSON with trace correlation) in [`app/observability.py`](app/observability.py) |
| | Intent vs. Outcome Capture | `StructuredObservabilityPlugin` logs explicit `event="tool_intent"` / `"model_intent"` before execution and `event="tool_outcome"` / `"model_outcome"` with latency & status after execution |
| | Distributed Tracing | OpenTelemetry spans (`opentelemetry.trace`) in [`app/observability.py`](app/observability.py) + ADK `otel_to_cloud` OTLP exporter wiring in [`app/fast_api_app.py`](app/fast_api_app.py) and [`deployment/terraform/single-project/telemetry.tf`](deployment/terraform/single-project/telemetry.tf) |
| | PII Redaction | [`app/pii.py`](app/pii.py) (`PiiScrubber` regex + optional Google Cloud DLP) actively scrubs emails, MX phones, CURP, addresses, secrets, and names before JSON logs, SQLite writes, and memory consolidation |
| **5. Infrastructure & CI/CD** | Automated Evaluation Suites | Golden ADK eval dataset & thresholds in [`tests/eval/`](tests/eval/) (`agents-cli eval run`) + comprehensive deterministic `pytest` unit & integration suite in [`tests/unit/`](tests/unit/) and [`tests/integration/`](tests/integration/) |
| | Infrastructure as Code | Scaffolded with `agents-cli` (`agents-cli-manifest.yaml`): full Terraform IaC under [`deployment/terraform/`](deployment/terraform/) (Agent Runtime, telemetry BigQuery/GCS sinks, IAM, Secret Manager) + GitHub Actions CI/CD in [`.github/workflows/`](.github/workflows/) |
| | Secure Secret Management | Zero hardcoded API keys: `SecretStore` protocol + `SecretManagerStore` (`google-cloud-secret-manager`) in [`app/secrets.py`](app/secrets.py), least-privilege Terraform secret IAM in [`deployment/terraform/single-project/secrets.tf`](deployment/terraform/single-project/secrets.tf), and gitignored `.env` |

---

## Quickstart (Local Development)

### 1. Prerequisites
- Python `>=3.11,<3.14` and [`uv`](https://docs.astral.sh/uv/)
- [`google-agents-cli`](https://pypi.org/project/google-agents-cli/) (`uv tool install google-agents-cli`)
- A personal Google AI Studio `GEMINI_API_KEY` (or a personal GCP project with ADC)

### 2. Install & Configure
```bash
git clone https://github.com/LanderBV8309/AIin5Days.git
cd AIin5Days
uv sync --locked --dev --extra lint
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=<your-personal-key> (comment out GOOGLE_* lines for AI Studio)
```

### 3. Run Tests & Linting (No API Key Required)
```bash
uv run ruff check app tests
uv run pytest tests/unit tests/integration/test_agent.py
```

### 4. Chat with the Meal Planner Locally
```bash
# Interactive web chat UI (ADK Playground)
agents-cli playground

# Or single CLI turn
agents-cli run "Plan our Monday to Thursday lower-carb meals and snacks for 3 people in Mexico."
```

### 5. Run the Golden Evaluation Suite
```bash
agents-cli eval run --dataset tests/eval/datasets/meal_planner_eval.json --config tests/eval/eval_config.yaml
```

---

## Repository Layout

```text
.
├── .agents-cli-spec.md          # Approved ADK design specification
├── agents-cli-manifest.yaml     # agents-cli project metadata (adk_python / agent_runtime)
├── app/
│   ├── agent.py                 # Multi-agent ADK App (Coordinator + 2 Specialists + Compaction + HITL)
│   ├── catalog_mexico.py        # Synthetic Mexico-available meal catalog & 2026 MXN reference prices
│   ├── fast_api_app.py          # FastAPI serving surface (ADK Web, A2A, Agent Runtime, OTel)
│   ├── guardrails.py            # Runner-wide SafetyAndGuardrailPlugin (+ optional Model Armor)
│   ├── memory_config.py         # Vertex Memory Bank topics + async non-blocking memory consolidation
│   ├── model_router.py          # Strategic Pro / Flash / Flash-Lite model routing
│   ├── observability.py         # Structured JSON logging, Intent vs. Outcome hooks, OpenTelemetry spans
│   ├── persistence.py           # Persistent SQLite household profile & approved plan store
│   ├── pii.py                   # Active PII redaction pipeline (regex + optional Cloud DLP)
│   ├── schemas.py               # Strict Pydantic v2 JSON schemas & GuidedToolError
│   ├── secrets.py               # SecretStore protocol (Cloud Secret Manager + local env fallback)
│   ├── tools.py                 # 6 domain tools + Human-in-the-Loop confirmation wrapper
│   ├── validators.py            # Deterministic Mon-Thu meal plan self-evaluation validator
│   └── app_utils/               # Shared persistent SQLite/Vertex services, A2A, and adapter wiring
├── deployment/terraform/        # Single-project & CI/CD Terraform IaC (Agent Runtime, Telemetry, Secrets)
├── .github/workflows/           # GitHub Actions PR/Push unit tests, linting, and staging/prod pipelines
└── tests/
    ├── unit/                    # Deterministic pytest suite (tools, schemas, guardrails, PII, OTel, memory)
    ├── integration/             # Persistent SQLite session/memory & end-to-end guardrail tests
    └── eval/                    # Golden agents-cli evaluation dataset, config, and LLM/code judges
```
