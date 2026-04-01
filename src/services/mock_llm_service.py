from typing import AsyncGenerator, Optional, Type, TypeVar, Any
from pydantic import BaseModel

from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel

from src.models import LLMConfig
from src.services.llm_interface import LLMServiceInterface

T = TypeVar("T", bound=BaseModel)

class MockLLMService(LLMServiceInterface):
    """
    Mocked LLM Service implementation using TestModel from the Pydantic AI library.
    Used for unit testing and safe agent loops execution (Dry-Run).
    Protects against physical paid network requests.
    """

    def __init__(
        self, 
        config: Optional[LLMConfig] = None, 
        custom_result: Any = None
    ) -> None:
        self.config = config or LLMConfig()
        
        # TestModel simulates LLM responses, custom behaviors can be injected,
        # but for strong type dependency with result_type we will use manual bypass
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
        Returns response without external network access. If custom_result is set, 
        serves it immediately. Otherwise, delegates to pydantic_ai's TestModel
        to verify generating an empty schema.
        """
        
        if self.custom_result and isinstance(self.custom_result, schema_cls):
            # Manual bypass for controlled initialization of structured mocks
            return self.custom_result

        agent = Agent(
            model=self.model,
            result_type=schema_cls,
            system_prompt=system_message or "Mock System"
        )
        
        # Model from pydantic_ai (TestModel) by default returns an example populated
        # object (empty strings, zeros, etc) based on the result_type=schema_cls field
        response = await agent.run(user_message)
        return response.data

    async def stream_chat(
        self, 
        user_message: str, 
        system_message: Optional[str] = None, 
        **kwargs: Any
    ) -> AsyncGenerator[str, None]:
        """
        Mocked streaming without network for interface testing (UX/CLI).
        """
        chunks = ["MOCK: This ", "is ", "a confirmed ", "mocked ", "response."]
        for chunk in chunks:
            yield chunk

    def set_model(self, model_name: str) -> None:
        """Updates the name in mock config (operationally neutral)."""
        self.config.default_model = model_name
