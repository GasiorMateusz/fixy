from abc import ABC, abstractmethod
from typing import AsyncGenerator, Optional, Type, TypeVar, Any
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

class LLMServiceInterface(ABC):
    """
    Polymorphic interface for LLM model access.
    Enforces a structured (Pydantic-AI) and streamed communication contract.
    """

    @abstractmethod
    async def generate_structured_response(
        self, 
        user_message: str, 
        schema_cls: Type[T], 
        system_message: Optional[str] = None, 
        **kwargs: Any
    ) -> T:
        """
        Generates a validated, structured model response.
        
        :param user_message: User message / command.
        :param schema_cls: Expected Pydantic BaseModel class (e.g. GatekeeperReview) on output.
        :param system_message: Optional system prompt defining the agent's role/context.
        :param kwargs: Optional additional parameters.
        :return: Object of type schema_cls verified by Pydantic.
        """
        pass

    @abstractmethod
    async def stream_chat(
        self, 
        user_message: str, 
        system_message: Optional[str] = None, 
        **kwargs: Any
    ) -> AsyncGenerator[str, None]:
        """
        Returns a generator streaming text chunks from the model.
        
        :param user_message: User message.
        :param system_message: Optional system context.
        :param kwargs: Additional arguments.
        """
        pass

    @abstractmethod
    def set_model(self, model_name: str) -> None:
        """
        Changes the model used for future calls.
        
        :param model_name: New model identifier (e.g. from OrchestratorConfig).
        """
        pass
