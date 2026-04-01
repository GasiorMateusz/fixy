# 1. Service Description and Interface

The architecture of the LLM access layer is based on a dedicated interface, however, at this setup, the crucial engine is the **Pydantic AI** library. It eliminates the need to manually construct HTTP requests or define `response_format`. The service acts as an adapter between our structures defined in `src/models.py` and the Pydantic AI framework, providing among others OpenRouter as an API provider for Gemini models.

### Interface Definition (Abstraction)
The solution is based on preserving an interface (e.g., `LLMServiceInterface`), imposing a contract on the following functionalities:
- `async generate_structured_response[T: BaseModel](self, user_message: str, schema_cls: Type[T], system_message: Optional[str] = None, **kwargs) -> T`
- `async stream_chat(self, user_message: str, system_message: Optional[str] = None, **kwargs) -> AsyncGenerator[str, None]`
- `set_model(self, model_name: str) -> None`

### OpenRouter Implementation (`OpenRouterLLMService`)
The main integration class utilizing native Pydantic AI support for models compatible with the OpenAI API (`OpenAIModel` class). By changing `base_url` to the OpenRouter address and applying configuration headers, the service connects the pydantic-ai core with the OpenRouter environment (ultimately using the base model according to `LLMConfig.default_model`).

# 2. Constructor Description

The service constructor (`__init__`) configures agent rules based on the `LLMConfig` model (defined in `src/models.py`) and loads environmental credentials.

### Input Parameters (Optional):
- `config` (LLMConfig): The object defining limits framework (temperature, default model name). If not provided, the default mechanism from `LLMConfig()` is used.
- `api_key` (str): OpenRouter key fetched safely from the `.env.agent` file (`OPENROUTER_API_KEY`).
- `site_url` / `site_name` (str): Variables required for security and ranking (`HTTP-Referer` and `X-Title` headers).

### Initialization Actions:
1. Verification of the fetched key in a sandbox environment.
2. Initialization of the asynchronous HTTP client `openai.AsyncOpenAI` with the property `base_url="https://openrouter.ai/api/v1"` and dedicated headers.
3. Construction of the sub-model instance for the framework: `OpenAIModel(config.default_model, openai_client=...)`.

# 3. Public Methods and Fields

### Public Fields:
- `config` (LLMConfig): Hardcoded loop environment configured in advance (Fail-Safe, limits, retries budget).
- `model` (Model from `pydantic_ai.models`): Configured service head holding the session.

### Public Methods:
- `async generate_structured_response(...)`
  The most crucial method in the Human-in-The-Loop paradigm. It instantiates `Agent(model=self.model, result_type=schema_cls, system_prompt=system_message)`. Thanks to `schema_cls`, it enforces strongly-typed generation of such specific entities from `models.py` like `OrchestratorEvaluation`, `CodingAgentResult`, or `GatekeeperReview`.
  The response is immediately a validated object of the selected argument returned as `response.data`.
- `async stream_chat(...)`
  Wraps Pydantic AI mechanics `agent.run_stream(user_message)` providing a stream of text chunks into CLI logs. Each received chunk should simultaneously be appended to `ExecutionTraceLog.trace_events_log` to maintain a full audit trail of agent decisions.
- `set_model(self, model_name: str) -> None`
  Creates a new model head under a new signature, reviving the client and updating `config.default_model`.

# 4. Private Methods and Fields

Using Pydantic AI minimizes dumping JSON serialization or payload parsing processes into private layers, delegating them to the stable library code (Pydantic AI agents natively handle Function Calling logic).

### Private Fields:
- `_openai_client`: An instance maintained in the connection pool handling the OpenRouter network layer inside the model.

# 5. Error Handling

The "Fail-Safe" model anticipated an integrated list of events:

1. **Authorization Errors (`ValueError`)**: Process neutered before it begins running - e.g., the given key value is NULL.
2. **HTTP Network Issues (e.g. Timeout, 429 RateLimit)**: Thrown by objects in the OpenAI library used deep underneath Pydantic AI. Expectoration of a decorator (e.g. `tenacity.retry`) based on the `ExecutionConfig.http_max_retries` limit (default 3). This counter is **independent** of `LLMConfig.task_budget_retries`, which strictly counts loops of the Coder→Gatekeeper business process. Exhausting the HTTP limit throws `FAIL_SAFE_TRIGGERED` logging it to the Execution Trace.
3. **Pydantic and Validation Errors (`UnexpectedModelBehavior`/`ValidationError`)**: When the LLM hallucinates or the model violates strict response mode regarding `GatekeeperReview` / `TaskRequest`. The service after catching logs a warning into Trace and allows a retry within the Coder→Gatekeeper loop budget (`task_budget_retries`). Exhausting the budget gracefully ends the task.

# 6. Security Matters

- **Secure Keys Management (Secret Isolation)**: Authorization and connection instance are based on hidden parameters and files with an offline cutoff (`.env.agent`). They do not end up in model-prompted structures, they are injected into the Orchestrator instance upon entry.
- **Strict Mode Responses ("Structured Outputs")**: Executing strong typing and decrees using native Pydantic AI mitigates so-called logic injection (Prompt/Code Injection), because an agent instantiated via the `result_type` argument will decouple any logic exceeding the fields designated by Pydantic in the DTO object.
- **Fund Restricting**: Restrictions included in `LLMConfig` enforce `max_tokens` on agent queries instances thus protecting the wallet.

# 7. Step-by-Step Implementation Plan

**Step 1. System Dependencies Initialization**
- Setup dependencies managed via uv involving `pydantic-ai`, OpenAI client, as well as stable `pydantic` and environment variable verifier `python-dotenv`:
  ```bash
  uv add pydantic-ai openai python-dotenv tenacity pydantic
  ```

**Step 2. Building Polymorphic Interfaces**
- Implementation of universally available `LLMServiceInterface` (in e.g., `src/services/llm_interface.py`) enforcing compatibility of public methods with models declared in the `src/models.py` tier.

**Step 3. OpenRouter Engine Deployment using Pydantic AI**
- Building a dedicated service `OpenRouterLLMService` (in e.g., `src/services/openrouter_service.py`). Configuring the programmed async connection using a wrapper in `pydantic_ai.models.openai` forcing it to listen on `https://openrouter.ai/api/v1` instead of native OpenAI.

**Step 4. Development of Generative Query Over `result_type`**
- Dictating retrieval logic relying upon a Pydantic AI Agent:
  ```python
  agent = Agent(self.model, result_type=schema_cls, system_prompt=system_message)
  response = await agent.run(user_message, model_settings={"temperature": self.config.temperature, "max_tokens": self.config.max_tokens})
  return response.data
  ```

**Step 5. Restricting Queries aligned with "Fail-Safe Budget"**
- Supplying defensive assert try/except layers considering prompt pools within retry constructors limiting the loop budget hitting gatekeepers and network failures. Logging to the framework (e.g. `Trace Log`) after access is severed.

**Step 6. Solution Testing (Dry-Run and TestModel)**
- Unit application applying the Pydantic AI `TestModel` class simulating the operational state of returning formats (forcing a mockup developer object to be returned for `CodingAgentResult` to secure drywall testing), alongside possibly end-to-end execution testing within the CLI coupled with cloud-base pinging routing towards Gemini.
