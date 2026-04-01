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
    Test dla Kroku 6: Symulowanie działania LLM Service poprzez bezpieczne dry-runy
    wymuszające zwrócenie prawidłowych typów ustrukturyzowanych (Structured Outputs).
    """
    
    expected_response = OrchestratorEvaluation(
        is_actionable=True,
        execution_plan=[
            FileAction(
                action_type=ActionType.MODIFY,
                file_path="src/core.py",
                description="Poprawa logiki błędu krytycznego."
            )
        ]
    )
    
    # Powołujemy service poprzez wstrzykiwaną fabrykę
    service = get_llm_service(mock_mode=True, mock_custom_result=expected_response)
    
    # Mock generuje sztywny odlew
    response = await service.generate_structured_response(
        user_message="Znajdź i opisz bug z issue 552.",
        schema_cls=OrchestratorEvaluation
    )
    
    # Walidacja poprawności formatki
    assert isinstance(response, OrchestratorEvaluation)
    assert response.is_actionable is True
    assert len(response.execution_plan) == 1
    assert response.execution_plan[0].file_path == "src/core.py"
    assert response.execution_plan[0].action_type == ActionType.MODIFY


@pytest.mark.asyncio
async def test_mock_llm_service_streams_successfully():
    """
    Potwierdzenie bezpiecznego strumieniowania chunków tekstowych w mockowanym świecie.
    """
    service = get_llm_service(mock_mode=True)
    chunks = []
    
    async for chunk in service.stream_chat(user_message="Powiedz coś."):
        chunks.append(chunk)

    assert len(chunks) == 5
    assert "".join(chunks) == "MOCK: To jest potwierdzona zmockowana odpowiedź."

def test_llm_factory_initializes_production_router():
    """
    Dowód na to że fabryka bez użycia klauzuli mock zainicjalizuje OpenRouterLLMService, 
    jednakże oczekuje .env z kluczem, przez co łapiemy ValueError gdy go brak by spełnić uwarunkowania FAIL_SAFE.
    (Pomijamy uderzenie http - weryfikuje się warstwa startowa)
    """
    empty_exec_config = ExecutionConfig(env_file_path=".nie-ma-takiego.env")
    
    # Złapie 'Brak klucza API' z racji autoryzacyjnej ochrony (Fail-Safe), jako że plik nie istnieje lub jest czysty
    with pytest.raises(ValueError, match="Brak klucza API"):
         get_llm_service(mock_mode=False, exec_config=empty_exec_config)
