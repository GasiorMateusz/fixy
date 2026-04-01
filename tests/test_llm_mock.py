import pytest
from src.models import (
    TaskRequest, 
    ActionType, 
    FileAction, 
    OrchestratorEvaluation,
    ExecutionConfig
)
from src.services.llm_factory import get_llm_service


@pytest.mark.asyncio
async def test_mock_llm_service_returns_structured_data():
    """
    Test for Step 6: Simulating LLM Service operation via safe dry-runs
    forcing the return of correct structured types (Structured Outputs).
    """
    
    expected_response = OrchestratorEvaluation(
        is_actionable=True,
        execution_plan=[
            FileAction(
                action_type=ActionType.MODIFY,
                file_path="src/core.py",
                description="Fix critical error logic."
            )
        ]
    )
    
    # Instantiate service through injected factory
    service = get_llm_service(mock_mode=True, mock_custom_result=expected_response)
    
    # Mock generates a rigid cast
    response = await service.generate_structured_response(
        user_message="Find and describe bug from issue 552.",
        schema_cls=OrchestratorEvaluation
    )
    
    # Validate format correctness
    assert isinstance(response, OrchestratorEvaluation)
    assert response.is_actionable is True
    assert len(response.execution_plan) == 1
    assert response.execution_plan[0].file_path == "src/core.py"
    assert response.execution_plan[0].action_type == ActionType.MODIFY


@pytest.mark.asyncio
async def test_mock_llm_service_streams_successfully():
    """
    Confirmation of secure streaming of text chunks in the mocked world.
    """
    service = get_llm_service(mock_mode=True)
    chunks = []
    
    async for chunk in service.stream_chat(user_message="Say something."):
        chunks.append(chunk)

    assert len(chunks) == 5
    assert "".join(chunks) == "MOCK: This is a confirmed mocked response."

def test_llm_factory_initializes_production_router():
    """
    Proof that the factory without the mock clause will initialize OpenRouterLLMService, 
    however it expects .env with key, which throws ValueError if missing to meet FAIL_SAFE requirements.
    (We skip http hit - the startup layer is verified)
    """
    empty_exec_config = ExecutionConfig(env_file_path=".nie-ma-takiego.env")
    
    # Catches 'API key missing' due to auth protection (Fail-Safe), as the file doesn't exist or is empty
    with pytest.raises(ValueError, match="Brak klucza API"):
         get_llm_service(mock_mode=False, exec_config=empty_exec_config)
