from pydantic import ValidationError
from src.models import (
    CodingAgentResult,
    CoderAgentInput,
    ExecutionTraceLog,
    FileAction,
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
            ValueError: If file path output mismatches directive.
            Exception: Network errors (handled upstream by HTTP retries).
        """
        user_message_str = agent_input.model_dump_json(exclude_none=True)

        result = await self._llm_service.generate_structured_response(
            user_message=user_message_str,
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

    async def handle_delete_action(
        self,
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
