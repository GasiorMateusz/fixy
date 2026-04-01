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
    Main integration class using the Pydantic AI framework to connect with
    the OpenRouter environment. Supports response security and determinism
    by enforcing Structured Outputs for Pydantic objects.
    """

    def __init__(
        self, 
        config: Optional[LLMConfig] = None,
        exec_config: Optional[ExecutionConfig] = None,
        api_key: Optional[str] = None,
        site_url: Optional[str] = None,
        site_name: Optional[str] = None
    ) -> None:
        # 1. Default configuration from input models
        self.config = config or LLMConfig()
        self.exec_config = exec_config or ExecutionConfig()

        # 2. Load variables from hidden .env.agent. Protects key isolation.
        dotenv.load_dotenv(dotenv_path=self.exec_config.env_file_path)
        
        # 3. Verify fetched key - protection against "Authorization Errors"
        resolved_api_key = api_key or os.getenv("OPENROUTER_API_KEY")
        if not resolved_api_key:
            raise ValueError(
                f"Missing API key (OPENROUTER_API_KEY). "
                f"Ensure .env is pinned to eg: {self.exec_config.env_file_path}"
            )

        resolved_site_url = site_url or os.getenv("OPENROUTER_SITE_URL", "https://fixy-agent.local")
        resolved_site_name = site_name or os.getenv("OPENROUTER_SITE_NAME", "FixyAgent")

        # 4. Asynchronous HTTP client with dedicated headers for OpenRouter
        headers = {
            "HTTP-Referer": resolved_site_url,
            "X-Title": resolved_site_name,
        }

        self._openai_client = AsyncOpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=resolved_api_key,
            default_headers=headers
        )

        # 5. Initialize the head instance for the target sub-model in the Pydantic AI framework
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
        Forces the LLM to generate a hard object of class schema_cls preventing hallucinations 
        at the schema definition level. 
        """
        agent = Agent(
            model=self.model,
            result_type=schema_cls,
            system_prompt=system_message or "You are a strict evaluation agent, answering exclusively with valid JSON."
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
            # Valid response with injection or formatting failure (schema_cls misunderstanding)
            # Business should catch RuntimeError and append retry to ExecutionTraceLog.
            raise RuntimeError(f"Error validating structured generation from LLM: {str(e)}") from e
        except tenacity.RetryError as e:
             raise ConnectionError(f"HTTP call limit exhausted ({self.exec_config.http_max_retries} attempts). FAIL_SAFE_TRIGGERED.") from e
        except Exception as e:
            raise ConnectionError(f"Critical network/API error for model during loop: {str(e)}") from e

    async def stream_chat(
        self, 
        user_message: str, 
        system_message: Optional[str] = None, 
        **kwargs: Any
    ) -> AsyncGenerator[str, None]:
        """
        Streams response characters to clearly print events in CLI for the viewer.
        """
        agent = Agent(
            model=self.model,
            system_prompt=system_message or "You are a helpful and intelligent agent."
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
             raise ConnectionError("Connection limit exhausted during stream start. Trigger: FAIL_SAFE_TRIGGERED.") from e
        except Exception as e:
            raise ConnectionError(f"Error occurred while streaming response breaking insurance policy: {str(e)}") from e

    def set_model(self, model_name: str) -> None:
        """
        Changes the supported model on the fly, e.g. between stages (orchestrator -> gatekeeper).
        """
        self.config.default_model = model_name
        self.model = OpenAIModel(
            model_name=self.config.default_model, 
            openai_client=self._openai_client
        )
