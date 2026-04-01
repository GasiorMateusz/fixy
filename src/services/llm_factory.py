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
    Fabryka wstrzykująca zależność dla LLM Service.
    Oddziela tworzenie instancji usługi oraz ładowanie konfiguracji (.env) 
    od fizycznej implementacji domenowej Orkiestratora i CLI.
    
    :param mock_mode: Przełącznik na dedykowaną zmockowaną implementację offline (Dry-Run, testy).
    :param config: Opcjonalny nadpis limitów generacji (LLMConfig).
    :param exec_config: Opcjonalny nadpis środowiska uruchomieniowego (ExecutionConfig).
    :param mock_custom_result: Sztywno wymagany obiekt do zwrotu w mockowanym zapytaniu.
    :return: Instancja implementująca polimorficzny LLMServiceInterface.
    """
    if mock_mode:
        return MockLLMService(
            config=config, 
            custom_result=mock_custom_result
        )
    
    # Powołanie fizycznej usługi kierowanej w środowisko płatne.
    return OpenRouterLLMService(
        config=config, 
        exec_config=exec_config
    )
