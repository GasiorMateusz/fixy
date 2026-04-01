from typing import Optional, Any

from src.models import LLMConfig, ExecutionConfig
from src.services.llm_interface import LLMServiceInterface
from src.services.openrouter_service import OpenRouterLLMService
from src.services.mock_llm_service import MockLLMService

def get_llm_service(
    mock_mode: bool = False,
    config: Optional[LLMConfig] = None,
    exec_config: Optional[ExecutionConfig] = None,
    mock_custom_result: Optional[Any] = None
) -> LLMServiceInterface:
    """
    Factory for dependency injection of the LLM Service.
    Separates the service instance creation and configuration loading (.env) 
    from the physical domain implementation of Orchestrator and CLI.
    
    :param mock_mode: Switch to a dedicated mocked offline implementation (Dry-Run, tests).
    :param config: Optional generation limits override (LLMConfig).
    :param exec_config: Optional runtime environment override (ExecutionConfig).
    :param mock_custom_result: Strictly required object to return in a mocked query.
    :return: Instance implementing the polymorphic LLMServiceInterface.
    """
    if mock_mode:
        return MockLLMService(
            config=config, 
            custom_result=mock_custom_result
        )
    
    # Instantiation of the physical service directed to a paid environment.
    return OpenRouterLLMService(
        config=config, 
        exec_config=exec_config
    )
