# Implementation Plan: CLI Layer and CLICallbackProtocol

<analysis>

## Preliminary Analysis

### 1. Role in the Reasoning Loop
The CLI layer is the **sole point of user contact with the "fixy" system**. It is not an AI agent — it's a deterministic I/O layer that:
- Parses command line arguments (`fixy run <path-to-md> [-targets <file>...]`).
- Initiates the asynchronous pipeline: Parser → AST Minimizer → Orchestrator.
- Implements `CLICallbackProtocol` — an interface of 6 callback methods defined in the Orchestrator plan (§3.1, line 212; §Step 3, lines 624-646). This allows the Orchestrator to communicate with the user without knowing terminal rendering details.
- Presents data using Rich: tables (plan), syntax-highlighted diffs, colorful trace logs, spinners (waiting for LLM).
- Realizes Human-in-the-Loop (HITL): Y/N approval, clarification input, commit approval.

The CLI **does not** execute any LLM, Git, or OEM operations directly — it delegates them to the Orchestrator. The relationship is unidirectional:
```
CLI (creates OrchestratorInput) → OrchestratorService.run(input, cli_callback)
                                         ↓
                          Orchestrator invokes cli_callback.*() backwards
```

### 2. Pydantic Schemas — existing, no new models
The CLI does not define new Pydantic models. It purely consumes existing ones:
- `TaskRequest` — parser result, goes into `OrchestratorInput`.
- `OrchestratorInput` — payload assembled by the CLI and passed to the Orchestrator.
- `MinimizedContext` — AST Minimizer result, goes into `OrchestratorInput.minimized_contexts`.
- `FileAction` / `ActionType` — displayed as a plan to be approved.
- `ExecutionTraceLog` / `ExecutionTraceLogStatus` — rendered as a final summary.
- `LLMConfig` / `ExecutionConfig` / `OrchestratorConfig` — created with default values (or overwritten from `.env.agent`).

### 3. LLM Interaction — NONE
The CLI does not invoke `OpenRouterLLMService`. All LLM logic is encapsulated in the Orchestrator and sub-agents. The CLI only:
- Initializes `OpenRouterLLMService` instances with a key from `.env.agent`.
- Injects it into `OrchestratorService` via Dependency Injection.

### 4. Security and Isolation
- The CLI loads `.env.agent` via `python-dotenv` once at startup.
- The API key (`OPENROUTER_API_KEY`) is passed to `OpenRouterLLMService` — it never reaches stdout, logs, or prompts.
- The `--yes` mode (auto-approve) displays a risk warning and bypasses interactive HITL, but **does not** bypass security validation (path validation, dirty tree check).

### 5. Error Handling
The CLI is the final barrier — it catches exceptions from the Orchestrator and translates them into readable terminal messages:
- `GitDirtyWorkingTreeError` → `git stash` / `git commit` instruction.
- `BudgetExhaustedError` → budget exhaustion information + branch indication for manual review.
- `SecurityError` → warning about a path traversal attempt.
- `ValueError` (parser) → information about missing Markdown sections.
- `KeyboardInterrupt` → graceful shutdown with trace log.

### 6. Human-in-the-loop
The six `CLICallbackProtocol` methods map to three HITL points from the Orchestrator plan:
1. **Clarification** → `ask_clarification(question)` → Rich Panel with a question + `prompt_toolkit` input.
2. **Plan Approval** → `display_plan(plan)` → Rich Table + `ask_approval("Approve plan?")`.
3. **Commit Approval** → `display_diff(diff)` → Rich Syntax (syntax highlighting diff) + `ask_approval("Commit?")`.
Plus: `display_trace(trace)` and `display_error(message)` for reporting.

The `--yes` mode swaps `ask_approval` and `ask_clarification` with auto-responses along with a log warning.

</analysis>

---

## 1. Feature Overview

The **CLI layer** is a deterministic terminal interface for the "fixy" system, acting as the sole point of user contact with the AI reasoning loop. It consists of two files:

| File | Responsibility |
|---|---|
| `src/cli.py` | Entry point (`fixy run`), parsing arguments, dependency injection (DI), running async pipeline, top-level exception handling. |
| `src/cli_callback.py` | `CLICallbackProtocol` implementation (6 Rich UI methods): plan rendering, diff, trace, clarification, approval. |

### Position in the Reasoning Loop:
```
User
    │
    │  fixy run ./issue.md -targets src/main.py
    ▼
┌──────────────────────────────────────────────────────┐
│                    src/cli.py                         │  ← THIS COMPONENT
│                                                      │
│  1. Parsing arguments (argparse)                     │
│  2. Input validation (.md path exists?)              │
│  3. Loading .env.agent (python-dotenv)               │
│  4. Dependency Injection (DI):                       │
│     LLMConfig, ExecutionConfig, OrchestratorConfig   │
│     OpenRouterLLMService, CodingAgentService,        │
│     GatekeeperService, OEM, GitManager               │
│     OrchestratorService                              │
│  5. Markdown Parser → TaskRequest                    │
│  6. AST Minimizer → MinimizedContext[]               │
│  7. OrchestratorInput assembly                       │
│  8. OrchestratorService.run(input, cli_callback)     │
│  9. Top-level exception handling                     │
└──────────────────────────────────────────────────────┘
                        ↑↓
              (CLICallbackProtocol)
                        ↑↓
┌──────────────────────────────────────────────────────┐
│              src/cli_callback.py                      │
│                                                      │
│  RichCLICallback (Protocol Implementation):           │
│  • display_plan()     → Rich Table with FileActions  │
│  • ask_approval()     → Y/N prompt with warning      │
│  • ask_clarification()→ Rich Panel + input           │
│  • display_diff()     → Rich Syntax (git diff)       │
│  • display_trace()    → Rich Table + Panel           │
│  • display_error()    → Rich Panel (red)             │
└──────────────────────────────────────────────────────┘
```

### Key Design Features:
- **No LLM logic** — The CLI is a pure I/O layer; it doesn't invoke APIs, nor interpret model responses.
- **Protocol Separation** — `CLICallbackProtocol` acts as a wedge between the Orchestrator and the terminal; Orchestrator tests use a mocked callback.
- **Async-first** — The pipeline is fully asynchronous (`asyncio.run`); blocking input (`input()`) is wrapped by `asyncio.to_thread`.
- **`--yes` Mode** — HITL auto-approve with a warning, without bypassing security validation.
- **Rich UI** — tables, syntax highlighting, panels, spinners, color-coded statuses.

---

## 2. Schema Definitions (Pydantic Models)

The CLI **does not define new Pydantic models**. It exclusively consumes existing structures:

### 2.1 Models Used Directly by the CLI

| Model | Usage context in CLI |
|---|---|
| `TaskRequest` | Markdown parser result — enters into `OrchestratorInput.task`. |
| `OrchestratorInput` | Assembled by `cli.py`: `task` + `minimized_contexts` + `target_files` + `project_root`. |
| `MinimizedContext` | AST Minimizer result — lands in `OrchestratorInput.minimized_contexts`. |
| `FileAction` / `ActionType` | Rendered in `display_plan()` as a Rich Table (columns: Type, File Path, Description). |
| `ExecutionTraceLog` | Rendered in `display_trace()` — status, retries, events. |
| `ExecutionTraceLogStatus` | Trace status coloring (SUCCESS=green, FAIL_SAFE=red, etc.). |
| `LLMConfig` | Instantiated via DI defaults; `task_budget_retries` displayed during confirmation. |
| `ExecutionConfig` | Instantiated via DI defaults; `env_file_path` used to load `.env.agent`. |
| `OrchestratorConfig` | Instantiated via DI with default values. |

### 2.2 `CLICallbackProtocol` Interface (defined in the orchestrator plan)

File: `src/agents/cli_protocol.py` (defined in the Orchestrator plan, Step 3)

```python
from typing import Protocol, List

class CLICallbackProtocol(Protocol):
    async def display_plan(self, plan: List[FileAction]) -> None: ...
    async def ask_approval(self, prompt: str) -> bool: ...
    async def ask_clarification(self, question: str) -> str: ...
    async def display_diff(self, diff: str) -> None: ...
    async def display_trace(self, trace: ExecutionTraceLog) -> None: ...
    async def display_error(self, message: str) -> None: ...
```

The CLI implements this interface in `src/cli_callback.py` as the `RichCLICallback` class.

---

## 3. Agent Logic and Data Flow

### 3.1 Entry Point: `src/cli.py`

```python
import argparse
import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.models import (
    LLMConfig, ExecutionConfig, OrchestratorConfig, OrchestratorInput,
)
from src.services.openrouter_service import OpenRouterLLMService
from src.services.parser import parse_task_markdown
from src.services.ast_minimizer import minimize_context
from src.services.execution import OfflineExecutionManager
from src.services.git_ops import GitManager
from src.agents.coder import CodingAgentService
from src.agents.gatekeeper import GatekeeperService
from src.agents.orchestrator import OrchestratorService
from src.cli_callback import RichCLICallback
from src.exceptions import (
    FixyError, BudgetExhaustedError, SecurityError, GitDirtyWorkingTreeError,
)


def build_argument_parser() -> argparse.ArgumentParser:
    """Builds the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="fixy",
        description="AI-powered bug fixer with human-in-the-loop.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run",
        help="Run fixy with a Markdown task submission file.",
    )
    run_parser.add_argument(
        "task_file",
        type=str,
        help="Path to the .md task submission file.",
    )
    run_parser.add_argument(
        "-targets",
        nargs="+",
        default=[],
        metavar="FILE",
        help="List of target files for context analysis (optional).",
    )
    run_parser.add_argument(
        "--yes",
        action="store_true",
        default=False,
        help="Auto-approve all HITL operations (with a risk warning).",
    )

    return parser


async def async_main(args: argparse.Namespace) -> int:
    """
    Main asynchronous CLI function.
    Assembles dependencies (DI), parses input, runs the Orchestrator.
    Returns exit code (0 = success, 1 = error).
    """
    console = rich.console.Console(stderr=True)

    # --- 1. Input Validation ---
    task_file = Path(args.task_file)
    if not task_file.exists() or not task_file.is_file():
        console.print(f"[red]Error:[/] File '{args.task_file}' does not exist.")
        return 1

    project_root = str(Path.cwd().resolve())

    # --- 2. Loading .env.agent ---
    env_path = Path(project_root) / ".env.agent"
    if not env_path.exists():
        console.print(
            f"[red]Error:[/] File '{env_path}' does not exist. "
            "Create it with the OPENROUTER_API_KEY key."
        )
        return 1
    load_dotenv(dotenv_path=str(env_path), override=False)

    # --- 3. Markdown Parsing → TaskRequest ---
    try:
        task_request = parse_task_markdown(str(task_file))
    except ValueError as e:
        console.print(f"[red]Markdown parsing error:[/] {e}")
        return 1

    # --- 4. AST Context Minimization ---
    minimized_contexts = []
    for target in args.targets:
        target_path = Path(target)
        if target_path.exists() and target_path.is_file():
            try:
                ctx = minimize_context(str(target_path))
                minimized_contexts.append(ctx)
            except Exception as e:
                console.print(
                    f"[yellow]Warning:[/] Minimization for '{target}' "
                    f"failed: {e}. Skipping."
                )

    # --- 5. Assembly of OrchestratorInput ---
    import uuid
    orchestrator_input = OrchestratorInput(
        task=task_request,
        minimized_contexts=minimized_contexts,
        target_files=args.targets,
        project_root=project_root,
        task_id=uuid.uuid4().hex[:8],
    )

    # --- 6. Dependency Injection ---
    llm_config = LLMConfig()
    exec_config = ExecutionConfig()
    orch_config = OrchestratorConfig()

    llm_service = OpenRouterLLMService(config=llm_config)
    oem = OfflineExecutionManager(config=exec_config, project_root=project_root)
    git_manager = GitManager(project_root=project_root, oem=oem)
    coder_service = CodingAgentService(llm_service=llm_service)
    gatekeeper_service = GatekeeperService(llm_service=llm_service)

    orchestrator = OrchestratorService(
        llm_service=llm_service,
        coder_service=coder_service,
        gatekeeper_service=gatekeeper_service,
        oem=oem,
        git_manager=git_manager,
        llm_config=llm_config,
        exec_config=exec_config,
        orchestrator_config=orch_config,
    )

    # --- 7. CLI Callback ---
    cli_callback = RichCLICallback(
        console=console,
        auto_approve=args.yes,
    )

    # --- 8. Orchestrator Invocation ---
    trace = await orchestrator.run(orchestrator_input, cli_callback)

    # --- 9. Final Summary ---
    await cli_callback.display_trace(trace)

    if trace.final_status.value == "SUCCESS":
        return 0
    return 1


def main() -> None:
    """CLI entry point — synchronous wrapper over async_main."""
    parser = build_argument_parser()
    args = parser.parse_args()

    if args.command == "run":
        try:
            exit_code = asyncio.run(async_main(args))
        except KeyboardInterrupt:
            rich.console.Console(stderr=True).print(
                "\n[yellow]Interrupted by user (Ctrl+C).[/]"
            )
            exit_code = 130
        except FixyError as e:
            rich.console.Console(stderr=True).print(
                f"[red]Fixy error:[/] {e}"
            )
            exit_code = 1
        except Exception as e:
            rich.console.Console(stderr=True).print(
                f"[red]Unexpected error:[/] {type(e).__name__}: {e}"
            )
            exit_code = 1

        sys.exit(exit_code)


if __name__ == "__main__":
    main()
```

### 3.2 Launch Sequence (Timeline)

```
fixy run ./issue.md -targets src/api.py
│
├── [1] argparse: arguments validation
│
├── [2] .md file existence check
│
├── [3] load_dotenv(".env.agent")
│       └── os.environ["OPENROUTER_API_KEY"] available
│
├── [4] parse_task_markdown("./issue.md") → TaskRequest
│       └── ValueError → display error and exit(1)
│
├── [5] minimize_context("src/api.py") → MinimizedContext
│
├── [6] Assembly of OrchestratorInput(task, contexts, targets, cwd)
│
├── [7] DI: service creation
│       └── OpenRouterLLMService → CodingAgentService, GatekeeperService
│       └── OEM, GitManager
│       └── OrchestratorService(all services)
│
├── [8] RichCLICallback(console, auto_approve=args.yes)
│
├── [9] await orchestrator.run(input, cli_callback)
│       │
│       ├── Orchestrator → cli_callback.display_plan(plan)
│       │                → cli_callback.ask_approval("Approve plan?")
│       ├── Orchestrator → cli_callback.ask_clarification("Question?")
│       ├── Orchestrator → cli_callback.display_diff(diff)
│       │                → cli_callback.ask_approval("Commit?")
│       ├── Orchestrator → cli_callback.display_error("Error: ...")
│       └── Returns ExecutionTraceLog
│
├── [10] cli_callback.display_trace(trace) → final summary
│
└── [11] sys.exit(0 | 1)
```

### 3.3 Asynchronous Flow

`async_main` is an `async def` function launched by `asyncio.run()`. Blocking I/O (user input) is wrapped by `asyncio.to_thread(input, prompt)` within `RichCLICallback` to avoid blocking the event loop:

```python
# Inside RichCLICallback:
async def _get_user_input(self, prompt: str) -> str:
    """Blocking input() wrapped in asyncio.to_thread."""
    return await asyncio.to_thread(input, prompt)
```

---

## 4. Prompt and Context Management

### 4.1 Lack of LLM Prompts — CLI is Promptless

The CLI does not build any `system_message` or `user_message` for LLM models. The following files are responsible for this:
- `orchestrator_prompts.py` → `build_orchestrator_system_message()`, `build_planning_user_message()`.
- `coder_prompts.py` → `CODER_SYSTEM_PROMPT`.
- `gatekeeper_prompts.py` → `GATEKEEPER_SYSTEM_PROMPT`.

### 4.2 CLI Context — Terminal Messages

The CLI defines static message constants for the presentation layer:

```python
# src/cli_callback.py — message constants (deterministic, no LLM)

BANNER = "[bold blue]🔧 fixy[/bold blue] — AI Bug Fixer"

PLAN_HEADER = "[bold]📋 Execution Plan[/bold] (FileActions to approve):"

APPROVAL_PROMPT_PLAN = (
    "[yellow]Approve the above plan?[/yellow] "
    "[dim](Y/n, Enter = Yes)[/dim]: "
)

APPROVAL_PROMPT_COMMIT = (
    "[yellow]Commit changes to the branch?[/yellow] "
    "[dim](Y/n, Enter = Yes)[/dim]: "
)

CLARIFICATION_HEADER = "[bold yellow]❓ The Orchestrator requires clarification:[/bold yellow]"

DIFF_HEADER = "[bold]📝 Changes Diff (to approve):[/bold]"

AUTO_APPROVE_WARNING = (
    "[bold red]⚠  AUTO-APPROVE MODE (--yes) ACTIVE[/bold red]\n"
    "[red]All HITL approvals will be automatically accepted.\n"
    "NOT recommended for production repositories.[/red]"
)

STATUS_COLORS = {
    "PENDING":                      "dim",
    "CLARIFICATION_NEEDED":         "yellow",
    "PLAN_APPROVED":                "green",
    "EXECUTING":                    "blue",
    "GATEKEEPER_FAILED_RETRYING":   "yellow",
    "FAIL_SAFE_TRIGGERED":          "red",
    "SUCCESS":                      "bold green",
}
```

---

## 5. Security and Isolation Considerations

### 5.1 API Key Isolation in the CLI

```
┌───────────────────────────────────────────────────────────────┐
│  cli.py                                                       │
│  ├── load_dotenv(".env.agent")                                │
│  │    └── OPENROUTER_API_KEY → os.environ (process only)      │
│  ├── OpenRouterLLMService(api_key=os.environ[...])            │
│  │    └── Key lives EXCLUSIVELY in the LLM service instance   │
│  └── RichCLICallback                                          │
│       └── ZERO access to keys, API logs, prompts              │
│                                                               │
│  Guarantees:                                                  │
│  • API Key NEVER prints to stdout/stderr                      │
│  • display_trace() renders EventsLog without exposing keys    │
│  • --yes DOES NOT bypass security validation                  │
└───────────────────────────────────────────────────────────────┘
```

### 5.2 `--yes` Mode — Security Adjustments

| What `--yes` does | What `--yes` DOES NOT do |
|---|---|
| Auto-approve plan (HITL point 2) | DOES NOT bypass Dirty Working Tree Guard |
| Auto-approve commit (HITL point 3) | DOES NOT bypass path validation (SecurityError) |
| Auto-reply to clarification (empty string = "no extra info") | DOES NOT bypass Markdown file validation (ValueError) |
| Displays `AUTO_APPROVE_WARNING` | DOES NOT bypass Fail-Safe budget |

### 5.3 Input File Path Validation

```python
def validate_task_file_path(task_file: str, project_root: str) -> Path:
    """
    Verifies that the .md file exists and resides within the project directory.
    Protects against path traversal right at the CLI input stage.
    """
    resolved = Path(task_file).resolve()
    project_resolved = Path(project_root).resolve()

    if not str(resolved).startswith(str(project_resolved)):
        raise SecurityError(
            f"File path '{task_file}' points outside the project directory."
        )

    if not resolved.exists() or not resolved.is_file():
        raise ValueError(f"File '{task_file}' does not exist or is not a file.")

    return resolved
```

---

## 6. Error Handling and Fail-Safe

### 6.1 CLI-Level Error Hierarchy

```
cli.py main()
│
├── [ARGPARSE] Missing required argument
│       → argparse: automatic error message + exit(2)
│
├── [VALIDATION] The .md file does not exist
│       → "Error: File 'X' does not exist." + exit(1)
│
├── [VALIDATION] Missing .env.agent
│       → "Error: File '.env.agent' does not exist. Create it with a key..." + exit(1)
│
├── [PARSER] ValueError (missing markdown sections)
│       → "Parsing error: Missing required section: Problem Definition" + exit(1)
│
├── [AST] Context minimization error
│       → "Warning: Minimization of 'X' failed. Skipping." (continuation)
│
├── [ORCHESTRATOR] GitDirtyWorkingTreeError
│       → Panel with instruction "git stash" / "git commit" + exit(1)
│
├── [ORCHESTRATOR] SecurityError
│       → Panel with path traversal warning + exit(1)
│
├── [ORCHESTRATOR] BudgetExhaustedError
│       → Panel with budget exhaustion info + branch name + exit(1)
│
├── [ORCHESTRATOR] ValueError (missing API key)
│       → "Error: OPENROUTER_API_KEY not set in .env.agent" + exit(1)
│
├── [USER] KeyboardInterrupt (Ctrl+C)
│       → "Interrupted by user" + exit(130)
│
└── [UNEXPECTED] Exception
        → "Unexpected error: <type>: <desc>" + exit(1)
```

### 6.2 Mapping Exceptions to Rich Messages

```python
ERROR_HANDLERS: dict[type[Exception], Callable[[Exception], Panel]] = {
    GitDirtyWorkingTreeError: lambda e: Panel(
        f"[red]{e}[/red]\n\n"
        "[yellow]Solution:[/yellow] Execute one of the following:\n"
        "  • [bold]git stash[/bold] — temporarily stash changes\n"
        "  • [bold]git commit -am 'wip'[/bold] — commit current changes",
        title="[bold red]❌ Dirty Working Tree[/bold red]",
        border_style="red",
    ),
    BudgetExhaustedError: lambda e: Panel(
        f"[red]{e}[/red]\n\n"
        "[yellow]The branch with the last attempt has been preserved for manual review.[/yellow]",
        title="[bold red]❌ Budget exhausted (Fail-Safe)[/bold red]",
        border_style="red",
    ),
    SecurityError: lambda e: Panel(
        f"[red]{e}[/red]",
        title="[bold red]🛡️ Security violation[/bold red]",
        border_style="red",
    ),
}
```

### 6.3 Error Handling in `RichCLICallback`

Callback methods **do not catch exceptions** — they propagate them to the Orchestrator, which manages the loop itself. The only exception: `ask_approval` and `ask_clarification` may throw `KeyboardInterrupt`, which is caught in `cli.py::main()`.

---

## 7. Implementation Steps

### Step 1: Installing Dependencies (`pyproject.toml`)

**File**: `pyproject.toml`

Adding the `rich` library to project dependencies:

```toml
dependencies = [
    "python-dotenv>=1.2.2",
    "ruff>=0.15.8",
    "rich>=14.0.0",
]
```

> **Note**: `prompt_toolkit` is not required — `asyncio.to_thread(input, ...)` is sufficient for the MVP. `prompt_toolkit` can be added post-MVP if input history, auto-complete, etc. are needed.

**Check**:
- `uv add rich` installs without conflicts.
- `from rich.console import Console` works in Python 3.14+.

---

### Step 2: Implementing `CLICallbackProtocol` (Protocol — `src/agents/cli_protocol.py`)

**File**: `src/agents/cli_protocol.py`

> This file is defined in the Orchestrator plan (§Step 3). The CLI implementation **does not modify it**, it merely imports it.

```python
from typing import Protocol, List
from src.models import FileAction, ExecutionTraceLog


class CLICallbackProtocol(Protocol):
    """
    Interface (structural typing) for Orchestrator to CLI communication.
    Implemented by RichCLICallback.
    Can be mocked in Orchestrator tests.
    """
    async def display_plan(self, plan: List[FileAction]) -> None: ...
    async def ask_approval(self, prompt: str) -> bool: ...
    async def ask_clarification(self, question: str) -> str: ...
    async def display_diff(self, diff: str) -> None: ...
    async def display_trace(self, trace: ExecutionTraceLog) -> None: ...
    async def display_error(self, message: str) -> None: ...
```

**Check**:
- The interface has exactly 6 asynchronous methods.
- `mypy` confirms that `RichCLICallback` is structurally compatible with `CLICallbackProtocol`.

---

### Step 3: Implementing `RichCLICallback` (`src/cli_callback.py`)

**File**: `src/cli_callback.py`

The main class implementing the callback with Rich UI:

```python
import asyncio
from typing import List

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.syntax import Syntax

from src.models import (
    FileAction, ExecutionTraceLog, ExecutionTraceLogStatus,
)


STATUS_COLORS = {
    ExecutionTraceLogStatus.PENDING:                    "dim",
    ExecutionTraceLogStatus.CLARIFICATION_NEEDED:       "yellow",
    ExecutionTraceLogStatus.PLAN_APPROVED:              "green",
    ExecutionTraceLogStatus.EXECUTING:                  "blue",
    ExecutionTraceLogStatus.GATEKEEPER_FAILED_RETRYING: "yellow",
    ExecutionTraceLogStatus.FAIL_SAFE_TRIGGERED:        "red",
    ExecutionTraceLogStatus.SUCCESS:                    "bold green",
}

AUTO_APPROVE_WARNING = (
    "[bold red]⚠  AUTO-APPROVE MODE (--yes) ACTIVE[/bold red]\n"
    "[red]All HITL approvals will be automatically accepted.\n"
    "NOT recommended for production repositories.[/red]"
)


class RichCLICallback:
    """
    CLICallbackProtocol implementation using the Rich library.
    Renders plan, diff, trace, clarification, and approval in the terminal.
    """

    def __init__(self, console: Console, auto_approve: bool = False) -> None:
        self._console = console
        self._auto_approve = auto_approve

        if self._auto_approve:
            self._console.print(Panel(AUTO_APPROVE_WARNING, border_style="red"))

    async def display_plan(self, plan: List[FileAction]) -> None:
        """Renders the execution plan as a Rich Table with FileActions."""
        self._console.print()
        self._console.print("[bold]📋 Execution Plan[/bold]")

        table = Table(show_header=True, header_style="bold cyan")
        table.add_column("#", style="dim", width=4)
        table.add_column("Type", style="bold", width=8)
        table.add_column("File Path", style="green")
        table.add_column("Change Description", style="white")

        action_styles = {
            "MODIFY": "[yellow]MODIFY[/yellow]",
            "CREATE": "[green]CREATE[/green]",
            "DELETE": "[red]DELETE[/red]",
        }

        for i, action in enumerate(plan, 1):
            styled_type = action_styles.get(
                action.action_type.value, action.action_type.value
            )
            table.add_row(
                str(i),
                styled_type,
                action.file_path,
                action.description,
            )

        self._console.print(table)
        self._console.print()

    async def ask_approval(self, prompt: str) -> bool:
        """
        Displays approval prompt and waits for Y/N.
        In --yes mode automatically returns True with a warning.
        """
        if self._auto_approve:
            self._console.print(
                f"[dim]{prompt}[/dim] → [yellow]AUTO-APPROVED (--yes)[/yellow]"
            )
            return True

        response = await asyncio.to_thread(
            input, f"{prompt} (Y/n, Enter = Yes): "
        )
        return response.strip().lower() in ("", "y", "yes", "tak")

    async def ask_clarification(self, question: str) -> str:
        """
        Displays clarification question and awaits response.
        In --yes mode returns an empty string (no additional information).
        """
        self._console.print()
        self._console.print(
            Panel(
                question,
                title="[bold yellow]❓ Clarification Required[/bold yellow]",
                border_style="yellow",
            )
        )

        if self._auto_approve:
            self._console.print(
                "[dim]→ AUTO-SKIP (--yes): no additional information.[/dim]"
            )
            return ""

        response = await asyncio.to_thread(
            input, "Your response: "
        )
        return response.strip()

    async def display_diff(self, diff: str) -> None:
        """Renders change diff with syntax highlighting."""
        self._console.print()
        self._console.print("[bold]📝 Changes Diff:[/bold]")

        syntax = Syntax(
            diff,
            "diff",
            theme="monokai",
            line_numbers=True,
            word_wrap=True,
        )
        self._console.print(syntax)
        self._console.print()

    async def display_trace(self, trace: ExecutionTraceLog) -> None:
        """Renders the ExecutionTraceLog summary as Rich Panels + Table."""
        self._console.print()

        # --- Status panel ---
        status_color = STATUS_COLORS.get(trace.final_status, "white")
        self._console.print(
            Panel(
                f"[{status_color}]{trace.final_status.value}[/{status_color}]",
                title="[bold]📊 Final Status[/bold]",
                border_style=status_color.split()[-1],  # extract color name
            )
        )

        # --- Statistics ---
        stats_table = Table(show_header=False, box=None)
        stats_table.add_column("Key", style="dim")
        stats_table.add_column("Value", style="bold")
        stats_table.add_row("Retries used (global)", str(trace.retries_used))
        stats_table.add_row(
            "Retries per file",
            ", ".join(
                f"{k}: {v}" for k, v in trace.retries_per_file.items()
            ) or "—",
        )
        stats_table.add_row(
            "Plan (files)",
            str(len(trace.plan)) if trace.plan else "—",
        )
        self._console.print(stats_table)

        # --- Event Log ---
        if trace.trace_events_log:
            self._console.print()
            self._console.print("[bold]📜 Execution Trace Log:[/bold]")
            for event in trace.trace_events_log:
                # Coloring per prefix
                if event.startswith("[FAIL-SAFE]"):
                    self._console.print(f"  [red]{event}[/red]")
                elif event.startswith("[GATEKEEPER] REJECTED"):
                    self._console.print(f"  [yellow]{event}[/yellow]")
                elif event.startswith("[GATEKEEPER] APPROVED"):
                    self._console.print(f"  [green]{event}[/green]")
                elif event.startswith("[CODER]"):
                    self._console.print(f"  [cyan]{event}[/cyan]")
                elif event.startswith("[ORCHESTRATOR]"):
                    self._console.print(f"  [blue]{event}[/blue]")
                elif event.startswith("[OEM]"):
                    self._console.print(f"  [magenta]{event}[/magenta]")
                else:
                    self._console.print(f"  {event}")

        self._console.print()

    async def display_error(self, message: str) -> None:
        """Renders an error in a red Rich panel."""
        self._console.print(
            Panel(
                f"[red]{message}[/red]",
                title="[bold red]❌ Error[/bold red]",
                border_style="red",
            )
        )
```

**Check**:
- `mypy` confirms structural typing with `CLICallbackProtocol`.
- Each method is `async` (required by Protocol).
- `ask_approval` and `ask_clarification` use `asyncio.to_thread(input, ...)` — they do not block the event loop.
- The `--yes` mode correctly auto-approves.

---

### Step 4: Implementing CLI entry point (`src/cli.py`)

**File**: `src/cli.py`

Full implementation from section 3.1. Key elements:
1. `build_argument_parser()` — argparse with the `run` subcommand.
2. `async_main(args)` — asynchronous pipeline: parse → minimize → DI → orchestrator.run().
3. `main()` — synchronous wrapper with `asyncio.run()` + top-level exception handling.

**Check**:
- `fixy run ./issue.md` without -targets → correct execution (empty targets list).
- `fixy run ./issue.md -targets src/a.py src/b.py` → 2 files in targets.
- `fixy run` without path → argparse error.
- `fixy run ./nonexistent.md` → error "File does not exist".
- `fixy run ./issue.md --yes` → auto-approve warning.

---

### Step 5: Hooking up the entry point in `main.py` / `pyproject.toml`

**File**: `main.py`

```python
from src.cli import main

if __name__ == "__main__":
    main()
```

**File**: `pyproject.toml` (optionally, console script):

```toml
[project.scripts]
fixy = "src.cli:main"
```

After `uv pip install -e .` (or `pip install -e .`), the `fixy run ...` command will be accessible globally.

**Check**:
- `python main.py run ./issue.md` works.
- `fixy run ./issue.md` works (after console script installation).

---

### Step 6: CLICallback unit tests (`tests/test_cli_callback.py`)

**File**: `tests/test_cli_callback.py`

```python
import pytest
from io import StringIO
from rich.console import Console
from unittest.mock import AsyncMock, patch

from src.cli_callback import RichCLICallback
from src.models import (
    FileAction, ActionType, ExecutionTraceLog, ExecutionTraceLogStatus,
    TaskRequest,
)


@pytest.fixture
def console() -> Console:
    """Console rendering to StringIO (no physical terminal)."""
    return Console(file=StringIO(), force_terminal=True)


@pytest.fixture
def callback(console: Console) -> RichCLICallback:
    return RichCLICallback(console=console, auto_approve=False)


@pytest.fixture
def auto_callback(console: Console) -> RichCLICallback:
    return RichCLICallback(console=console, auto_approve=True)


# --- display_plan ---

@pytest.mark.asyncio
async def test_display_plan_renders_table(callback: RichCLICallback):
    """Plan displays a Rich Table with correct columns."""
    plan = [
        FileAction(
            action_type=ActionType.MODIFY,
            file_path="src/main.py",
            description="Fix import",
        ),
        FileAction(
            action_type=ActionType.CREATE,
            file_path="src/utils.py",
            description="New generic module",
        ),
    ]
    await callback.display_plan(plan)
    output = callback._console.file.getvalue()
    assert "src/main.py" in output
    assert "src/utils.py" in output
    assert "MODIFY" in output
    assert "CREATE" in output


# --- ask_approval ---

@pytest.mark.asyncio
async def test_ask_approval_yes(callback: RichCLICallback):
    """'y' response → True."""
    with patch("src.cli_callback.asyncio.to_thread", return_value="y"):
        result = await callback.ask_approval("Approve?")
    assert result is True


@pytest.mark.asyncio
async def test_ask_approval_empty_enter(callback: RichCLICallback):
    """Empty Enter → True (default Yes)."""
    with patch("src.cli_callback.asyncio.to_thread", return_value=""):
        result = await callback.ask_approval("Approve?")
    assert result is True


@pytest.mark.asyncio
async def test_ask_approval_no(callback: RichCLICallback):
    """'n' response → False."""
    with patch("src.cli_callback.asyncio.to_thread", return_value="n"):
        result = await callback.ask_approval("Approve?")
    assert result is False


@pytest.mark.asyncio
async def test_ask_approval_auto_mode(auto_callback: RichCLICallback):
    """--yes mode → always True without asking."""
    result = await auto_callback.ask_approval("Approve?")
    assert result is True


# --- ask_clarification ---

@pytest.mark.asyncio
async def test_ask_clarification_returns_input(callback: RichCLICallback):
    """Returns the user response (stripped)."""
    with patch("src.cli_callback.asyncio.to_thread", return_value="  src/api.py  "):
        result = await callback.ask_clarification("Provide file path")
    assert result == "src/api.py"


@pytest.mark.asyncio
async def test_ask_clarification_auto_mode(auto_callback: RichCLICallback):
    """--yes mode → empty string."""
    result = await auto_callback.ask_clarification("Provide path")
    assert result == ""


# --- display_diff ---

@pytest.mark.asyncio
async def test_display_diff_renders_syntax(callback: RichCLICallback):
    """Diff is rendered with syntax highlighting (does not throw exception)."""
    diff = "--- a/src/main.py\n+++ b/src/main.py\n@@ -1,3 +1,3 @@\n-old\n+new\n same"
    await callback.display_diff(diff)
    output = callback._console.file.getvalue()
    assert "old" in output or "new" in output  # Rich renders with colors


# --- display_trace ---

@pytest.mark.asyncio
async def test_display_trace_renders_status(callback: RichCLICallback):
    """Trace displays status and events."""
    trace = ExecutionTraceLog(
        original_task=TaskRequest(
            problem_definition="Bug in API",
            expected_results="Tests pass",
        ),
        final_status=ExecutionTraceLogStatus.SUCCESS,
        retries_used=1,
        trace_events_log=[
            "[ORCHESTRATOR] Plan approved.",
            "[CODER] Attempt 1/3 for src/api.py (MODIFY)",
            "[GATEKEEPER] APPROVED: OK",
        ],
    )
    await callback.display_trace(trace)
    output = callback._console.file.getvalue()
    assert "SUCCESS" in output


# --- display_error ---

@pytest.mark.asyncio
async def test_display_error_renders_panel(callback: RichCLICallback):
    """Error is rendered in a red panel."""
    await callback.display_error("Something went wrong")
    output = callback._console.file.getvalue()
    assert "Something went wrong" in output
```

**Check**:
- Tests do not require a physical terminal (Rich Console with `file=StringIO()`).
- 10 tests covering all 6 CLICallbackProtocol methods.
- `--yes` mode tests confirm auto-approve.
- Mocked `asyncio.to_thread` — no blocking I/O in tests.

---

### Step 7: CLI Integration Tests (`tests/test_cli_integration.py`)

**File**: `tests/test_cli_integration.py`

```python
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from src.cli import build_argument_parser, async_main


def test_argparse_run_with_task_file():
    """Correct execution of 'run ./issue.md' parsing."""
    parser = build_argument_parser()
    args = parser.parse_args(["run", "./issue.md"])
    assert args.command == "run"
    assert args.task_file == "./issue.md"
    assert args.targets == []
    assert args.yes is False


def test_argparse_run_with_targets():
    """Correct parsing with -targets."""
    parser = build_argument_parser()
    args = parser.parse_args(["run", "./issue.md", "-targets", "a.py", "b.py"])
    assert args.targets == ["a.py", "b.py"]


def test_argparse_run_with_yes():
    """Correct parsing of --yes."""
    parser = build_argument_parser()
    args = parser.parse_args(["run", "./issue.md", "--yes"])
    assert args.yes is True


def test_argparse_missing_command():
    """Missing subcommand → SystemExit."""
    parser = build_argument_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])
```

**Check**:
- `argparse` tests don't require services or I/O.
- Proper validation of `--yes` and `-targets` flag parsing.

---

## Project File Summary

```
src/
├── cli.py                             # Entry point: argparse, DI, async pipeline (NEW)
├── cli_callback.py                    # RichCLICallback — Protocol implementation (NEW)
├── models.py                          # (no changes — consumed)
├── exceptions.py                      # (no changes — consumed, assumes G-5 completed)
├── agents/
│   ├── cli_protocol.py               # CLICallbackProtocol (defined in orchestrator-plan)
│   ├── orchestrator.py                # (consumes CLICallbackProtocol — no changes)
│   └── ...
├── services/
│   ├── parser.py                      # parse_task_markdown() (consumed — no changes)
│   ├── ast_minimizer.py               # minimize_context() (consumed — no changes)
│   ├── openrouter_service.py          # (consumed — no changes)
│   ├── execution.py                   # OEM (consumed — no changes)
│   └── git_ops.py                     # GitManager (consumed — no changes)
main.py                                # Updated: from src.cli import main (MODIFY)
pyproject.toml                         # + rich, + [project.scripts] (MODIFY)
tests/
├── test_cli_callback.py               # RichCLICallback unit tests (NEW — 10 tests)
├── test_cli_integration.py            # argparse + DI tests (NEW — 4 tests)
```

### Dependencies on other plans:
| Plan | Status | Required by CLI? |
|---|---|---|
| Orchestrator (`orchestrator-agent-plan.md`) | ✅ Ready | **YES** — defines `CLICallbackProtocol` and `OrchestratorService.run()` |
| Parser (`parser-plan.md`) | 🟡 To Expand (G-7) | **YES** — `parse_task_markdown()` invoked from `cli.py` |
| AST Minimizer (in `parser-plan.md`) | 🟡 To Expand (G-7) | **YES** — `minimize_context()` invoked from `cli.py` |
| Exceptions (`src/exceptions.py`) | 🟡 To Do (G-5) | **YES** — imported in `cli.py` error handling |
| LLM Service | ✅ Ready | **YES** — instantiated in DI inside `cli.py` |
| Coder Agent | ✅ Ready | Indirectly — injected into Orchestrator |
| Gatekeeper Agent | ✅ Ready | Indirectly — injected into Orchestrator |
| Git/OEM Manager | 🟡 To Expand (G-6) | **YES** — instantiated in DI inside `cli.py` |

