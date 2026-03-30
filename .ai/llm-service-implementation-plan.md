# 1. Opis usługi i Interfejs

Architektura warstwy dostępu do LLM oparta jest na abstrakcyjnym interfejsie (`LLMServiceInterface` lub `BaseLLMService`), co zapewnia elastyczność i zgodność z zasadą SOLID. Dzięki takiemu kontraktowi, możliwa będzie pełna implementacja usługi `OpenRouterLLMService`, z zachowaniem drogi otwartej na zastąpienie go w przyszłości przez inny serwis dedykowany bezpośrednio natywnemu API od Google (dla ich własnych modeli Gemini), bez modyfikowania core'u aplikacji.

### Definicja Interfejsu (Abstrakcja)
Aby umożliwić podpinanie dowolnych dostawców (w tym OpenRouter jako pierwszego), każdy przyszły serwis LLM musi realizować z góry narzucony kontrakt w Pythonie (za pomocą `abc.ABC`):
- `async generate_structured_response(self, user_message: str, schema_cls: Type[BaseModel], system_message: Optional[str] = None, **kwargs) -> BaseModel`
- `async stream_chat(self, user_message: str, system_message: Optional[str] = None, **kwargs) -> AsyncGenerator[str, None]`
- `set_model(self, model_name: str) -> None`

### Implementacja OpenRouter (`OpenRouterLLMService`)
Usługa ta implementuje wyżej wymieniony interfejs i pełni rolę centralnego menedżera komunikacji pomiędzy aplikacją a interfejsem OpenRouter API, z początkowym skupieniem na integracji z modelami dostarczanymi przez Google. Wykorzystuje bibliotekę `pydantic-ai` do silnego typowania i abstrakcji procesów sieciowych, radząc sobie m.in. ze specyfiką struktury zapytań `response_format`.
# 2. Opis konstruktora

Konstruktor (`__init__`) usługi ma za zadanie zainicjalizować instancję klienta zgodnego z interfejsem OpenAI (konfiguracja Base URL na OpenRouter) dostarczanego przez bibliotekę pydantic, a także wczytać wymagane konfiguracje ze środowiska operacyjnego.

### Parametry wejściowe (opcjonalne):
- `model_name` (str): Domyślna nazwa modelu (np. `google/gemini-1.5-pro`), z możliwością nadpisania domyślnej wartości ze środowiska.
- `api_key` (str): Klucz do OpenRouter. Domyślnie zaciągany ze środowiska (np. `OPENROUTER_API_KEY`).
- `site_url` (str): Opcjonalny URL witryny aplikacji (wymagany przez OpenRouter do rankingów).
- `site_name` (str): Nazwa witryny z perspektywy OpenRouter.

### Czynności wykonywane podczas inicjalizacji:
1. Pobrane klucza API i weryfikacja jego istnienia.
2. Przygotowanie domyślnych nagłówków, m.in. `Authorization: Bearer <token>`, `HTTP-Referer` oraz `X-Title` (najlepsze praktyki OpenRouter).
3. Inicjalizacja instancji providera LLM w oparciu o obiekt klasy zintegrowanej (np. klienta Pydantic AI ze zmienionym `base_url` na `https://openrouter.ai/api/v1`).
4. Ustawienie wartości domyślnych dla parametrów modelu (np. `temperature`).

# 3. Publiczne metody i pola

### Pola publiczne:
- `default_model` (str): Oznaczenie obecnie wykorzystywanego, domyślnego modelu (np. `"google/gemini-1.5-pro"`).

### Metody publiczne:
- `async generate_structured_response(self, user_message: str, schema_cls: Type[BaseModel], system_message: Optional[str] = None, **kwargs) -> BaseModel`
  Rozwiązuje podstawowy przypadek biznesowy. Przyjmuje prompt użytkownika oraz opcjonalny instruktaż i zwraca zwalidowany obiekt Pydantic, wymuszając poprawność odpowiedzi.
- `async stream_chat(self, user_message: str, system_message: Optional[str] = None, **kwargs) -> AsyncGenerator[str, None]`
  Odpowiada za proces strumieniowania tekstu odpowiedzi z OpenRouter API w celu generowania płynnego doświadczenia UI.
- `set_model(self, model_name: str) -> None`
  Umożliwia dynamiczną zmianę używanego LLMa działającego pod maską usługi.

# 4. Prywatne metody i pola

### Pola prywatne:
- `_client`: Instancja klienta asynchronicznego dokonującego rzeczywistych zapytań HTTP (np. z biblioteki `httpx` lub wewnętrzny klient `pydantic-ai`).
- `_headers` (dict): Zadeklarowane na stałe i na poziomie konstruktora nagłówki uwierzytelnienia oraz identyfikacji dla OpenRouter (HTTP-Referer, X-Title).

### Metody prywatne:
- `_build_payload(self, messages: list[dict], response_format: dict = None, **kwargs) -> dict`
  Agreguje i spłaszcza wszystkie informacje o zapytaniu w definitywny obiekt JSON, dodając:
  - Nazwę modelu (przekazaną przez kwargs lub `self.default_model`).
  - Historię/strukturę wiadomości.
  - Opcje `temperature` i `max_tokens`.
- `_format_json_schema(self, schema_cls: Type[BaseModel]) -> dict`
  Generuje wymagany obiekt `response_format` OpenRouter API na podstawie klasy z Pydantic, upewniając się, że argument `strict` jest załączony. 

# 5. Obsługa błędów

Wdrożenie narzuca proaktywne i kontrolowane radzenie sobie z sytuacjami awaryjnymi:

1. **MissingAPIKeyError (`ValueError`)**: Podnoszony błyskawicznie w konstruktorze, w przypadku gdy `OPENROUTER_API_KEY` jest puste.
2. **RateLimitError / InsufficientFundsError (HTTP 429/402)**: Przechwytywany podczas deserializacji odpowiedzi błędu. Rozwiązanie: Wdrożenie dekoratorów re-try (np. biblioteka `tenacity`) z wykładniczym opóźnieniem (exponential backoff).
3. **ValidationError (błędy schematu)**: Występuje, gdy (mimo response_format) model zacznie halucynować w formacie JSON lub pominie wymagany parametr kluczowy dla `pydantic`. Rozwiązanie: Wyciągnij surowy tekst z HTTPException i spróbuj awaryjnego `re-promptingu` lub zapisz nieprawidłową odpowiedź do logów, odrzucając ją płynnie dla użytkownika.
4. **APIConnectionError/Timeout (Błąd połączenia HTTP)**: Usługa OpenRouter rzuca timeouty podczas obciążenia bazy modeli. Rozwiązanie: Globalny timeout na żądaniu narzucony przez `httpx` z predefiniowaną pętlą ponowień prób.
5. **ProviderError (HTTP 502)**: Model bazowy po stronie OpenRouter np. Google przestał odpowiadać.

# 6. Kwestie bezpieczeństwa

- **Zabezpieczenie Kluczy (Secret Management)**: Przechowywanie kluczy OpenRouter w zabezpieczonym sejfie (AWS Secrets Manager, Vercel Env Vars, lub lokalnie `.env` wykluczonym w `.gitignore`). Absolutny zakaz hardkodowania tych zmiennych.
- **Audyt Danych Zewnętrznych**: Traktuj dane wstrzykiwane do `user_message` jako narażone na tzw. "Prompt Injection" i zapewnij silny `system_message`, powstrzymujący dygresje modelu od z góry założonych instrukcji.
- **Ograniczenia Pamięci / Tokenów**: Wdrożenie max limitów tokenów do każdego żądania wejściowego i do `max_tokens` odpowiedzi w celu zapobiegania atakom wypalania funduszy na API.
- **Sztywne Definicje Schematów**: Zawsze posługuj się klauzulą `strict: true` w `response_format` dla przeciwdziałania złośliwym danym, wykorzystując bibliotekę Pydantic do twardej walidacji uzyskanych typów.

# 7. Plan wdrożenia krok po kroku

**Krok 1. Inicjalizacja zależności**
- Zainstalowanie bibliotek standardu z użyciem narzędzia wspieranego w projekcie:
  `pip install pydantic pydantic-ai python-dotenv httpx`

**Krok 2. Utworzenie struktury interfejsów i głównego serwisu**
- Wyodrębnij abstrakcję, tworząc bazowy plik interfejsu (np. `src/services/llm_interface.py`) z klasą `LLMServiceInterface` wykorzystującą `abc.ABC` oraz `@abstractmethod`.
- Utwórz docelowy plik implementacji OpenRouter (np. `src/services/openrouter_service.py`) z klasą `OpenRouterLLMService` dziedziczącą zasady wytyczonego interfejsu. W przyszłości to tutaj powstanie alternatywny plik `google_native_service.py` do płynnej podmiany dostawcy.
- Utwórz klasę implementującą wstrzykiwanie nagłówków OpenRouter (`HTTP-Referer`, `X-Title`) dla zachowania wyzwań integracji z platformą zewnętrzną.

**Krok 3. Implementacja generatorów zapytań**
- Opracuj wsparcie dla ról za pomocą listy słowników dla każdej transakcji (konkretne przykłady mapowania):
  - **1. Komunikat systemowy**: Nadaje ramy behawioralne. 
    Przykład kodu formatującego: `{"role": "system", "content": system_message}`.
  - **2. Komunikat użytkownika**: Akcja użytkownika czatu. 
    Przykład kodu: `{"role": "user", "content": user_message}`.

**Krok 4. Opracowanie obsługi ustrukturyzowanych wyjść Pydantic**
- Wykorzystaj natywne generowanie formatów z klasy Pydantic, rzutując model na specyfikę `response_format` stosowaną w zgodnym z OpenAI OpenRouterze ze sztywnym sprawdzaniem typu (strict json schemas).
  - **3. Ustrukturyzowane odpowiedzi (response_format)**: Wymaganie OpenRouter do Gemini.
    Przykład implementacji payloadu:
    ```python
    # Przykład generowania schematu z BaseModel w Pythonie
    schema_definition = my_pydantic_model.model_json_schema()
    response_format = {
        "type": "json_schema",
        "json_schema": {
            "name": schema_definition.get("title", "ResponseSchema"),
            "strict": True,
            "schema": schema_definition
        }
    }
    ```

**Krok 5. Integracja nazwy i parametrów asystenta LLM**
- Dopisz brakujące metadane podczas komunikacji:
  - **4. Nazwa modelu**: Dodaj klucz z konkretnym modelem zgodnym z OpenRouter format (z przedrostkiem): `"model": "google/gemini-1.5-pro"`.
  - **5. Parametry modelu**: Skonfiguruj podstawowe zachowania sieci neuronowej dla zadań programistycznych (temperatura domyślnie niska): `"temperature": 0.2, "max_tokens": 4096`.

**Krok 6. Zaimplementowanie systemu wyłapywania błędów i ponownych odpowiedzi**
- Opakuj publiczną metodę asynchroniczną dekoratorem `tenacity.retry` bądź pętlą opartą na blokach `try...except`, radzącą sobie z listą przewidywalnych pomyłek zidentyfikowanych w sekcji (5), głównie obsługując braki na serwerach zewnętrznych i odświeżając autoryzację.

**Krok 7. Testowanie rozwiązania (Wydanie i testy jednostkowe)**
- Napisz testy (np. framework `pytest`) na zaślepce (mock API OpenRouter) udowadniające zdolność generowania poprawnych JSON-ów i odporność na zwrócenie błędu (Timeout) przez serwis. Wykonaj testy E2E z ułamkowym poleceniem `ping` dla Gemini, potwierdzając prawidłowość odpowiedzi.
