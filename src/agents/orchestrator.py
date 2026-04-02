from typing import Optional
from src.models import (
    FileAction, TaskRequest, ExecutionTraceLog, LLMConfig, CoderTaskResult,
    CoderAgentInput, ExecutionTraceLogStatus, GatekeeperInput, GatekeeperReview
)
from src.exceptions import BudgetExhaustedError
from src.agents.coder import CodingAgentService

class OrchestratorService:
    """
    Main Orchestrator responsible for reasoning loop tracking and dispatching.
    """
    def __init__(
        self,
        coder_service: CodingAgentService,
        oem, # OfflineExecutionManager
        git_manager,
        gatekeeper_service
    ):
        self._coder_service = coder_service
        self._oem = oem
        self._git_manager = git_manager
        self._gatekeeper_service = gatekeeper_service
        self._llm_config = LLMConfig()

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
                formatter_output=format_result.formatter_result if format_result else None,
                diff_content=diff_content,
                attempt_number=attempt + 1,
                max_attempts=config.task_budget_retries,
            )
            gatekeeper_review = await self._gatekeeper_service.review(gatekeeper_input)
            
            if gatekeeper_review.is_approved:
                trace_log.trace_events_log.append(
                    f"[GATEKEEPER] APPROVED: {gatekeeper_review.review_comments}"
                )
                return CoderTaskResult(
                    coding_result=coding_result,
                    formatter_applied=True if format_result else False,
                    formatted_file_content=format_result.formatted_content if format_result else None,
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
