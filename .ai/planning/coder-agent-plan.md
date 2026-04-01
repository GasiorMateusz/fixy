# Implementation Plan: Coder Agent

<analysis>

## Preliminary Analysis

### 1. Role in the Reasoning Loop
The Coder Agent is a specialized second-level sub-agent invoked exclusively by the Orchestrator **after** the user approves a plan (Human-in-the-loop, `OrchestratorEvaluation.is_actionable == True` + CLI acceptance `Y`). Its sole task is to:
- Accept a **single** `FileAction` delegated from the approved plan (`execution_plan`).
- Accept a minimized AST context of the target file (full content or expanded function/class signatures for editing).
- Generate the **complete content of the resulting file** (`CodingAgentResult.file_content`) ready to be written to disk.

The Coder Agent **does not** have knowledge of the overall project structure. It only sees:
- `FileAction` (what to change, what action type: MODIFY/CREATE/DELETE).
- Target file context (from AST Minimizer — expanded to full code in the editing zone).
- The `TaskRequest` object (problem_definition, expected_results) as a domain anchor.
- Optionally: feedback from the previous Gatekeeper iteration (`GatekeeperReview.review_comments`).

### 2. Pydantic Schemas
Existing models cover most needs:
- **Input**: `FileAction` (from Orchestrator's plan) + `TaskRequest` (domain context) + `MinimizedContext` (AST code).
- **Output (result_type)**: `CodingAgentResult` (file_path + file_content) — strict schema enforced by Pydantic AI.

**One new internal DTO** is needed: `CoderAgentInput` — aggregating the input payload assembled by the Orchestrator (serialized to `user_message`).

### 3. Interaction with OpenRouterLLMService
The Coder Agent is a pure consumer of `generate_structured_response`:
```python
result = await llm_service.generate_structured_response(
    user_message=coder_input_serialized,
    schema_cls=CodingAgentResult,
    system_message=CODER_SYSTEM_PROMPT
)
```
It does not use `stream_chat` (does not need live streaming). The result is immediately a validated `CodingAgentResult` object.

### 4. Security and Isolation
- The Coder Agent does not perform any I/O operations itself — it only produces code text.
- Writing to disk, formatting (Black/Prettier), and tests are triggered by the OEM **after** returning the result.
- API keys are not injected into the prompt — they are isolated in `OpenRouterLLMService`.
- The system prompt contains anti-injection instructions: no generating code that reads environment variables, no importing `os.environ`.

### 5. Error Handling and Budget
- Pydantic validation (`CodingAgentResult`) catches formatting hallucinations. Incorrect response → retry within `task_budget_retries`.
- The Coder Agent is part of the Coder→Gatekeeper loop. Every iteration (Gatekeeper rejection + retry) decrements `task_budget_retries`.
- HTTP timeout and network errors have their own independent `http_max_retries` limit.

### 6. Human-in-the-loop
The Coder Agent does not contact the user directly. HITL occurs strictly:
- **Before** invoking Coder: Orchestrator presents the plan and waits for `Y/N`.
- **After** Coder→Gatekeeper loop: result (diff) is presented in CLI to approve commit.
Code formatting (Black/Prettier) is enforced by the OEM on the disk file between Coder and Gatekeeper.

</analysis>

---

## 1. Feature Overview

The **Coder Agent** is a specialized executive agent in the reasoning loop architecture of the "fixy" system. It represents the second link in the `Orchestrator → Coder → Gatekeeper` hierarchy and is solely responsible for **physically writing the solution code** based on precisely delegated, minimized context.

### Key Design Features:
- **Responsibility Isolation**: The Coder Agent doesn't know the whole project's structure — it operates exclusively on the scope of a single file (`FileAction`) with provided AST context.
- **Strict Schema Output**: LLM response is enforced by Pydantic AI in the `CodingAgentResult` format (strict mode), eliminating format hallucinations.
- **Statelessness**: Every Coder invocation is atomic. It does not store sessions — the loop state (retry counter, trace log) is managed by the Orchestrator.
- **Correction Loop**: Upon rejection by Gatekeeper, the Coder Agent receives feedback (`review_comments`) and retries within the `task_budget_retries` budget.

### Position in the Reasoning Loop:
```
[CLI Input] → [Parser/AST] → [Orchestrator] → [HITL: Y/N]
                                    ↓
                              ┌─────────────┐
                              │ Coder Agent  │ ← FileAction + MinimizedContext
                              └──────┬───────┘
                                     ↓
                              [OEM: Black/Prettier + disk write]
                                     ↓
                              ┌─────────────┐
                              │ Gatekeeper   │ → is_approved?
                              └──────┬───────┘
                                     ↓
                          [YES: diff + HITL commit] / [NO: retry ← review_comments]
```

---

## 2. Schema Definitions (Pydantic Models)

### 2.1 Existing Models — Used without modification

| Model | Role in Coder context |
|---|---|
| `TaskRequest` | Domain anchor — `problem_definition` and `expected_results` define the editing goal. |
| `FileAction` | Directive from Orchestrator's plan: what to do (`MODIFY`/`CREATE`/`DELETE`), on which file, with what description. |
| `CodingAgentResult` | **result_type** of the Pydantic AI agent — strict schema enforcing `file_path` (str) and `file_content` (str) fields. |
| `MinimizedContext` | Reduced AST context of the target file (signatures + expanded editing zone). |
| `GatekeeperReview` | Feedback from Gatekeeper (`is_approved`, `review_comments` fields) used as input for retry. |
| `LLMConfig` | Model parameters: `temperature`, `max_tokens`, `task_budget_retries`. |

### 2.2 New Model: `CoderAgentInput` (Internal DTO)

Aggregate assembled by the Orchestrator and serialized to `user_message` for LLM invocation:

```python
class CoderAgentInput(BaseModel):
    """
    Input payload assembled by the Orchestrator before invoking Coder Agent.
    Serialized to JSON as `user_message` in generate_structured_response.
    """
    task_context: TaskRequest = Field(
        ..., 
        description="Original problem description and expected results from the Markdown file."
    )
    file_action: FileAction = Field(
        ..., 
        description="Single operational directive: action type, file path, scope description."
    )
    current_file_content: Optional[str] = Field(
        None, 
        description=(
            "Full content of the target file (MODIFY) or None (CREATE). "
            "For MODIFY — the editing file context expanded from MinimizedContext."
        )
    )
    gatekeeper_feedback: Optional[str] = Field(
        None, 
        description=(
            "Feedback from the previous Gatekeeper iteration (review_comments). "
            "Present only during a retry after rejection."
        )
    )
    retry_attempt: int = Field(
        default=0, ge=0, 
        description="Current attempt number (0 = first). Helps LLM focus on corrections."
    )
```

**Justification**: Instead of building an ad-hoc string prompt, we serialize a structured object. Thus:
- Pydantic validates data **before** sending it to the API (fail-fast).
- The structure is deterministic and testable.
- We retain the full input object in the Execution Trace Log (audit).

### 2.3 New Model: `CoderTaskResult` (Optional Orchestrator Wrapper)

```python
class CoderTaskResult(BaseModel):
    """
    Coder Agent's work result wrapped with process metadata
    used by the Orchestrator to manage the loop.
    """
    coding_result: CodingAgentResult = Field(
        ..., description="Raw result from Pydantic AI (file_path + file_content)."
    )
    formatter_applied: bool = Field(
        default=False, description="Whether OEM managed to apply formatter (Black/Prettier)."
    )
    formatted_file_content: Optional[str] = Field(
        None, description="File content AFTER processing by formatter (if applied)."
    )
```

---

## 3. Agent Logic and Data Flow

### 3.1 Lifecycle of a Single Invocation

```
Orchestrator                    Coder Agent Module                OpenRouterLLMService
    │                                  │                                │
    │  1. Builds CoderAgentInput       │                                │
    │─────────────────────────────────>│                                │
    │                                  │  2. Serializes to JSON         │
    │                                  │  3. Assembles system_message   │
    │                                  │  4. Invokes LLM                │
    │                                  │───────────────────────────────>│
    │                                  │                                │
    │                                  │  5. Returns CodingAgentResult  │
    │                                  │<───────────────────────────────│
    │                                  │                                │
    │  6. Returns validated result     │                                │
    │<─────────────────────────────────│                                │
    │                                  │                                │
    │  7. Passes to OEM                │                                │
    │     (write + formatter)          │                                │
    │                                  │                                │
    │  8. Passes to Gatekeeper         │                                │
    │     (tests + review)             │                                │
```

### 3.2 Main Class: `CodingAgentService`

File: `src/agents/coder.py`

```python
from pydantic_ai import Agent
from src.models import (
    CodingAgentResult, CoderAgentInput, LLMConfig, ExecutionTraceLogStatus
)
from src.services.openrouter_service import OpenRouterLLMService
from src.agents.prompts.coder_prompts import CODER_SYSTEM_PROMPT

class CodingAgentService:
    """
    Encapsulates the coding sub-agent invocation logic.
    Does not manage the retry loop — that is the Orchestrator's responsibility.
    """

    def __init__(self, llm_service: OpenRouterLLMService):
        self._llm_service = llm_service

    async def generate_code(self, agent_input: CoderAgentInput) -> CodingAgentResult:
        """
        Single, atomic invocation of the Coder Agent.
        
        Args:
            agent_input: Validated input payload (CoderAgentInput).
            
        Returns:
            CodingAgentResult — strict-schema result with file_path and file_content.
            
        Raises:
            pydantic.ValidationError: Format hallucination in response.
            openai.APIError: Network errors (handled upstream by HTTP retries).
        """
        user_message = agent_input.model_dump_json()

        result = await self._llm_service.generate_structured_response(
            user_message=user_message,
            schema_cls=CodingAgentResult,
            system_message=CODER_SYSTEM_PROMPT,
        )
        
        # Consistency validation: file path in result MUST match the directive
        if result.file_path != agent_input.file_action.file_path:
            raise ValueError(
                f"Coder Agent returned file_path='{result.file_path}', "
                f"expected '{agent_input.file_action.file_path}'. "
                "Potential path hallucination."
            )

        return result
```

### 3.3 Coder→Gatekeeper Loop (managed by Orchestrator)

Retry logic resides **outside** Coder Agent — in the Orchestrator:

```python
# Pseudocode of Orchestrator logic (src/agents/orchestrator.py)
async def _execute_file_action(
    self,
    file_action: FileAction,
    task: TaskRequest,
    file_content: Optional[str],
    trace_log: ExecutionTraceLog,
    config: LLMConfig,
) -> CoderTaskResult:
    """
    Executes a full Coder→OEM→Gatekeeper cycle with retries.
    """
    gatekeeper_feedback: Optional[str] = None
    
    for attempt in range(config.task_budget_retries):
        # 1. Prepare Coder input
        coder_input = CoderAgentInput(
            task_context=task,
            file_action=file_action,
            current_file_content=file_content,
            gatekeeper_feedback=gatekeeper_feedback,
            retry_attempt=attempt,
        )
        
        trace_log.trace_events_log.append(
            f"[CODER] Attempt {attempt+1}/{config.task_budget_retries} "
            f"for {file_action.file_path} ({file_action.action_type.value})"
        )
        
        # 2. Invoke Coder Agent
        coding_result = await self._coder_service.generate_code(coder_input)
        
        # 3. Write to disk + formatter (OEM) — returns WriteAndFormatResult
        format_result = await self._oem.write_and_format(
            file_path=coding_result.file_path,
            content=coding_result.file_content,
        )
        
        # 4. Run tests (OEM)
        test_result = await self._oem.run_tests()
        
        # 5. Invoke Gatekeeper
        diff_content = await self._git_manager.get_diff()
        gatekeeper_input = GatekeeperInput(
            task_context=task,
            file_action=file_action,
            produced_code=coding_result,
            original_file_content=file_content,
            test_execution_result=test_result,
            formatter_output=format_result.formatter_result,
            diff_content=diff_content,
            attempt_number=attempt + 1,
            max_attempts=self._llm_config.task_budget_retries,
        )
        gatekeeper_review = await self._gatekeeper_service.review(gatekeeper_input)
        
        if gatekeeper_review.is_approved:
            trace_log.trace_events_log.append(
                f"[GATEKEEPER] APPROVED: {gatekeeper_review.review_comments}"
            )
            return CoderTaskResult(
                coding_result=coding_result,
                formatter_applied=True,
                formatted_file_content=format_result.formatted_content,
            )
        
        # Rejection — supply feedback for next iteration
        gatekeeper_feedback = gatekeeper_review.review_comments
        trace_log.retries_used += 1
        trace_log.trace_events_log.append(
            f"[GATEKEEPER] REJECTED (attempt {attempt+1}): {gatekeeper_feedback}"
        )
    
    # Budget exhausted — Fail-Safe
    trace_log.final_status = ExecutionTraceLogStatus.FAIL_SAFE_TRIGGERED
    trace_log.trace_events_log.append(
        f"[FAIL-SAFE] Budget exhausted after {config.task_budget_retries} attempts "
        f"for {file_action.file_path}. Terminating loop."
    )
    raise BudgetExhaustedError(
        f"Task budget ({config.task_budget_retries} retries) exhausted for "
        f"{file_action.file_path}. Last feedback: {gatekeeper_feedback}"
    )
```

### 3.4 Multi-file Iteration Strategy

The Orchestrator iterates over `OrchestratorEvaluation.execution_plan` (list of `FileAction`) **sequentially**, file by file. Each file has its own Coder→Gatekeeper cycle with a full retry budget. Rationale:
- Sequential processing allows saving intermediate results (one file fixed = it's on disk).
- If the budget exhausts on file N, files 1..N-1 remain correctly saved on the branch.
- The Orchestrator logs progress into `ExecutionTraceLog`.

---

## 4. Prompt and Context Management

### 4.1 Coder Agent System Prompt (`CODER_SYSTEM_PROMPT`)

File: `src/agents/prompts/coder_prompts.py`

```python
CODER_SYSTEM_PROMPT = """You are a precise coding sub-agent of the "fixy" system. 
Your SOLE task is to generate the complete, ready-to-write file content.

## ABSOLUTE RULES:
1. You MUST return EXCLUSIVELY the full, complete file content — not a fragment, not a diff, not a patch.
2. The `file_path` field MUST exactly match the path from the `file_action.file_path` directive.
3. DO NOT add comments like "// rest of code unchanged" — insert the ENTIRE code of the file.
4. DO NOT generate code reading environment variables (os.environ, process.env) or importing secret keys.
5. DO NOT modify logic in file sections that are not described in `file_action.description`.
6. If `file_action.action_type` is CREATE — create the file from scratch as described.
7. If `file_action.action_type` is DELETE — return `file_content` as an empty string "".

## INPUT CONTEXT:
- `task_context`: The overriding goal (problem to solve and expected result).
- `file_action`: Directive WHAT to do and WHERE.
- `current_file_content`: Current file content (for MODIFY) — keep all unchanged parts.
- `gatekeeper_feedback`: If present, means the previous attempt was rejected. 
  FOCUS on fixing the described issues.

## CODE QUALITY:
- Write clean, idiomatic code in the target file's language.
- Maintain existing naming conventions and code style from `current_file_content`.
- Add type hints (Python) or types (TypeScript/Go) everywhere.
- DO NOT add superfluous imports or dependencies.
"""
```

### 4.2 Context Reduction Strategy

The Coder Agent receives context **after** the AST minimization process:

| Stage | Responsible Component | What Happens |
|---|---|---|
| 1. Entire source file (e.g., 3000 lines) | AST Context Minimizer | Reduces to signatures (class headers, functions) ≈ 300 lines |
| 2. Orchestrator identifies editing zone | Orchestrator | Based on `FileAction.description`, identifies which functions/classes need full expansion |
| 3. Hybrid context | Orchestrator → Coder | Signatures + **full code** only in the editing zone |
| 4. Serialization to JSON | `CoderAgentInput.model_dump_json()` | Deterministic, validatable message to LLM |

### 4.3 Building `current_file_content` for MODIFY

```python
async def build_coder_file_context(
    file_path: str,
    file_action: FileAction,
    minimized_context: MinimizedContext,
    full_file_content: str,
) -> str:
    """
    For MODIFY operations, builds a hybrid context:
    - AST signatures for unchanged code (token saving).
    - Full content in the editing zone (modification precision).
    
    For files < 500 lines, returns full content (token cost acceptable).
    """
    line_count = full_file_content.count('\n')
    
    if line_count < 500:
        # Small file — full content, no "lost in the middle" risk
        return full_file_content
    
    # Large file — hybrid strategy
    # (implementation delegated to AST Context Minimizer with expand_zone flag)
    return minimized_context.minimized_content
```

### 4.4 Handling Retry with Gatekeeper Feedback

On retry (`attempt > 0`), the context prompt is **augmented** with feedback:

```python
# Within CoderAgentInput, the gatekeeper_feedback field is populated:
CoderAgentInput(
    task_context=task,
    file_action=file_action,
    current_file_content=ORIGINAL_file_content,  # always original, not previous attempt!
    gatekeeper_feedback="Test test_calculate_total FAILED: AssertionError...",
    retry_attempt=1,
)
```

**IMPORTANT**: `current_file_content` always contains the **original** file (from before any Coder modifications). Thus, the agent does not build upon its own mistakes from the previous iteration — it always starts from a clean state with added feedback.

---

## 5. Security and Isolation Considerations

### 5.1 API Key Isolation

```
┌─────────────────────────────────────────────────┐
│ Orchestrator (Python runtime)                   │
│  ├── OpenRouterLLMService                       │
│  │    └── OPENROUTER_API_KEY (from .env.agent)  │  ← Key lives EXCLUSIVELY here
│  ├── CodingAgentService                         │
│  │    └── (no access to keys)                   │  ← Consumes LLMService via interface
│  └── OfflineExecutionManager                    │
│       └── env = {} (clean sandbox)              │  ← subprocess with severed variables
└─────────────────────────────────────────────────┘
```

- Coder Agent **does not** receive API keys in the prompt or through any other channel.
- Generated code is executed by the OEM in a **sanitized** environment (`env` cleared, loaded from `.env.agent` without Orchestrator's API keys).
- System prompt explicitly prohibits generating code that reads `os.environ` or `process.env`.

### 5.2 Protection against Prompt Injection

| Attack Vector | Mitigation |
|---|---|
| Malicious code in `current_file_content` attempting to hijack agent instructions | `result_type=CodingAgentResult` (strict schema) — even if the agent "listens" to injected instructions, the output MUST fit into two fields: `file_path` (str) and `file_content` (str). |
| Injection in `TaskRequest.problem_definition` | Pydantic validates input structure BEFORE sending — no fields "open" to arbitrary commands. System Prompt has higher priority than User Message. |
| Generated code attempting to read keys | OEM runs tests with `env={}` (clean context). Even if code contains `os.environ.get("OPENROUTER_API_KEY")`, it will return `None`. |

### 5.3 File Paths Validation (Path Traversal Guard)

```python
def validate_file_path(file_path: str, project_root: str) -> str:
    """
    Checks if the file path sits within the project directory.
    Protects against path traversal (../../etc/passwd).
    """
    resolved = Path(project_root, file_path).resolve()
    project_resolved = Path(project_root).resolve()
    
    if not str(resolved).startswith(str(project_resolved)):
        raise SecurityError(
            f"Path traversal detected: '{file_path}' resolves outside project root."
        )
    
    return str(resolved)
```

This validation is invoked **twice**:
1. On input: upon deserializing `FileAction.file_path` from the Orchestrator.
2. On output: upon receiving `CodingAgentResult.file_path` from Coder (defense against path hallucination).

---

## 6. Error Handling and Fail-Safe

### 6.1 Coder Agent Error Hierarchy

```
CodingAgentService.generate_code()
    │
    ├── [1] pydantic.ValidationError (format hallucination)
    │       → Orchestrator: retry within task_budget_retries
    │       → Trace: "[CODER] ValidationError: ..."
    │
    ├── [2] ValueError (file_path mismatch)
    │       → Orchestrator: retry within task_budget_retries
    │       → Trace: "[CODER] Path mismatch: ..."
    │
    ├── [3] openai.APIError / httpx.TimeoutException (network)
    │       → Handled by tenacity.retry in OpenRouterLLMService
    │       → Limit: ExecutionConfig.http_max_retries (default 3)
    │       → DOES NOT consume task_budget_retries
    │
    └── [4] BudgetExhaustedError (task_budget_retries == 0)
            → Orchestrator: FAIL_SAFE_TRIGGERED
            → Branch remains with last attempt for manual review
            → Trace: "[FAIL-SAFE] Budget exhausted..."
```

### 6.2 Retry Counters Separation

```
┌─────────────────────────────────────────────────────────┐
│                    task_budget_retries = 3              │
│  (Coder→Gatekeeper loop: business retries)              │
│                                                         │
│  Consumed EXCLUSIVELY when:                             │
│  • GatekeeperReview.is_approved == False                │
│  • pydantic.ValidationError when parsing CodingAgent    │
│  • ValueError (file path mismatch)                      │
│                                                         │
│  NOT consumed by:                                       │
│  • HTTP timeouts / 429 (own limit http_max_retries)     │
│  • OEM subprocess timeouts (kill-switch 20s, own limit) │
└─────────────────────────────────────────────────────────┘
```

> **Retry strategy on `ValidationError`**: Every `ValidationError` (both from Coder and Gatekeeper) consumes one iteration of `task_budget_retries` and restarts the **full** Coder→OEM→Gatekeeper cycle. Rationale: calling the same sub-agent again with identical input is unlikely to resolve a format hallucination — fresh input (from Coder) gives Gatekeeper a chance for a different response.

### 6.3 Logging to Execution Trace Log

Every Coder invocation generates entries in `ExecutionTraceLog.trace_events_log`:

```python
# Logging patterns:
"[CODER] Attempt 1/3 for src/services/api.py (MODIFY)"
"[CODER] LLM response received. file_path='src/services/api.py', content_length=2847"
"[OEM] Formatter 'black' applied to src/services/api.py"
"[OEM] Tests executed: exit_code=0, duration=3.2s"
"[GATEKEEPER] APPROVED: Code correct, tests passing."
# or in case of rejection:
"[GATEKEEPER] REJECTED (attempt 1): Test test_foo FAILED — missing None handling."
"[CODER] Attempt 2/3 for src/services/api.py (MODIFY) — retry with feedback"
# or in case of budget exhaustion:
"[FAIL-SAFE] Budget exhausted after 3 attempts for src/services/api.py."
```

### 6.4 Handling DELETE Actions

For `ActionType.DELETE`, logic is deterministic (no LLM invocation required):

```python
async def handle_delete_action(
    file_action: FileAction,
    trace_log: ExecutionTraceLog,
) -> CodingAgentResult:
    """
    DELETE does not require LLM — Orchestrator produces result itself.
    File is deleted by OEM (os.remove in sandbox).
    """
    trace_log.trace_events_log.append(
        f"[CODER] DELETE action for {file_action.file_path} — no LLM call required."
    )
    return CodingAgentResult(
        file_path=file_action.file_path,
        file_content="",  # Empty content = deletion signal for OEM
    )
```

---

## 7. Implementation Steps

### Step 1: Extending Pydantic Models (`src/models.py`)

**File**: `src/models.py`

Adding new DTO models:
- `CoderAgentInput` — input payload (section 2.2).
- `CoderTaskResult` — result wrapper with process metadata (section 2.3).
- `BudgetExhaustedError` — dedicated exception (python Exception, not a Pydantic model, but in `src/exceptions.py` or directly in agents).

**Checks**:
- Model `CoderAgentInput` serializes correctly to JSON (`model_dump_json()`).
- Pydantic validation rejects input missing `task_context` or `file_action`.

---

### Step 2: Building System Prompts (`src/agents/prompts/coder_prompts.py`)

**File**: `src/agents/prompts/coder_prompts.py`

Creating the `CODER_SYSTEM_PROMPT` constant (section 4.1) with rules:
- Return the FULL file, not a fragment.
- `file_path` must match the directive.
- Prohibition of reading environment variables.
- Preserving existing code conventions.
- Focus on Gatekeeper feedback during retries.

**Checks**:
- Prompt contains no placeholders — is complete and deterministic.
- Prompt length stays within reasonable limits (< 500 tokens).

---

### Step 3: Implementing `CodingAgentService` (`src/agents/coder.py`)

**File**: `src/agents/coder.py`

Class with the `async generate_code(agent_input: CoderAgentInput) -> CodingAgentResult` method:
1. Serialization of `CoderAgentInput` to JSON.
2. Invocation of `OpenRouterLLMService.generate_structured_response` with `result_type=CodingAgentResult`.
3. Validation of `file_path` consistency (guard against path hallucination).
4. Return of the validated `CodingAgentResult`.

**Checks**:
- Unit test with `pydantic_ai.models.test.TestModel` simulating a correct response.
- Unit test for `ValueError` on file path mismatch.
- Unit test for `ValidationError` on response schema violation.

---

### Step 4: Implementing Path Validation (`src/utils/path_validator.py`)

**File**: `src/utils/path_validator.py`

Function `validate_file_path(file_path, project_root)` (section 5.3):
- Path resolution (`Path.resolve()`).
- Verification of project directory membership.
- Throwing `SecurityError` upon path traversal.

**Checks**:
- Test: `../../etc/passwd` → `SecurityError`.
- Test: `src/main.py` → correct absolute path.
- Test: Path with a symlink resolving outside project → `SecurityError`.

---

### Step 5: Building Context Helper (`src/agents/context_builder.py`)

**File**: `src/agents/context_builder.py`

Function `build_coder_file_context()` (section 4.3):
- For files < 500 lines: full content.
- For files > 500 lines: AST signatures + expanded editing zone.
- Determines whether the file is MODIFY (content needed) or CREATE (no content).

**Checks**:
- Test with 100-line file → full content.
- Test with 1000-line file → reduced content with preserved editing zone.
- Test with CREATE action → `current_file_content=None`.

---

### Step 6: Plugging into Orchestrator (Coder→Gatekeeper Loop Integration)

**File**: `src/agents/orchestrator.py` (modification)

Adding the `_execute_file_action()` method (section 3.3):
1. Iteration across `task_budget_retries` budget.
2. Assembly of `CoderAgentInput` with optional feedback.
3. Invocation of `CodingAgentService.generate_code()`.
4. Passing result to OEM (`write_and_format`).
5. Running tests (`run_tests`).
6. Invoking Gatekeeper.
7. Handling approve/reject/fail-safe.
8. Logging to `ExecutionTraceLog`.

**Checks**:
- Integration test: Coder→OEM→Gatekeeper (with service mocks).
- Fail-safe test: 3 rejections → `BudgetExhaustedError` + `FAIL_SAFE_TRIGGERED`.
- Success from first attempt test → 0 retries.

---

### Step 7: Handling DELETE Actions (Fast-path without LLM)

**File**: `src/agents/coder.py` (extension)

Method `handle_delete_action()` (section 6.4):
- Deterministic path — no LLM invocation.
- Returns empty `CodingAgentResult`.
- OEM deletes file from disk.

**Checks**:
- Test: DELETE → no invocation of `generate_structured_response`.
- Test: CodingAgentResult.file_content == "".

---

### Step 8: Unit and Integration Tests

**File**: `tests/test_coder_agent.py`

1. **Test with `TestModel`** (Pydantic AI): Simulation of correct model response under `CodingAgentResult`.
2. **Path hallucination test**: Model returns `file_path != expected` → `ValueError`.
3. **Format hallucination test**: Model returns invalid JSON → `ValidationError`.
4. **Retry with feedback test**: Verifying that `gatekeeper_feedback` is correctly passed.
5. **Budget test**: 3 rejections → `BudgetExhaustedError`.
6. **Sequential file processing test**: 2 `FileAction`s → 2 full cycles, independent budgets.
7. **Security test**: Path traversal in `CodingAgentResult.file_path` → `SecurityError`.

---

### Step 9: Documentation of Execution Trace Log

**File**: `src/agents/coder.py` + `src/agents/orchestrator.py`

Ensuring that every step in Coder's lifecycle generates an entry in `trace_events_log` conformant to the audit format:
- `[CODER] Attempt X/Y for <file> (<action_type>)`
- `[CODER] LLM response: content_length=N`
- `[CODER] Validation passed / failed: <reason>`
- `[OEM] Formatter applied / Tests executed`
- `[GATEKEEPER] APPROVED / REJECTED`
- `[FAIL-SAFE] Budget exhausted`

---

## File Project Summary

```
src/
├── models.py                          # + CoderAgentInput, CoderTaskResult
├── exceptions.py                      # + BudgetExhaustedError, SecurityError (NEW)
├── agents/
│   ├── __init__.py
│   ├── coder.py                       # CodingAgentService (NEW)
│   ├── orchestrator.py                # + _execute_file_action() (MODIFY)
│   └── prompts/
│       ├── __init__.py
│       └── coder_prompts.py           # CODER_SYSTEM_PROMPT (NEW)
├── utils/
│   ├── __init__.py
│   └── path_validator.py              # validate_file_path() (NEW)
├── services/
│   ├── openrouter_service.py          # (no changes — consumed)
│   └── execution.py                   # (OEM — no changes, consumed)
tests/
├── test_coder_agent.py                # Unit + integration tests (NEW)
```

