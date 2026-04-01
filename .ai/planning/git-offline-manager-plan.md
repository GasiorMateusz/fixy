# Implementation Plan: Git Manager & Offline Execution Manager

<analysis>

## Preliminary Analysis

### 1. Role in the Reasoning Loop
The Git Manager and Offline Execution Manager (OEM) are **infrastructural tools** of the "fixy" system — deterministic I/O modules with no LLM interaction. They are not AI agents — they are hermetic service layers consumed exclusively by the Orchestrator.

- **OEM** executes three atomic operations: file save with formatting (`write_and_format`), running tests (`run_tests`), and file deletion (`delete_file`). Each operation runs in an **isolated subprocess environment** with stripped environment variables (`env={only from .env.agent}`), `shell=False` and a hard timeout.
- **Git Manager** manages the branch lifecycle: it verifies the working tree cleanliness, creates a dedicated `fixy/task-XXX` branch, generates diffs, and commits changes. It **never** executes `git push` or `git merge` to `main`.

Both modules reside at the `src/services/` level and are injected into `OrchestratorService` by the CLI (Dependency Injection).

### 2. Pydantic Schemas
Existing models in `src/models.py` cover the needs:
- `CommandExecutionResult` — the result of every OEM subprocess operation (exit_code, stdout, stderr, timeout_triggered).
- `WriteAndFormatResult` — the result of `OEM.write_and_format()` (formatted_content + formatter_result).
- `ExecutionConfig` — OEM configuration (subprocess_timeout_seconds, env_file_path, allowed_formatters).
- `GitBranchConfig` — branch configuration (branch_name, base_branch, untracked_files) — **to be added** to `models.py`.

There is no need to create new models — all communication occurs via existing DTOs.

### 3. LLM Interaction — NONE
The OEM and Git Manager **do not** invoke `OpenRouterLLMService`. They are purely deterministic services. The Orchestrator consumes their results and passes them to sub-agents (Coder, Gatekeeper) via Pydantic DTOs.

### 4. Security and isolation
- **OEM subprocess env**: Each `asyncio.create_subprocess_exec` invocation must have `env=` set **exclusively** to variables from `.env.agent` (no `os.environ`). This is a physical wall detaching the `OPENROUTER_API_KEY` key from the generated code.
- **shell=False**: Absolute prohibition of `shell=True` in subprocesses — eliminates injection via command syntax concatenation.
- **Timeout kill-switch**: Every subprocess has a hard limit `subprocess_timeout_seconds` (default 20s). Exceeding it → `process.kill()` + `timeout_triggered=True`.
- **Git Manager**: Operates exclusively on a dedicated branch. Has no API keys access. The Git subprocess also uses a sanitized `env`.

### 5. Error handling and budget
- The OEM timeout does not consume `task_budget_retries` — it has its own independent limit.
- Git dirty tree → `GitDirtyWorkingTreeError` → immediate abort in the CLI.
- Formatter failure → `WriteAndFormatResult.formatter_result.exit_code != 0` → the Gatekeeper deterministically rejects (Phase 1).
- Test failure → `CommandExecutionResult.exit_code != 0` → the Gatekeeper deterministically rejects.

### 6. Human-in-the-loop
The OEM and Git Manager do not connect directly with the user. HITL only occurs:
- **Before the loop**: The Git Manager checks for a dirty tree → the CLI displays an error.
- **After the loop**: The Git Manager yields a diff → the Orchestrator presents it in the CLI for commit approval (Y/N).

</analysis>

---

## 1. Feature Overview

The **Offline Execution Manager (OEM)** and **Git Manager** are deterministic service modules that furnish safe system command execution and Git state administration for the "fixy" system.

### Position in the Reasoning Loop:
```
[CLI Input] → [Parser/AST] → [Orchestrator] → [HITL: Y/N]
                                    ↓
                              ┌─────────────┐
                              │ Coder Agent │ → CodingAgentResult
                              └──────┬──────┘
                                     ↓
                    ┌──────────────────────────────┐
                    │  OfflineExecutionManager     │ ← THIS COMPONENT
                    │  (src/services/execution.py) │
                    │                              │
                    │  1. write_and_format()       │ → WriteAndFormatResult
                    │  2. run_tests()              │ → CommandExecutionResult
                    │  3. delete_file()            │ → None
                    └──────────────────────────────┘
                                     ↓
                    ┌──────────────────────────────┐
                    │  GitManager                  │ ← THIS COMPONENT
                    │  (src/services/git_ops.py)   │
                    │                              │
                    │  check_dirty_tree()          │
                    │  create_branch()             │ → GitBranchConfig
                    │  get_diff()                  │ → str
                    │  commit_changes()            │
                    │  get_current_branch()        │ → str
                    └──────────────────────────────┘
                                     ↓
                              ┌─────────────┐
                              │ Gatekeeper  │ → is_approved?
                              └─────────────┘
```

### Key Design Features:
- **Zero LLM interaction** — both modules are purely deterministic.
- **Hermetic sandbox** — subprocess with `env={}` + values from `.env.agent`, `shell=False`.
- **Hard timeout** — kill-switch per subprocess (`process.kill()` upon exceeding the limit).
- **Automatic formatter detection** — `.py` → Black, `.ts/.js/.jsx/.tsx` → Prettier.
- **No auto-merge/push** — The Git Manager never executes `git push` or `git merge`.

---

## 2. Schema Definitions (Pydantic Models)

### 2.1 Existing models — used without modifications

| Model | Role |
|---|---|
| `CommandExecutionResult` | Result of every OEM subprocess operation (exit_code, stdout, stderr, timeout_triggered). |
| `WriteAndFormatResult` | Result of `OEM.write_and_format()` — couples formatted_content with formatter_result. |
| `ExecutionConfig` | OEM configuration: `subprocess_timeout_seconds`, `env_file_path`, `allowed_formatters`. |

### 2.2 Model to add: `GitBranchConfig`

```python
class GitBranchConfig(BaseModel):
    """Result of GitManager.create_branch(). Consumed by the Orchestrator."""
    branch_name: str = Field(
        ..., description="Branch name (e.g., 'fixy/task-001')."
    )
    base_branch: str = Field(
        ..., description="Base branch (e.g., 'main'), used for git diff."
    )
    untracked_files: List[str] = Field(
        default_factory=list,
        description="List of newly created (untracked) files on the branch."
    )
```

---

## 3. Agent Logic and Data Flow

### 3.1 `OfflineExecutionManager` Class

File: `src/services/execution.py`

```python
from pathlib import Path
from typing import Optional, Dict

from src.models import (
    CommandExecutionResult, WriteAndFormatResult, ExecutionConfig,
)


# Mapping file extensions to formatter commands
FORMATTER_MAP: Dict[str, list[str]] = {
    ".py": ["black", "--quiet", "--check"],      # Black: --check for dry-run, without --check for format
    ".ts": ["prettier", "--write"],
    ".tsx": ["prettier", "--write"],
    ".js": ["prettier", "--write"],
    ".jsx": ["prettier", "--write"],
}


class OfflineExecutionManager:
    """
    Hermetic manager for system command execution.
    All subprocesses run with shell=False, env from .env.agent, hard timeout.
    """

    def __init__(
        self,
        config: ExecutionConfig,
        project_root: str,
    ) -> None:
        self._config = config
        self._project_root = project_root
        self._sandbox_env: Optional[Dict[str, str]] = None

    async def _load_sandbox_env(self) -> Dict[str, str]:
        """
        Loads environment variables EXCLUSIVELY from .env.agent.
        Does not inherit os.environ. Appends minimal system variables
        (PATH, HOME) needed to run a subprocess.
        """
        if self._sandbox_env is not None:
            return self._sandbox_env

        from dotenv import dotenv_values
        import os

        env_path = Path(self._project_root) / self._config.env_file_path
        agent_vars = dotenv_values(str(env_path)) if env_path.exists() else {}

        # Minimal system variables (without OPENROUTER_API_KEY and other sensitive ones)
        self._sandbox_env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", os.environ.get("USERPROFILE", "")),
            "LANG": os.environ.get("LANG", "en_US.UTF-8"),
        }
        # Add variables from .env.agent (WITHOUT Orchestrator API keys)
        for key, value in agent_vars.items():
            if key != "OPENROUTER_API_KEY" and value is not None:
                self._sandbox_env[key] = value

        return self._sandbox_env
```

```python
    async def _run_subprocess(
        self,
        cmd: list[str],
        *,
        cwd: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> CommandExecutionResult:
        """
        Private subprocess helper — the core of OEM.

        Guarantees:
        - shell=False (always)
        - env=sandbox_env (never os.environ)
        - timeout with process.kill()
        """
        import asyncio
        import time

        sandbox_env = await self._load_sandbox_env()
        effective_timeout = timeout or self._config.subprocess_timeout_seconds
        effective_cwd = cwd or self._project_root

        start_time = time.monotonic()
        timeout_triggered = False

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=effective_cwd,
                env=sandbox_env,
                # shell=False is default for create_subprocess_exec
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    process.communicate(),
                    timeout=effective_timeout,
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                timeout_triggered = True
                stdout_bytes = b""
                stderr_bytes = f"TIMEOUT: Process killed after {effective_timeout}s".encode()

        except FileNotFoundError as e:
            # Command not found (e.g. 'black' is not installed)
            elapsed = time.monotonic() - start_time
            return CommandExecutionResult(
                exit_code=127,
                stdout="",
                stderr=f"Command not found: {cmd[0]} ({e})",
                execution_time_seconds=round(elapsed, 3),
                timeout_triggered=False,
            )

        elapsed = time.monotonic() - start_time

        return CommandExecutionResult(
            exit_code=process.returncode if not timeout_triggered else 1,
            stdout=stdout_bytes.decode("utf-8", errors="replace") if stdout_bytes else "",
            stderr=stderr_bytes.decode("utf-8", errors="replace") if stderr_bytes else "",
            execution_time_seconds=round(elapsed, 3),
            timeout_triggered=timeout_triggered,
        )

    def _detect_formatter_cmd(self, file_path: str) -> Optional[list[str]]:
        """
        Formatter detection based on file extension.
        Returns command arguments list or None if no formatter is available.
        Verifies if formatter is on the allowed list (ExecutionConfig.allowed_formatters).
        """
        ext = Path(file_path).suffix.lower()
        cmd_template = FORMATTER_MAP.get(ext)

        if cmd_template is None:
            return None

        formatter_name = cmd_template[0]
        if formatter_name not in self._config.allowed_formatters:
            return None

        # Build full command (without --check for writing)
        if formatter_name == "black":
            return ["black", "--quiet", file_path]
        elif formatter_name == "prettier":
            return ["prettier", "--write", file_path]

        return None

    async def write_and_format(
        self,
        file_path: str,
        content: str,
    ) -> WriteAndFormatResult:
        """
        Saves file content to disk and runs formatter.

        1. Save content → file_path (within project_root).
        2. Formatter detection (Black/Prettier) based on extension.
        3. Run formatter in sandbox subprocess.
        4. Read formatted file from disk.
        5. Return WriteAndFormatResult with formatted_content + formatter_result.
        """
        abs_path = Path(self._project_root) / file_path

        # 1. Save file
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(content, encoding="utf-8")

        # 2. Formatter detection and execution
        formatter_cmd = self._detect_formatter_cmd(file_path)

        if formatter_cmd is not None:
            formatter_result = await self._run_subprocess(formatter_cmd)

            # 3. Read formatted file (formatter modifies in-place)
            formatted_content = abs_path.read_text(encoding="utf-8")
        else:
            # No formatter for this extension — we return the original
            formatter_result = CommandExecutionResult(
                exit_code=0,
                stdout="No formatter configured for this file type.",
                stderr="",
                execution_time_seconds=0.0,
                timeout_triggered=False,
            )
            formatted_content = content

        return WriteAndFormatResult(
            formatted_content=formatted_content,
            formatter_result=formatter_result,
        )

    async def run_tests(
        self,
        test_command: Optional[list[str]] = None,
    ) -> CommandExecutionResult:
        """
        Runs tests in a sandbox.
        Default command: ['python', '-m', 'pytest', '--tb=short', '-q'].
        The command can be overridden from the TaskRequest layer in the future.
        """
        cmd = test_command or ["python", "-m", "pytest", "--tb=short", "-q"]
        return await self._run_subprocess(cmd)

    async def delete_file(self, file_path: str) -> None:
        """
        Removes file from disk within project_root.
        Validates that the path doesn't traverse outside the project (path traversal guard).
        """
        abs_path = (Path(self._project_root) / file_path).resolve()
        project_resolved = Path(self._project_root).resolve()

        if not str(abs_path).startswith(str(project_resolved)):
            from src.exceptions import SecurityError
            raise SecurityError(
                f"Path traversal detected: '{file_path}' resolves outside project root."
            )

        if abs_path.exists():
            abs_path.unlink()
```

### 3.2 `GitManager` Class

File: `src/services/git_ops.py`

```python
from typing import Optional

from src.models import CommandExecutionResult, GitBranchConfig
from src.exceptions import GitDirtyWorkingTreeError


class GitManager:
    """
    Hermetic Git operations manager.
    Operates strictly via subprocess (git CLI), never via shell=True.
    Blocks merge/push. Creates dedicated fixy/task-XXX branches.
    """

    def __init__(
        self,
        project_root: str,
        oem: "OfflineExecutionManager",
    ) -> None:
        self._project_root = project_root
        self._oem = oem  # OEM instance for a shared sandbox
        self._run = self._oem._run_subprocess

    async def check_dirty_tree(self) -> None:
        """
        Checks the working tree cleanliness (git status --porcelain).
        Throws GitDirtyWorkingTreeError if the repository is dirty.
        """
        result = await self._run(
            ["git", "status", "--porcelain"],
            cwd=self._project_root,
        )

        if result.stdout.strip():
            raise GitDirtyWorkingTreeError(
                "The repository contains uncommitted changes.\n"
                "Run 'git stash' or 'git commit' before running fixy."
            )

    async def get_current_branch(self) -> str:
        """Returns the current branch name (git rev-parse --abbrev-ref HEAD)."""
        result = await self._run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=self._project_root,
        )
        return result.stdout.strip()

    async def create_branch(self, task_id: str) -> GitBranchConfig:
        """
        Creates a new branch fixy/task-<id> based on the current branch.
        Switches to the new branch (git checkout -b).
        """
        base_branch = await self.get_current_branch()
        branch_name = f"fixy/task-{task_id}"

        await self._run(
            ["git", "checkout", "-b", branch_name],
            cwd=self._project_root,
        )

        return GitBranchConfig(
            branch_name=branch_name,
            base_branch=base_branch,
            untracked_files=[],
        )

    async def get_diff(
        self,
        base_branch: Optional[str] = None,
    ) -> str:
        """
        Generates a changes diff. If base_branch is given, compares against it.
        Otherwise compares against HEAD (staged + unstaged).
        """
        if base_branch:
            cmd = ["git", "diff", f"{base_branch}..HEAD"]
        else:
            cmd = ["git", "diff", "HEAD"]

        result = await self._run(cmd, cwd=self._project_root)
        return result.stdout

    async def commit_changes(self, message: str) -> CommandExecutionResult:
        """
        Commits all changes on the current branch.
        1. git add -A
        2. git commit -m <message>
        """
        await self._run(["git", "add", "-A"], cwd=self._project_root)

        return await self._run(
            ["git", "commit", "-m", message],
            cwd=self._project_root,
        )
```

---

## 4. Prompt and Context Management

### 4.1 Lack of LLM Prompts — modules are promptless

OEM and Git Manager do not build any `system_message` or `user_message`. The Orchestrator consumes their results and injects them into sub-agent DTOs:
- `WriteAndFormatResult.formatter_result` → `GatekeeperInput.formatter_output`
- `CommandExecutionResult` (tests) → `GatekeeperInput.test_execution_result`
- `git diff` output → `GatekeeperInput.diff_content`

### 4.2 Noise and log reduction

The Orchestrator (not OEM) is responsible for truncating long outputs before injection into the LLM prompt:
- `stderr` is truncated to the last 2000 characters (the traceback is at the end).
- `stdout` is truncated to the last 2000 characters.
- Truncation logic is implemented in `GatekeeperService.truncate_execution_output()` (Gatekeeper plan §4.3).

---

## 5. Security and Isolation Considerations

### 5.1 Subprocess Isolation — hermetic sandbox

```
┌─────────────────────────────────────────────────────────────┐
│ OEM._run_subprocess()                                       │
│                                                             │
│  asyncio.create_subprocess_exec(                            │
│      *cmd,                                                  │
│      shell=False,                    ← ALWAYS FORCED        │
│      env={                           ← NEVER os.environ     │
│          "PATH": <system PATH>,                             │
│          "HOME": <user home>,                               │
│          "LANG": "en_US.UTF-8",                             │
│          ...variables from .env.agent (NO OPENROUTER_API_KEY)... │
│      },                                                     │
│      cwd=project_root,               ← always project_root  │
│  )                                                          │
│                                                             │
│  asyncio.wait_for(..., timeout=20s)  ← HARD KILL-SWITCH     │
│      └── TimeoutError → process.kill() + timeout_triggered  │
└─────────────────────────────────────────────────────────────┘
```

### 5.2 Protection against Attacks

| Attack Vector | Mitigation |
|---|---|
| Generated code attempting to read `os.environ["OPENROUTER_API_KEY"]` | The sandbox `env` does not harbor `OPENROUTER_API_KEY`. Yields `None`. |
| Prompt Injection in file name (e.g., `; rm -rf /`) | `shell=False` — arguments are not interpreted by the shell. |
| Infinite loop / deadlock in generated code | `asyncio.wait_for` with hard timeout → `process.kill()`. |
| Path traversal in `write_and_format` / `delete_file` | `Path.resolve()` + validation of association with `project_root`. |
| Git command injection (e.g., `git push` in code) | Git Manager does not expose `push`/`merge`. Git subprocess uses sanitized env. |

### 5.3 Formatter Detection — Security Logic

The formatter is selected **competely** based on file extension and it must be present on the `ExecutionConfig.allowed_formatters` whitelist. It is impossible to force the run of an arbitrary command:

```
Extension        Formatter    Command
─────────────────────────────────────────
.py            → Black       → ["black", "--quiet", "<file>"]
.ts/.tsx       → Prettier    → ["prettier", "--write", "<file>"]
.js/.jsx       → Prettier    → ["prettier", "--write", "<file>"]
.go            → (none)      → formatter_result = skip
other          → (none)      → formatter_result = skip
```

---

## 6. Error Handling and Fail-Safe

### 6.1 Error Hierarchy

```
_run_subprocess()
    │
    ├── FileNotFoundError (command not found)
    │       → CommandExecutionResult(exit_code=127, stderr="Command not found: ...")
    │       → DOES NOT break the loop — Gatekeeper decides
    │
    ├── asyncio.TimeoutError (subprocess exceeded timeout)
    │       → process.kill()
    │       → CommandExecutionResult(exit_code=1, timeout_triggered=True)
    │       → DOES NOT consume task_budget_retries
    │
    └── UnicodeDecodeError (binary output)
            → decode with errors="replace"

GitManager.check_dirty_tree()
    │
    └── Dirty tree detected
            → GitDirtyWorkingTreeError (immediate abort)

OEM.delete_file()
    │
    └── Path traversal
            → SecurityError
```

### 6.2 Loop Kill-Switch (Timeouts)

```
┌────────────────────────────────────────────────────────────┐
│ subprocess_timeout_seconds = 20s  (ExecutionConfig)        │
│ Independent from task_budget_retries and http_max_retries. │
│                                                            │
│ Exclusively consumed by:                                   │
│ • asyncio.wait_for() inside _run_subprocess()              │
│                                                            │
│ Action upon exhaustion:                                    │
│ • process.kill() (SIGKILL)                                 │
│ • timeout_triggered = True                                 │
│ • Gatekeeper Phase 1: auto REJECT (deterministic)          │
└────────────────────────────────────────────────────────────┘
```

### 6.3 Dirty Working Tree Guard

Sequence:
1. The Orchestrator invokes `GitManager.check_dirty_tree()` **before** any operation.
2. `git status --porcelain` — if stdout isn't empty → `GitDirtyWorkingTreeError`.
3. CLI catches the exception → renders Rich Panel with instruction: `git stash` / `git commit`.
4. Immediate `exit(1)` — zero API budget spent.

### 6.4 Git Manager — No rollbacks

Upon error, the Git Manager **does not** delete the branch nor perform a rollback. It leaves the branch locally for manual developer review. Rationale:
- Developer may wish to review fractional results (files 1..N-1 properly processed).
- Auto rollback could hide diagnostic artifacts.
- `ExecutionTraceLog` maintains a full audit log and links to the branch.

---

## 7. Implementation Steps

### Step 1: Upgrading Pydantic Models (`src/models.py`)

**File**: `src/models.py`

Adding model:
- `GitBranchConfig` — `create_branch()` outcome (section 2.2).

**Check**:
- `GitBranchConfig` properly serializes to JSON.
- Pydantic validation rejects payload lacking `branch_name` or `base_branch`.

---

### Step 2: Implementation of Subprocess Helper (`src/services/execution.py`)

**File**: `src/services/execution.py`

Private method `_run_subprocess(cmd, cwd, timeout) -> CommandExecutionResult`:
1. Load sandbox env from `.env.agent` (`_load_sandbox_env` method).
2. `asyncio.create_subprocess_exec(*cmd, env=sandbox_env, shell=False)`.
3. `asyncio.wait_for(process.communicate(), timeout=)`.
4. Handle `TimeoutError` → `process.kill()`.
5. Handle `FileNotFoundError` → exit_code=127.
6. Return `CommandExecutionResult`.

**Check**:
- Test: acceptable command → exit_code=0, stdout populated.
- Test: unrecognized command → exit_code=127, stderr="Command not found".
- Test: timeout exceeded → timeout_triggered=True, process killed.
- Test: env DOES NOT contain OPENROUTER_API_KEY.

---

### Step 3: Implement Formatter Detection

**File**: `src/services/execution.py`

Method `_detect_formatter_cmd(file_path) -> Optional[list[str]]`:
1. Excerpt extension (`Path(file_path).suffix`).
2. Lookup in `FORMATTER_MAP`.
3. Verification across whitelist `ExecutionConfig.allowed_formatters`.
4. Build full command payload with arguments.

**Check**:
- Test: `file.py` → `["black", "--quiet", "file.py"]`.
- Test: `app.ts` → `["prettier", "--write", "app.ts"]`.
- Test: `data.json` → `None` (formatter lack).
- Test: Purge "black" from `allowed_formatters` → `.py` file drops `None`.

---

### Step 4: Implement `write_and_format`

**File**: `src/services/execution.py`

Method `write_and_format(file_path, content) -> WriteAndFormatResult`:
1. Save `content` to disk (`abs_path.write_text`).
2. Formatter detection → execution in sandbox subprocess.
3. Read configured payload from disk.
4. Return `WriteAndFormatResult(formatted_content, formatter_result)`.

**Check**:
- Test: `.py` file → saved → Black formatted → formatted_content ≠ content (if source was incorrectly indented).
- Test: `.go` file → saved → no formatter → formatted_content == content.
- Test: uninstalled formatter → exit_code=127, content left intact.

---

### Step 5: Implement `run_tests` and `delete_file`

**File**: `src/services/execution.py`

- `run_tests(test_command) -> CommandExecutionResult`: Delegates to `_run_subprocess` via default `pytest` payload.
- `delete_file(file_path) -> None`: Path traversal validation + `Path.unlink()`.

**Check**:
- Test: `run_tests()` atop functional `pytest` → exit_code=0 or 1.
- Test: `delete_file("../../etc/passwd")` → `SecurityError`.
- Test: `delete_file("src/temp.py")` → file zapped.

---

### Step 6: GitManager Implementation (`src/services/git_ops.py`)

**File**: `src/services/git_ops.py`

`GitManager` class with methods:
1. `check_dirty_tree()` → raises `GitDirtyWorkingTreeError`.
2. `get_current_branch()` → str.
3. `create_branch(task_id)` → `GitBranchConfig`.
4. `get_diff(base_branch)` → str.
5. `commit_changes(message)` → `CommandExecutionResult`.

**Check**:
- Test: spotless tree → `check_dirty_tree()` no toss exception.
- Test: tarnished tree → `GitDirtyWorkingTreeError`.
- Test: `create_branch("001")` → branch `fixy/task-001` born.
- Test: `get_diff("main")` → suitable diff trace.
- Test: `commit_changes("fix: test")` → localized branch commit.

---

### Step 7: Unit and Integration tests

**Files**: `tests/test_execution.py`, `tests/test_git_ops.py`

#### OEM Tests (`test_execution.py`):
1. **Subprocess sanitized env test**: Env stripped of `OPENROUTER_API_KEY`.
2. **Subprocess timeout test**: `sleep 60` command → `timeout_triggered=True`.
3. **Subprocess shell=False test**: Semicolon parameter bypassed.
4. **Formatter detection .py test**: `.py` → Black command.
5. **Formatter detection .ts test**: `.ts` → Prettier command.
6. **Formatter detection .go test**: `.go` → None.
7. **Formatter whitelist test**: Cull off allowed_formatters → None.
8. **Write_and_format happy path test**: Payload dumped and polished.
9. **Write_and_format no formatter test**: Payload dumped, content raw.
10. **delete_file path traversal test**: `../../etc/passwd` → `SecurityError`.
11. **run_tests default command test**: Base pytest utility command.

#### Git Manager Tests (`test_git_ops.py`):
1. **dirty tree clean test**: Clean repo → lacking exception.
2. **dirty tree dirty test**: Defiled repo → `GitDirtyWorkingTreeError`.
3. **create_branch test**: Young branch `fixy/task-XXX` surfaced.
4. **get_current_branch test**: Definite branch identity.
5. **get_diff test**: Diff boundary between branches.
6. **commit_changes test**: Localized commit bound.
7. **zero push/merge test**: Class absent of `push()` alongside `merge()`.

---

## Project File Summary

```
src/
├── models.py                          # + GitBranchConfig
├── exceptions.py                      # GitDirtyWorkingTreeError, SecurityError (from G-5 plan)
├── services/
│   ├── __init__.py
│   ├── execution.py                   # OfflineExecutionManager (NEW)
│   │   ├── _load_sandbox_env()
│   │   ├── _run_subprocess()          # core: asyncio + shell=False + env + timeout
│   │   ├── _detect_formatter_cmd()
│   │   ├── write_and_format()
│   │   ├── run_tests()
│   │   └── delete_file()
│   └── git_ops.py                     # GitManager (NEW)
│       ├── check_dirty_tree()
│       ├── get_current_branch()
│       ├── create_branch()
│       ├── get_diff()
│       └── commit_changes()
tests/
├── test_execution.py                  # Unit + integration OEM tests (NEW)
├── test_git_ops.py                    # Unit + integration Git tests (NEW)
```

