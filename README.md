# fixy

> Autonomous AI assistant for solving simple programming tasks and fixing minor bugs — with full traceability and human control.

**fixy** is a CLI tool based on AI agents with a Reasoning Loop that takes a structured problem report in a Markdown file, autonomously plans and implements the fix, and then presents the tested, formatted code on a dedicated Git branch — for human approval.

---

## Table of Contents

- [Key Features](#key-features)
- [Architecture](#architecture)
- [Reasoning Loop](#reasoning-loop)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Installation](#installation)
- [Configuration](#configuration)
- [Usage](#usage)
- [Task Submission Format](#task-submission-format)
- [Security Model](#security-model)
- [Budget and Fail-Safe](#budget-and-fail-safe)
- [Data Models (Pydantic)](#data-models-pydantic)
- [Planned Platform Support](#planned-platform-support)

---

## Key Features

| Feature | Description |
|---|---|
| **Human-in-the-Loop** | Three-phase verification: clarification → plan approval → commit approval. The system **never** modifies code without user consent. |
| **Hallucination Minimization** | Drastic context reduction through AST analysis. LLM sees only signatures + edit zone, not the whole project. |
| **Environmental Isolation** | Tests and compilation in a hermetic sandbox (`env = {}`). API keys never reach the generated code. |
| **Strict Schema** | All LLM responses enforced by Pydantic (strict mode) — elimination of format hallucinations. |
| **Auto Formatting** | Code passes through Black (Python) / Prettier (TS/JS) before each validation. |
| **Git Isolation** | Changes on a dedicated `fixy/task-XXX` branch. Automatic merge/push is forbidden. |
| **Fail-Safe Budget** | Hard iteration limit preventing infinite loops and protecting the API budget. |
| **Execution Trace Log** | Full audit trail of every decision — from submission to commit. |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                          CLI (fixy)                              │
│  fixy run ./issue.md -targets src/main.py                       │
└──────────────────────────┬──────────────────────────────────────┘
                           │
               ┌────────────▼────────────┐
               │   Markdown Parser       │  → TaskRequest
               │   AST Context Minimizer │  → MinimizedContext[]
               └────────────┬────────────┘
                           │
               ┌────────────▼────────────────────────────┐
               │         ORCHESTRATOR                     │
               │  (Central Decision Node)               │
               │                                         │
               │  • Planning (LLM → OrchestratorEval)    │
               │  • Clarification Mode (HITL)            │
               │  • Plan Approval (HITL: Y/N)            │
               │  • Delegation to sub-agents             │
               │  • Budget Management                    │
               └────────┬───────────────────────┬────────┘
                        │                       │
           ┌────────────▼───────┐    ┌──────────▼──────────┐
           │    Coder Agent     │    │   Git Manager        │
           │  (generates code)  │    │  (branch, diff,      │
           └────────┬───────────┘    │   commit)            │
                    │                └─────────────────────┘
           ┌────────▼───────────┐
           │  OEM (Offline      │
           │  Execution Manager)│
           │  • Disk saving     │
           │  • Black/Prettier  │
           │  • Tests (sandbox) │
           └────────┬───────────┘
                    │
           ┌────────▼───────────┐
           │  Gatekeeper Agent  │
           │  (code validation) │
           │  • Phase 1: tests  │
           │  • Phase 2: LLM    │
           └────────────────────┘
```

---

## Reasoning Loop

The system operates in a hierarchical `Orchestrator → Coder → OEM → Gatekeeper` loop:

```
1. INPUT          User creates a Markdown file with a problem description
                  └─▶ Parser → TaskRequest + MinimizedContext[]
                   
2. PLANNING       Orchestrator analyzes the report (LLM)
                  └─▶ OrchestratorEvaluation (is_actionable? execution_plan?)
                   
3. CLARIFICATION  If precision is missing → question to the user
   (optional)     └─▶ max 3 rounds, then Fail-Safe

4. PLAN           Plan presented in CLI → user: Y/N
   APPROVAL (HITL)└─▶ N = abort, Y = continue

5. EXECUTION      Per FileAction (sequentially):
                  ┌─▶ Coder Agent generates code (CodingAgentResult)
                  │   OEM saves + formats (Black/Prettier)
                  │   OEM runs tests (sandbox, env={})
                  │   Gatekeeper validates (deterministically + LLM)
                  │   
                  │   is_approved=True  → next file
                  └── is_approved=False → retry with feedback
                      (max task_budget_retries iterations)

6. FINALIZATION   Git: commit on fixy/task-XXX branch
                  CLI: diff presented to the user → Y/N
                  ExecutionTraceLog saved to disk
```

---

## Tech Stack

| Component | Technology |
|---|---|
| Language | Python 3.14+ (strict typing) |
| Agent Framework | Pydantic AI |
| LLM Models | Gemini (via OpenRouter as API proxy) |
| Data Validation | Pydantic v2 (BaseModel, strict schemas) |
| Code Formatting | Black (Python), Prettier (TS/JS/others) |
| Dependency Management | `uv` |
| Environment | python-dotenv (`.env.agent`) |

---

## Project Structure

```
fixy/
├── .ai/
│   ├── agent/
│   │   └── rules.md                    # Architectural and code rules
│   └── planning/
│       ├── prd.md                       # Product Requirements Document
│       ├── parser-plan.md               # Plan: Markdown Parser + AST Minimizer
│       ├── git-offline-manager-plan.md  # Plan: Git Manager + OEM
│       ├── coder-agent-plan.md          # Plan: Coding Sub-agent
│       ├── gatekeeper-agent-plan.md     # Plan: Gatekeeper Sub-agent
│       └── orchestrator-agent-plan.md   # Plan: Orchestrator (main agent)
├── src/
│   ├── models.py                        # Pydantic models (DTOs, schemas)
│   ├── exceptions.py                    # Business exceptions
│   ├── agents/
│   │   ├── orchestrator.py              # OrchestratorService
│   │   ├── coder.py                     # CodingAgentService
│   │   ├── gatekeeper.py                # GatekeeperService
│   │   ├── cli_protocol.py              # CLICallbackProtocol
│   │   └── prompts/
│   │       ├── orchestrator_prompts.py  # Orchestrator system prompt
│   │       ├── coder_prompts.py         # Coder system prompt
│   │       └── gatekeeper_prompts.py    # Gatekeeper system prompt
│   ├── services/
│   │   ├── openrouter_service.py        # OpenRouterLLMService
│   │   ├── execution.py                 # OfflineExecutionManager
│   │   └── git_ops.py                   # GitManager
│   └── utils/
│       ├── path_validator.py            # Path validation (path traversal guard)
│       └── plan_validator.py            # Plan security validation
├── tests/
│   ├── test_coder_agent.py
│   ├── test_gatekeeper_agent.py
│   └── test_orchestrator.py
├── main.py                              # Entry point
├── task-template.md                     # Task submission template
├── .env.agent                           # Env config (not in repo)
└── pyproject.toml
```

---

## Installation

### Requirements

- Python ≥ 3.14
- `uv` (package manager)
- Git
- OpenRouter API key (with access to Gemini models)

### Steps

```bash
# Clone the repository
git clone <repo-url>
cd fixy

# Sync dependencies
uv sync

# Configure API key
cp .env.agent.example .env.agent
# Edit .env.agent and add OPENROUTER_API_KEY=...
```

---

## Configuration

All environmental configuration is loaded from the **`.env.agent`** file (never from global system variables):

```env
OPENROUTER_API_KEY=sk-or-...
```

LLM and execution parameters are configured via Pydantic models:

| Model | Parameter | Default | Description |
|---|---|---|---|
| `LLMConfig` | `default_model` | `google/gemini-2.5-pro` | Base LLM model |
| `LLMConfig` | `temperature` | `0.2` | Low temperature = less hallucination |
| `LLMConfig` | `max_tokens` | `4096` | Response token limit |
| `LLMConfig` | `task_budget_retries` | `3` | Max Coder→Gatekeeper retries per file |
| `ExecutionConfig` | `subprocess_timeout_seconds` | `20.0` | Kill-switch for subprocess |
| `ExecutionConfig` | `http_max_retries` | `3` | Network retries (independent of budget) |
| `OrchestratorConfig` | `planning_model` | `google/gemini-2.5-pro` | Model for planning |
| `OrchestratorConfig` | `gatekeeper_model` | `google/gemini-2.0-flash` | Cheaper model for review |
| `OrchestratorConfig` | `max_clarification_rounds` | `3` | Clarification round limit |

---

## Usage

```bash
# Basic call with a task file
fixy run ./issue.md

# With explicit target files
fixy run ./issue.md -targets src/services/api.py src/models.py
```

### Interaction Flow

```
$ fixy run ./issue.md -targets src/utils/math.py

📋 Parsing submission... OK
🔍 Minimizing AST context... 1 file (320 → 45 lines)

🤖 Orchestrator analyzing problem...
✅ Plan ready:
  1. [MODIFY] src/utils/math.py
     └── Add VAT handling in calculate_total() function

Accept plan? (Y/N): Y

⚙️  Coder Agent: generating code (attempt 1/3)...
🎨 Formatting: black src/utils/math.py... OK
🧪 Tests: pytest tests/test_math.py... OK (exit_code=0)
🔒 Gatekeeper: Phase 1 (deterministic)... PASS
🔒 Gatekeeper: Phase 2 (LLM review)... APPROVED ✅

📝 Git: commit on fixy/task-001 branch
── diff ──────────────────────────────
  def calculate_total(items):
-     return sum(item.price for item in items)
+     subtotal = sum(item.price for item in items)
+     return subtotal * 1.23  # VAT 23%
──────────────────────────────────────

Approve commit? (Y/N): Y

✅ Task completed! Branch: fixy/task-001
📊 Execution Trace Log saved: execution-trace-20260331-221500.json
```

---

## Task Submission Format

Submissions must be Markdown files compliant with the [`task-template.md`](task-template.md) template:

```markdown
# Task submission — fixy

## Problem definition (*)

<!-- REQUIRED: Describe the observed defect precisely. -->
<!-- Include: what happens, where (file paths), when (repro conditions). -->

The `calculate_total()` function in `src/utils/math.py` does not include VAT.
It returns the net total instead of the gross total.

## Proposed solution

<!-- OPTIONAL: Your suggestion for the repair direction. -->

Add a multiplier `* 1.23` (23% VAT) to the function result.

## Expected result (*)

<!-- REQUIRED: Expected state after repair. -->

- `calculate_total()` function returns the amount with VAT
- `test_calculate_total` test in `tests/test_math.py` passes
```

| Section | Required | Mapping |
|---|---|---|
| `## Problem definition (*)` | ✅ Yes | → `TaskRequest.problem_definition` |
| `## Proposed solution` | ❌ No | → `TaskRequest.proposed_solution` |
| `## Expected result (*)` | ✅ Yes | → `TaskRequest.expected_results` |

---

## Security Model

### API Key Isolation

```
┌──────────────────────────────────────────────────┐
│ Orchestrator (Python runtime)                    │
│  ├── OpenRouterLLMService                        │
│  │    └── OPENROUTER_API_KEY (from .env.agent)   │ ← Key ONLY here
│  ├── CodingAgentService (no access)              │
│  ├── GatekeeperService  (no access)              │
│  └── OEM                                         │
│       └── env = {} (clean sandbox)               │ ← No keys
└──────────────────────────────────────────────────┘
```

### Safeguards

| Safeguard | Description |
|---|---|
| **Offline sandbox** | Tests run with `env = {}` — no access to system variables |
| **Path traversal guard** | File path validation (`Path.resolve()`) — defense against `../../etc/passwd` |
| **Path blacklist** | Forbids modification of `.env`, `.env.agent`, `.git/`, `node_modules/` |
| **Shell injection guard** | All subprocesses with `shell=False` — no command injection |
| **Prompt injection defense** | Strict schema (Pydantic AI) limits LLM output to defined fields |
| **Anti-env-leak prompt** | Coder prompt forbids generating code that reads `os.environ` |
| **Dirty Working Tree Guard** | Git Manager refuses to start with uncommitted changes |
| **No autonomous merge/push** | Agent cannot merge to `main` or push to remote automatically |

---

## Budget and Fail-Safe

The system implements **strict budget separation**, protecting against infinite loops and excessive API token consumption:

```
┌───────────────────────────────────────────────────────┐
│ task_budget_retries = 3  (per FileAction)              │
│ Coder→Gatekeeper business loop.                        │
│                                                       │
│ Consumed EXCLUSIVELY by:                              │
│ • GatekeeperReview.is_approved == False                │
│ • pydantic.ValidationError (format hallucination)     │
│ • ValueError (file path mismatch)                     │
│                                                       │
│ NOT consumed by:                                      │
│ • HTTP timeouts / 429 (→ http_max_retries)            │
│ • OEM subprocess timeouts (→ kill-switch 20s)         │
├───────────────────────────────────────────────────────┤
│ max_clarification_rounds = 3  (Orchestrator)          │
│ Clarification rounds limit with the user.              │
├───────────────────────────────────────────────────────┤
│ http_max_retries = 3  (OpenRouterLLMService)          │
│ Network retries — independent of business budget.     │
├───────────────────────────────────────────────────────┤
│ subprocess_timeout = 20s  (OEM)                       │
│ Kill-switch per subprocess — independent.              │
└───────────────────────────────────────────────────────┘
```

**Retry strategy on `ValidationError`**: Each `ValidationError` (both from Coder and Gatekeeper) consumes one iteration of `task_budget_retries` and restarts the **full** Coder→OEM→Gatekeeper cycle.

After budget exhaustion:
- Status: `FAIL_SAFE_TRIGGERED`
- Branch is **preserved** (not deleted) for manual review
- `ExecutionTraceLog` saved to disk with full history

---

## Data Models (Pydantic)

All models defined in [`src/models.py`](src/models.py):

### Configuration

| Model | Description |
|---|---|
| `LLMConfig` | LLM model parameters: model, temperature, tokens, retry budget |
| `ExecutionConfig` | OEM parameters: subprocess timeout, `.env.agent` path, formatters |

### Input / Output

| Model | Producer | Consumer |
|---|---|---|
| `TaskRequest` | Markdown Parser | Orchestrator, Coder, Gatekeeper |
| `MinimizedContext` | AST Context Minimizer | Orchestrator → Coder |
| `OrchestratorEvaluation` | Orchestrator (LLM) | CLI (plan presentation) |
| `FileAction` / `ActionType` | Orchestrator | Coder, Gatekeeper |
| `CodingAgentResult` | Coder Agent (LLM) | OEM, Gatekeeper |
| `GatekeeperReview` | Gatekeeper Agent | Orchestrator (retry/approve decision) |
| `CommandExecutionResult` | OEM (subprocess) | Gatekeeper (deterministic validation) |
| `WriteAndFormatResult` | OEM (write_and_format) | Orchestrator → Gatekeeper |

### Audit

| Model | Description |
|---|---|
| `ExecutionTraceLog` | Full task execution trace (retry, status, events) |
| `ExecutionTraceLogStatus` | Enum: PENDING → EXECUTING → SUCCESS / FAIL_SAFE_TRIGGERED |

---

## Planned Platform Support

MVP supports repositories based on:

| Language | Formatter | Status |
|---|---|---|
| Python | Black | ✅ MVP |
| TypeScript / JavaScript | Prettier | ✅ MVP |
| Go | (planned) | ✅ MVP |

---

## License

*TBD*

---

## Project Status

🚧 **In planning phase** — architecture and data models defined, implementation in progress.
