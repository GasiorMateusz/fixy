from abc import ABC, abstractmethod
from typing import AsyncGenerator, Optional, Type, TypeVar, Any
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

class LLMServiceInterface(ABC):
    """
    Polimorficzny interfejs usługi dostępu do modelu LLM.
    Wymusza kontrakt komunikacji ustrukturyzowanej (Pydantic-AI) i strumieniowanej.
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
        Generuje walidowaną, ustrukturyzowaną odpowiedź modelu.
        
        :param user_message: Wiadomość użytkownika / polecenie.
        :param schema_cls: Klasa Pydantic BaseModel (np. GatekeeperReview) oczekiwana na wyjściu.
        :param system_message: Opcjonalny prompt systemowy definiujący rolę/kontekst agenta.
        :param kwargs: Opcjonalne dodatkowe parametry.
        :return: Zweryfikowany przez Pydantic obiekt typu schema_cls.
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
        Zwraca generator strumieniujący fragmenty tekstu z modelu.
        
        :param user_message: Wiadomość użytkownika.
        :param system_message: Opcjonalny kontekst systemowy.
        :param kwargs: Dodatkowe argumenty.
        """
        pass

    @abstractmethod
    def set_model(self, model_name: str) -> None:
        """
        Zmienia używany model dla przyszłych wywołań.
        
        :param model_name: Nowa nazwa identyfikatora modelu (np. z OrchestratorConfig).
        """
        pass
