# AI Agent Rules and Guidelines for "fixy"

This document outlines the core development rules, behavioral guidelines, and architectural constraints for developing the "fixy" AI agent framework. All tools, agents, and LLM prompts within this project MUST adhere to these rules.

## 1. Tech Stack
- **Language**: Python (strictly typed, use type hints everywhere).
- **Agent Framework**: Pydantic AI.
- **LLM Provider**: Gemini (via OpenRouter jako API proxy). `LLMConfig.default_model` definiuje model bazowy; `OrchestratorConfig` nadpisuje go per etap (`planning_model`, `gatekeeper_model`).
- **Code Formatters**: Black (for Python), Prettier (for frontend/other code).

## 2. Python & Pydantic AI Guidelines
1. **Strict Typing & Validation**: Use Pydantic `BaseModel` for all data structures, configuration parsing, API schemas, and Execution Plans. Pydantic AI relies on robust schemas to enforce structured outputs and minimize hallucinations.
2. **Context Minimization**: Limit the context provided to Gemini. Use AST parsing, targeted file extraction, and grep searches rather than feeding entire project directories into the prompt window.
3. **Structured Orchestration**: Use an Orchestrator -> Sub-agent hierarchical model. The Orchestrator creates the plan, while specialized agents (Coder, Gatekeeper) resolve distinct sub-tasks.
4. **Clarification Mode**: If the parsed Markdown input lacks critical domain clarity, the agent must PAUSE and request clarification from the user via the CLI prompt. Do not hallucinate file paths or assumptions.

## 3. Workflow & Architectural Rules
1. **Human-in-the-Loop (HITL)**: The system must NEVER begin modifying project files without first presenting an Execution Plan and receiving an explicit validation (`Y/N`) from the human operator.
2. **Offline Sandboxing**: All user code tests, builds, and compilation checks must run in an isolated, offline environment. Do not allow network requests from the compiled user code during testing.
3. **Strict Gatekeeping**: Any modified code must be audited by a secondary "Gatekeeper" sub-agent. The code must be perfectly formatted (Black/Prettier) and pass automated test loops before the task is marked as resolved.
4. **Execution Budgets (Fail-Safe)**: Implement hard limits on retry loops (e.g., max 3 global retries) to prevent infinite loops and save Gemini API tokens. If a task isn't fixed within the budget, terminate the loop gracefully and generate a failure log. The `task_budget_retries` counter tracks **only** the Coder→Gatekeeper business loop iterations (when `GatekeeperReview.is_approved=False`). OEM subprocess timeouts and HTTP/network retries to the LLM provider are handled by their own independent limits and do NOT consume the task budget.
5. **Execution Trace Logging**: Every agent step, validation, and tool output must be chronologically tracked in an Execution Trace Log for transparency.
6. Create only doc-string documentation. Avoid inline comments.

## 4. Security & Environment Rules
1. **Secure Configuration**: Load environment variables exclusively from the local `.env.agent` file.
2. **Key Isolation**: The sandbox environment where code is tested must be fully isolated from global keys. API keys (like the Gemini API key) must be held securely by the Orcherstrator and never injected into or leaked by the testing sub-environments.

## 5. Git & State Management
1. **Branch Isolation**: All agent-authored changes MUST be committed to a distinct, newly created Git branch specific to the Markdown task. Branch naming convention: `fixy/task-<id>` (e.g. `fixy/task-001`). The slash acts as a Git namespace separator.
2. **No Autonomous Merging**: The agent is strictly forbidden from merging to `main` locally or pushing to remote repositories automatically. Final commits are staged for human review only.
3. **Dirty Working Tree Guard**: The Git Manager MUST refuse to start if the current working tree has uncommitted changes. The CLI must display a clear, actionable error message explaining why and how to resolve it (e.g., `git stash` or `git commit`).

## 6. Input & Conventions
1. **Task Input Format**: All task submissions must follow the structure defined in `task-template.md` (project root). Required sections: `## Definicja problemu (*)`, `## Oczekiwany rezultat (*)`. Optional section: `## Proponowane rozwiązanie`.
2. **Configuration Model**: Execution-level settings (subprocess timeouts, `.env.agent` path, allowed formatters) are managed via the `ExecutionConfig` Pydantic model, separate from LLM-level settings in `LLMConfig`.
