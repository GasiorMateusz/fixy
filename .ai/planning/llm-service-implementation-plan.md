# 1. Opis usługi i Interfejs

Architektura warstwy dostępu do LLM opiera się o dedykowany interfejs, jednak na tym etapie kluczowym silnikiem jest biblioteka **Pydantic AI**. Eliminuje ona potrzebę ręcznego budowania zapytań HTTP czy definiowania `response_format`. Usługa pełni rolę adaptera pomiędzy naszymi strukturami zdefiniowanymi w `src/models.py` a frameworkiem Pydantic AI, udostępniając przy tym m.in. OpenRouter jako providera API dla modeli Gemini.

### Definicja Interfejsu (Abstrakcja)
Rozwiązanie bazuje na zachowaniu interfejsu (np. `LLMServiceInterface`), nakładając kontrakt na poniższe funkcjonalności:
- `async generate_structured_response[T: BaseModel](self, user_message: str, schema_cls: Type[T], system_message: Optional[str] = None, **kwargs) -> T`
- `async stream_chat(self, user_message: str, system_message: Optional[str] = None, **kwargs) -> AsyncGenerator[str, None]`
- `set_model(self, model_name: str) -> None`

### Implementacja OpenRouter (`OpenRouterLLMService`)
Główna klasa integracyjna wykorzystująca natywne wsparcie Pydantic AI dla modeli zgodnych z OpenAI API (klasa `OpenAIModel`). Poprzez zmianę `base_url` na adres OpenRouter oraz nadanie nagłówków konfiguracyjnych, usługa łączy rdzeń pydantic-ai ze środowiskiem OpenRouter (docelowo wykorzystując model bazowy wg `LLMConfig.default_model`).

# 2. Opis konstruktora

Konstruktor usługi (`__init__`) konfiguruje zasady agenta bazując na modelu `LLMConfig` (zdefiniowanym w `src/models.py`) i wczytuje poświadczenia środowiskowe.

### Parametry wejściowe (opcjonalne):
- `config` (LLMConfig): Obiekt określający ramy limitów (temperatura, domyślna nazwa modelu). Jeśli nie podano, używany jest mechanizm domyślny z `LLMConfig()`.
- `api_key` (str): Klucz do OpenRouter zaciągany bezpiecznie z pliku `.env.agent` (`OPENROUTER_API_KEY`).
- `site_url` / `site_name` (str): Zmienne wymagane do zabezpieczenia i rankingu (nagłówki `HTTP-Referer` i `X-Title`).

### Czynności wykonywane podczas inicjalizacji:
1. Weryfikacja pobranego klucza w środowisku sandboxowym.
2. Inicjalizacja asynchronicznego klienta HTTP `openai.AsyncOpenAI` z właściwością `base_url="https://openrouter.ai/api/v1"` i dedykowanymi nagłówkami.
3. Konstrukcja instancji pod-modelu dla frameworku: `OpenAIModel(config.default_model, openai_client=...)`.

# 3. Publiczne metody i pola

### Pola publiczne:
- `config` (LLMConfig): Skonfigurowane z góry twarde środowisko pętli (Fail-Safe, limity, budżet retries).
- `model` (Model z `pydantic_ai.models`): Skonfigurowana głowa serwisu trzymająca sesję.

### Metody publiczne:
- `async generate_structured_response(...)`
  Najważniejsza z metod w ujęciu Human-in-The-Loop. Powołuje instancję `Agent(model=self.model, result_type=schema_cls, system_prompt=system_message)`. Dzięki `schema_cls` wymusza typowane generowanie tak specyficznych bytów z `models.py` jak `OrchestratorEvaluation`, `CodingAgentResult` czy `GatekeeperReview`.
  Odpowiedź jest od razu zwalidowanym obiektem wybranego argumentu zwracanym jako `response.data`.
- `async stream_chat(...)`
  Wrappuje mechanikę Pydantic AI `agent.run_stream(user_message)` udostępniając strumień poszczególnych chunków tekstowych pod logi do CLI. Każdy odebrany chunk powinien być jednocześnie dopisywany do `ExecutionTraceLog.trace_events_log` w celu zachowania pełnego audytu decyzji agenta.
- `set_model(self, model_name: str) -> None`
  Tworzy nową głowicę modelu pod nową sygnaturę, wznawiając klienta i aktualizując `config.default_model`.

# 4. Prywatne metody i pola

Zastosowanie Pydantic AI minimalizuje zrzucanie do prywatnych warstw procederu serializacji JSON czy parsowania payloadów, delegując je do stabilnego kodu biblioteki (agenci Pydantic AI natywnie zarządzają logiką Function Calling).

### Pola prywatne:
- `_openai_client`: Egzemplarz utrzymywany w Puli połączeń obsługujący warstwę sieciową OpenRouter wewnątrz modelu.

# 5. Obsługa błędów

Model "Fail-Safe" przewidział zintegrowaną listę zdarzeń:

1. **Błędy Autoryzacyjne (`ValueError`)**: Wykastrowany proces zanim zacznie się uruchamiać - np. podana wartość klucza to NULL.
2. **Problemy Sieciowe HTTP (np. Timeout, 429 RateLimit)**: Rzucane przez obiekty w bibliotece OpenAI wykorzystywanej głęboko pod Pydantic AI. Przewidzenie dekoratora (np. `tenacity.retry`) opartego na limicie `ExecutionConfig.http_max_retries` (domyślnie 3). Ten licznik jest **niezależny** od `LLMConfig.task_budget_retries`, który liczy wyłącznie iteracje pętli biznesowej Coder→Gatekeeper. Wyczerpanie limitu HTTP wyrzuca `FAIL_SAFE_TRIGGERED` z zapisem do Execution Trace.
3. **Błędy Pydantic i Walidacji (`UnexpectedModelBehavior`/`ValidationError`)**: Gdy llm halucynuje lub model złamie strict mode odpowiedzi względem `GatekeeperReview` / `TaskRequest`. Usługa po złapaniu loguje ostrzeżenie w Trace i pozwala na retry w ramach budżetu pętli Coder→Gatekeeper (`task_budget_retries`). Wyczerpanie budżetu gracefully kończy zadanie.

# 6. Kwestie bezpieczeństwa

- **Zabezpieczenie Kluczy (Secret Isolation)**: Autoryzacja i instancja połączeniowa oparta jest ukrytych parametrach i plikach z odcięciem na offline (`.env.agent`). Nie trafiają w struktury promptowane modelem, są wstrzyknięte do instancji Orkiestratora na wejściu.
- **Odpowiedzi Trybu Strict ("Structured Outputs")**: Przepuszczenie silnego typowania i nakazów za pomocą natywnego Pydantic AI niweluje tzw. iniekcję w logikę (Prompt/Code Injection), ponieważ agent powołany poprzez argument `result_type` odepnie całą logikę wykraczającą poza opisane pole Pydanticiem w obiekcie DTO.
- **Ograniczanie Funduszy**: Restrykcje zawarte w `LLMConfig` nakładają `max_tokens` na instancje zapytań agentowych chroniąc portfel.

# 7. Plan wdrożenia krok po kroku

**Krok 1. Inicjalizacja zależności systemu**
- Instalacja frameworków pod egidą menedżera uwzględniająca `pydantic-ai`, klienta OpenAI, a także stabilną paczkę `pydantic` i weryfikatora zmiennych `python-dotenv`:
  ```bash
  uv add pydantic-ai openai python-dotenv tenacity pydantic
  ```

**Krok 2. Budowa Interfejsów Polimorficznych**
- Implementacja ogólnodostępnego `LLMServiceInterface` (w np. `src/services/llm_interface.py`) wymuszająca zgodność publicznych metod z modelami zadeklarowanymi w warstwie `src/models.py`.

**Krok 3. Wdrażanie silnika OpenRouter za pomocą Pydantic AI**
- Budowa usługi dedykowanej `OpenRouterLLMService` (w np. `src/services/openrouter_service.py`). Konfiguracja oprogramowanego połączenia asynchronicznego korzystając z nakładki w `pydantic_ai.models.openai` by zmusić go do słuchania `https://openrouter.ai/api/v1` zamiast natywnego OpenAI.

**Krok 4. Opracowanie zapytania generatywnego opartego o `result_type`**
- Podyktowanie logiki pobrania opartą o Agenta Pydantic AI:
  ```python
  agent = Agent(self.model, result_type=schema_cls, system_prompt=system_message)
  response = await agent.run(user_message, model_settings={"temperature": self.config.temperature, "max_tokens": self.config.max_tokens})
  return response.data
  ```

**Krok 5. Ograniczanie Zapytań zgodnie z "Fail-Safe Budget"**
- Nakładanie zaporowych asertywnych warstw try/except z uwzględnieniem podpowiadanej puli wewnątrz konstruktorów retries ograniczając pule budżetu pętlowego rzutującego się na bramkarzy oraz niepowodzenia sieciowe. Logowania we framework (np. `Trace Log`) po odcięciu dostępu.

**Krok 6. Testowanie Rozwiązania (Dry-Run i TestModel)**
- Aplikacja jednostkowa w użyciu klasy Pydantic AI `TestModel` symulującej operacyjność zwracanych formatów (wymuszającej zwrócenie np. sztucznego obiektu dewelopera pod `CodingAgentResult` by zabezpieczyć aplikacje na sucho), plus ewentualnie wykonanie end-2-end pod próbę w CLI z pingiem w infrastrukturę chmurową Gemini.
