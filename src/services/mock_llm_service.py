from typing import AsyncGenerator, Optional, Type, TypeVar, Any
from pydantic import BaseModel

from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel

from src.models import LLMConfig
from src.services.llm_interface import LLMServiceInterface

T = TypeVar("T", bound=BaseModel)

class MockLLMService(LLMServiceInterface):
    """
    Mockowana implementacja LLM Service wykorzystująca TestModel z biblioteki Pydantic AI.
    Służy do testów jednostkowych i bezpiecznych sprawdzianów pętli agentów (Dry-Run).
    Zabezpiecza przed wykonaniem fizycznych płatnych strzałów po sieci.
    """

    def __init__(
        self, 
        config: Optional[LLMConfig] = None, 
        custom_result: Any = None
    ) -> None:
        self.config = config or LLMConfig()
        
        # TestModel symuluje odpowiedzi LLM, można wstrzykiwać specyficzne zachowania,
        # jednak dla mocnej zależności typu z result_type użyjemy ręcznego bypassu
        self.model = TestModel()
        self.custom_result = custom_result

    async def generate_structured_response(
        self, 
        user_message: str, 
        schema_cls: Type[T], 
        system_message: Optional[str] = None, 
        **kwargs: Any
    ) -> T:
        """
        Zwraca odpowiedź bez udziału zewnętrznej sieci. Jeśli ustawiono custom_result, 
        od razu go serwuje. Jeśli nie, puszcza przez TestModel frameworku z pydantic_ai
        żeby zweryfikować generacje pustego schematu.
        """
        
        if self.custom_result and isinstance(self.custom_result, schema_cls):
            # Ręczne odcięcie dla kontrolowanego powoływania ustrukturyzowanych mocków
            return self.custom_result

        agent = Agent(
            model=self.model,
            result_type=schema_cls,
            system_prompt=system_message or "Mock System"
        )
        
        # Model z pydantic_ai (TestModel) domyślnie zwróci przykładowo uzupełniony 
        # obiekt (puste stringi, liczby 0, itp) bazując na polu result_type=schema_cls
        response = await agent.run(user_message)
        return response.data

    async def stream_chat(
        self, 
        user_message: str, 
        system_message: Optional[str] = None, 
        **kwargs: Any
    ) -> AsyncGenerator[str, None]:
        """
        Mockowane strumieniowanie bez sieci do testu interfejsu (UX/CLI).
        """
        chunks = ["MOCK: To ", "jest ", "potwierdzona ", "zmockowana ", "odpowiedź."]
        for chunk in chunks:
            yield chunk

    def set_model(self, model_name: str) -> None:
        """Aktualizacja nazwy w konfiguracji mocka (neutralne operacyjnie)."""
        self.config.default_model = model_name
