from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, ConfigDict


class LLMConfig(BaseModel):
    """
    Model describing the deployment configuration of the LLM Service.
    Defines loop budget parameters, temperature, and default naming for providers (OpenRouter/Gemini).
    The 'task_budget_retries' field counts ONLY the Coder→Gatekeeper loop iterations (business retries).
    OEM timeouts and HTTP network retries have their own independent limits in ExecutionConfig.
    """
    model_config = ConfigDict(populate_by_name=True)

    default_model: str = Field(default="google/gemini-2.5-pro", description="Default API model identifier (Gemini via OpenRouter). Overridden by OrchestratorConfig per stage.")
    temperature: float = Field(default=0.2, ge=0.0, le=1.0, description="Low temperature minimizing creative hallucinations in code.")
    max_tokens: int = Field(default=4096, gt=0, description="Reported global limit of generated tokens protecting API fund.")
    task_budget_retries: int = Field(default=3, ge=1, description="Maximum budget for Coder→Gatekeeper loop retries (Fail-Safe limit). DOES NOT include OEM timeouts or network retries.")


class ExecutionConfig(BaseModel):
    """
    Configuration of operating parameters for Offline Execution Manager (OEM).
    Separated from LLMConfig — concerns only system command executions, not LLM calls.
    """
    model_config = ConfigDict(populate_by_name=True)

    subprocess_timeout_seconds: float = Field(default=20.0, gt=0, description="Hard timeout limit (kill-switch) for a single subprocess command in seconds.")
    env_file_path: str = Field(default=".env.agent", description="Path to the environment configuration file for the sandbox.")
    allowed_formatters: List[str] = Field(default=["black", "prettier"], description="List of allowed code formatters run by OEM.")
    http_max_retries: int = Field(default=3, ge=0, description="Maximum number of retries for HTTP calls to LLM provider (independent of task_budget_retries).")


class CommandExecutionResult(BaseModel):
    """
    Result of hermetic execution of a system command by OEM.
    Used as input to Gatekeeper validation and Subprocess trace tracking.
    """
    exit_code: int = Field(..., description="Process exit code (0 = success).")
    stdout: str = Field(default="", description="Process standard output.")
    stderr: str = Field(default="", description="Process standard error.")
    execution_time_seconds: float = Field(..., ge=0, description="Command execution time in seconds.")
    timeout_triggered: bool = Field(
        default=False,
        description="True if the Fail-Safe kill-switch interrupted the process after exceeding the time limit."
    )


class WriteAndFormatResult(BaseModel):
    """
    Result of a file write and format operation by OEM.
    Combines the formatted file content with the result of the formatter subprocess.
    Resolves the return type ambiguity of OEM.write_and_format().
    """
    formatted_content: str = Field(..., description="File content AFTER processing by a formatter (Black/Prettier).")
    formatter_result: CommandExecutionResult = Field(
        ..., description="Formatter subprocess execution result (exit_code, stdout, stderr)."
    )


class TaskRequest(BaseModel):
    """
    Model representing the parsed and structured request input from the Markdown file.
    Used by the main Orchestrator as input and core for execution in the architecture.
    """
    problem_definition: str = Field(..., description="Exact description of the defect entered by the user in the evaluation file.")
    proposed_solution: Optional[str] = Field(None, description="Developer suggestions for the remediation path.")
    expected_results: str = Field(..., description="Conditions that must be met to accept the bug tests and the task.")


class MinimizedContext(BaseModel):
    """
    Reduced target file AST context, produced by the Context Minimizer.
    Contains the truncated code version (e.g. only class/function signatures) saving LLM tokens.
    """
    file_path: str = Field(..., description="Path to the analyzed file.")
    original_lines: int = Field(..., gt=0, description="Original file lines count before minimization.")
    minimized_content: str = Field(..., description="AST truncated code (e.g. method and class headers only).")


class ActionType(str, Enum):
    """Decision type for a single file modification directing the repair agent action."""
    MODIFY = "MODIFY"
    CREATE = "CREATE"
    DELETE = "DELETE"


class FileAction(BaseModel):
    """
    Represents a detailed task for the coding agent, taking into account type, environment file path
    and an exact scope description avoiding hallucinations outside the context of this single file.
    """
    action_type: ActionType = Field(..., description="Nature of changes to be performed on this file (Modify, Create, Delete).")
    file_path: str = Field(..., description="Path to the target file (e.g., 'src/services/api.py').")
    description: str = Field(..., description="Specific description of what needs to be written/changed inside the file for the dispatched Sub-Agent.")


class OrchestratorEvaluation(BaseModel):
    """
    Strict schema Orchestrator's decision output in response to developer's input.
    Classifies the request or prompts an interaction to enforce Human-in-the-loop (Clarification).
    """
    is_actionable: bool = Field(..., description="Select True if the input provides sufficient precision to start environmental actions.")
    clarification_question: Optional[str] = Field(
        None, 
        description="If 'is_actionable' is False, place a concise, clear clarification question for the user in CLI here."
    )
    execution_plan: Optional[List[FileAction]] = Field(
        None, 
        description="When requirements are clear (True), provide the ready file processing set (non-invasive action for untouched scripts).",
        min_length=1
    )


class CodingAgentResult(BaseModel):
    """
    Unit code response output for the coding agent (in Strict Schema mode).
    Struct prevents "friendly LLM conversations", returning raw ready-to-deploy test block/file overwrite code.
    """
    file_path: str = Field(..., description="Target edit identifier cast to tie data with the saving environmental step.")
    file_content: str = Field(..., description="Total, complete file content or structured required code ready for flawless IO saving.")


class GatekeeperReview(BaseModel):
    """
    Result of Gatekeeper logic model deciding on aesthetics (Prettier/Black),
    test compilation correctness and holding back possible LLM hallucinations.
    """
    is_approved: bool = Field(..., description="Mark True only if the codebase actually successfully solves the Task and passes linters without crash risks.")
    review_comments: str = Field(..., description="Detailed description of errors collected for the sub_agent on objection return, or a note of success.")


class ExecutionTraceLogStatus(str, Enum):
    """State of a single invoked process or the end of the iterative loop."""
    PENDING = "PENDING"
    CLARIFICATION_NEEDED = "CLARIFICATION_NEEDED"
    PLAN_APPROVED = "PLAN_APPROVED"
    EXECUTING = "EXECUTING"
    GATEKEEPER_FAILED_RETRYING = "GATEKEEPER_FAILED_RETRYING"
    FAIL_SAFE_TRIGGERED = "FAIL_SAFE_TRIGGERED"
    SUCCESS = "SUCCESS"


class ExecutionTraceLog(BaseModel):
    """
    Final execution and event state log document enclosing the whole Execution Trace from the input file request, 
    through 'human in the loop' interaction, to the rejection stats and the locked branch offline save summary.
    """
    original_task: TaskRequest = Field(..., description="Copy of the original requested data payload to the agent.")
    plan: Optional[List[FileAction]] = Field(None, description="Intention list of steps overwritten after the Orchestrator.")
    retries_used: int = Field(default=0, description="Global aggregate count of Coder→Gatekeeper loop retries across ALL FileActions. May exceed task_budget_retries if the task modifies multiple files (each file has its own budget).")
    retries_per_file: Dict[str, int] = Field(default_factory=dict, description="Detailed breakdown of retries per file (key: file_path, value: retries). Enriches retries_used with granularity.")
    final_status: ExecutionTraceLogStatus = Field(default=ExecutionTraceLogStatus.PENDING, description="Globally recognized outcome for the saved on disk requested Git branch.")
    trace_events_log: List[str] = Field(default_factory=list, description="Consecutive, ordered execution trace log registry generated during the agent runtime.")


# ---------------------------------------------------------------------------
# Aggregating models and internal DTOs (cross-agent communication)
# ---------------------------------------------------------------------------


class OrchestratorInput(BaseModel):
    """
    Full initialization payload for the Orchestrator.
    Assembled by the CLI after parsing and context minimization.
    """
    task: TaskRequest = Field(
        ..., description="Parsed problem description from the Markdown file."
    )
    minimized_contexts: List[MinimizedContext] = Field(
        default_factory=list,
        description="List of truncated AST contexts for the target files."
    )
    target_files: List[str] = Field(
        default_factory=list,
        description="List of explicit file paths provided by the user (-targets)."
    )
    project_root: str = Field(
        ..., description="Absolute path to the project repository root."
    )
    task_id: str = Field(
        default="",
        description=(
            "Unique task identifier used for the branch name (fixy/task-<id>). "
            "Auto-generated by the Orchestrator if left empty."
        )
    )


class OrchestratorConfig(BaseModel):
    """Operational parameters specific to the Orchestrator module."""
    max_clarification_rounds: int = Field(
        default=3, ge=1,
        description="Limit on clarification rounds with the user."
    )
    planning_model: str = Field(
        default="google/gemini-2.5-pro",
        description="LLM model used for planning (analysis + execution_plan generation)."
    )
    gatekeeper_model: Optional[str] = Field(
        default="google/gemini-2.0-flash",
        description="Optional cheaper model for the Gatekeeper review. None = use default."
    )


class ClarificationExchange(BaseModel):
    """A single clarification exchange between the system and the user."""
    question: str = Field(..., description="Question generated by the Orchestrator.")
    user_answer: str = Field(..., description="User's response from the CLI.")


class CoderAgentInput(BaseModel):
    """
    Input payload assembled by the Orchestrator before invoking the Coder Agent.
    Serialized into JSON as `user_message` in generate_structured_response.
    """
    task_context: TaskRequest = Field(
        ...,
        description="Original problem description and expected results from the Markdown file."
    )
    file_action: FileAction = Field(
        ...,
        description="A single operational directive: action type, file path, and scope description."
    )
    current_file_content: Optional[str] = Field(
        None,
        description=(
            "Full target file content (MODIFY) or None (CREATE). "
            "For MODIFY — the expanded file context for editing based on MinimizedContext."
        )
    )
    gatekeeper_feedback: Optional[str] = Field(
        None,
        description=(
            "Feedback from the previous Gatekeeper iteration (review_comments). "
            "Present only on retries following rejection."
        )
    )
    retry_attempt: int = Field(
        default=0, ge=0,
        description="Current attempt counter (0 = first). Helps LLM to focus on rectifications."
    )


class CoderTaskResult(BaseModel):
    """
    The coding agent result wrapped in process metadata
    used by the Orchestrator to manage the loop.
    """
    coding_result: CodingAgentResult = Field(
        ..., description="Raw output from Pydantic AI (file_path + file_content)."
    )
    formatter_applied: bool = Field(
        default=False, description="Whether OEM managed to apply a formatter (Black/Prettier)."
    )
    formatted_file_content: Optional[str] = Field(
        None, description="File content AFTER formatter processing (if applied)."
    )


class GatekeeperInput(BaseModel):
    """
    Input payload assembled by the Orchestrator before invoking the Gatekeeper Agent.
    Serialized into JSON as `user_message` in generate_structured_response.
    Contains all data necessary to deliver the validation verdict.
    """
    task_context: TaskRequest = Field(
        ...,
        description="Original problem description and expected results — the anchor for judging the adequacy."
    )
    file_action: FileAction = Field(
        ...,
        description="Orchestrator directive: operation type, file path, scope description."
    )
    produced_code: CodingAgentResult = Field(
        ...,
        description="Coding Agent output — full target file content."
    )
    original_file_content: Optional[str] = Field(
        None,
        description=(
            "Original file content BEFORE Coder's modifications (on MODIFY). "
            "Allows the Gatekeeper to compare changes and detect invasive edits out of scope."
        )
    )
    test_execution_result: CommandExecutionResult = Field(
        ...,
        description="OEM test execution result (exit_code, stdout, stderr, timeout)."
    )
    formatter_output: Optional[CommandExecutionResult] = Field(
        None,
        description="Formatter execution result (Black/Prettier) — informing on aesthetic flaws."
    )
    diff_content: Optional[str] = Field(
        None,
        description="Clean diff between states before and after modifications (from Git Manager)."
    )
    attempt_number: int = Field(
        default=1, ge=1,
        description="Current attempt number (1-indexed). Informs LLM on the retry context."
    )
    max_attempts: int = Field(
        default=3, ge=1,
        description="Maximum attempts constraint — helps the LLM assess the critique's criticality."
    )


class ValidationPhase(str, Enum):
    """Gatekeeper deterministic validation phase ID."""
    TESTS = "TESTS"
    FORMATTER = "FORMATTER"
    SYNTAX_CHECK = "SYNTAX_CHECK"


class ValidationCheckResult(BaseModel):
    """
    Result of a single deterministic validation check (Gatekeeper Phase 1).
    Used internally by the GatekeeperService to decide 
    whether to invoke the expensive Phase 2 (LLM review) at all.
    """
    phase: ValidationPhase = Field(
        ..., description="ID of the phase that generated this result."
    )
    passed: bool = Field(
        ..., description="Whether the check passed successfully."
    )
    details: str = Field(
        default="", description="Detailed check result — traceback, stderr, message."
    )


class GitBranchConfig(BaseModel):
    """Result of GitManager.create_branch() operation. Consumed by the Orchestrator."""
    branch_name: str = Field(
        ..., description="Branch name (e.g., 'fixy/task-001')."
    )
    base_branch: str = Field(
        ..., description="Base branch (e.g., 'main'), used for git diff."
    )
    untracked_files: List[str] = Field(
        default_factory=list,
        description="List of newly created files (untracked) on the branch."
    )
