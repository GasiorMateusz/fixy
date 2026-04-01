import os
from typing import AsyncGenerator, Optional, Type, TypeVar, Any

import dotenv
import tenacity
from pydantic import BaseModel, ValidationError
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.models.openai import OpenAIModel
from openai import AsyncOpenAI, APIConnectionError, RateLimitError, APITimeoutError
import httpx

from src.models import LLMConfig, ExecutionConfig
from src.services.llm_interface import LLMServiceInterface

T = TypeVar("T", bound=BaseModel)


class OpenRouterLLMService(LLMServiceInterface):
    """
    Główna klasa integracyjna wykorzystująca framework Pydantic AI do łączenia się
    ze środowiskiem OpenRouter. Wspiera bezpieczeństwo i determinizm odpowiedzi
    wymuszając Structured Outputs dla obiektów Pydantic.
    """

    def __init__(
        self, 
        config: Optional[LLMConfig] = None,
        exec_config: Optional[ExecutionConfig] = None,
        api_key: Optional[str] = None,
        site_url: Optional[str] = None,
        site_name: Optional[str] = None
    ) -> None:
        # 1. Konfiguracja domyślna z modeli wejściowych
        self.config = config or LLMConfig()
        self.exec_config = exec_config or ExecutionConfig()

        # 2. Ładowanie zmiennych z ukrytego .env.agent. Zabezpieczenie izolacji kluczy.
        dotenv.load_dotenv(dotenv_path=self.exec_config.env_file_path)
        
        # 3. Weryfikacja pobranego klucza - zabezpieczenie "Błędy Autoryzacyjne"
        resolved_api_key = api_key or os.getenv("OPENROUTER_API_KEY")
        if not resolved_api_key:
            raise ValueError(
                f"Brak klucza API (OPENROUTER_API_KEY). "
                f"Upewnij się, że .env jest przypięty m.in do: {self.exec_config.env_file_path}"
            )

        resolved_site_url = site_url or os.getenv("OPENROUTER_SITE_URL", "https://fixy-agent.local")
        resolved_site_name = site_name or os.getenv("OPENROUTER_SITE_NAME", "FixyAgent")

        # 4. Asynchroniczny klient HTTP z dedykowanymi nagłówkami dla OpenRouter
        headers = {
            "HTTP-Referer": resolved_site_url,
            "X-Title": resolved_site_name,
        }

        self._openai_client = AsyncOpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=resolved_api_key,
            default_headers=headers
        )

        # 5. Inicjalizacja instancji head dla pod-modelu docelowego we frameworku Pydantic AI
        self.model = OpenAIModel(
            model_name=self.config.default_model, 
            openai_client=self._openai_client
        )

    async def generate_structured_response(
        self, 
        user_message: str, 
        schema_cls: Type[T], 
        system_message: Optional[str] = None, 
        **kwargs: Any
    ) -> T:
        """
        Zmusza LLM do wygenerowania twardego obiektu klasy schema_cls zapobiegając halucynacjom 
        na poziomie definicji schem. 
        """
        agent = Agent(
            model=self.model,
            result_type=schema_cls,
            system_prompt=system_message or "Jesteś rygorystycznym agentem ewaluacyjnym, odpowiadającym wyłącznie poprawnym JSONem."
        )

        model_settings = {
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens
        }

        @tenacity.retry(
            stop=tenacity.stop_after_attempt(self.exec_config.http_max_retries),
            wait=tenacity.wait_exponential(multiplier=1, min=2, max=10),
            retry=tenacity.retry_if_exception_type((APIConnectionError, RateLimitError, APITimeoutError, httpx.RequestError)),
            reraise=True
        )
        async def _run_agent_with_retry():
            return await agent.run(user_message, model_settings=model_settings)

        try:
            response = await _run_agent_with_retry()
            return response.data
        except (UnexpectedModelBehavior, ValidationError) as e:
            # Właściwa odpowiedź z iniekcją lub ułomnością formatowania (niezrozumienia schema_cls)
            # Biznes powinien przechwycić RuntimeError i dopisać retry do ExecutionTraceLog.
            raise RuntimeError(f"Błąd walidacji struktur generowanych od LLM: {str(e)}") from e
        except tenacity.RetryError as e:
             raise ConnectionError(f"Wyczerpano limit HTTP ({self.exec_config.http_max_retries} prób) wywołań. FAIL_SAFE_TRIGGERED.") from e
        except Exception as e:
            raise ConnectionError(f"Krytyczny błąd sieci/API dla modelu w toku pętli: {str(e)}") from e

    async def stream_chat(
        self, 
        user_message: str, 
        system_message: Optional[str] = None, 
        **kwargs: Any
    ) -> AsyncGenerator[str, None]:
        """
        Strumieniuje znaki odpowiedzi celem czytelnego drukowania zdarzeń w CLI dla widza.
        """
        agent = Agent(
            model=self.model,
            system_prompt=system_message or "Jesteś pomocnym i inteligentnym agentem."
        )

        model_settings = {
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens
        }

        @tenacity.retry(
            stop=tenacity.stop_after_attempt(self.exec_config.http_max_retries),
            wait=tenacity.wait_exponential(multiplier=1, min=2, max=10),
            retry=tenacity.retry_if_exception_type((APIConnectionError, RateLimitError, APITimeoutError, httpx.RequestError)),
            reraise=True
        )
        async def _init_stream():
            return agent.run_stream(user_message, model_settings=model_settings)

        try:
            stream_context = await _init_stream()
            async with stream_context as result:
                async for chunk in result.stream():
                    yield chunk
        except tenacity.RetryError as e:
             raise ConnectionError("Wyczerpano limit połączeń podczas startu strumienia. Trigger: FAIL_SAFE_TRIGGERED.") from e
        except Exception as e:
            raise ConnectionError(f"Wystąpił błąd w strumieniowaniu odpowiedzi psujący politykę ubezpieczeń: {str(e)}") from e

    def set_model(self, model_name: str) -> None:
        """
        Zmienia w locie obsługiwany model np. między etapami (orchestator -> gakepeeper).
        """
        self.config.default_model = model_name
        self.model = OpenAIModel(
            model_name=self.config.default_model, 
            openai_client=self._openai_client
        )
