# Implementation Plan: Sub-agent Kodujący (Coder Agent)

<analysis>

## Analiza wstępna

### 1. Rola w pętli rozumowania (Reasoning Loop)
Coder Agent jest wyspecjalizowanym sub-agentem drugiego poziomu, wywoływanym wyłącznie przez Orkiestratora **po** zatwierdzeniu planu przez użytkownika (Human-in-the-loop, `OrchestratorEvaluation.is_actionable == True` + akceptacja CLI `Y`). Jego jedynym zadaniem jest:
- Przyjęcie **pojedynczej** akcji `FileAction` delegowanej z zaakceptowanego planu (`execution_plan`).
- Przyjęcie zminimalizowanego kontekstu AST docelowego pliku (pełna treść lub rozwinięte sygnatury funkcji/klasy do edycji).
- Wygenerowanie **kompletnej treści pliku** wynikowego (`CodingAgentResult.file_content`) gotowej do zapisu na dysk.

Coder Agent **nie** ma wiedzy o strukturze całego projektu. Widzi wyłącznie:
- `FileAction` (co zmienić, jaki typ akcji: MODIFY/CREATE/DELETE).
- Kontekst pliku docelowego (z AST Minimizera — rozwinięty do pełnego kodu w strefie edycji).
- Obiekt `TaskRequest` (problem_definition, expected_results) jako kotwicę domenową.
- Opcjonalnie: feedback z poprzedniej iteracji Gatekeepera (`GatekeeperReview.review_comments`).

### 2. Schematy Pydantic
Istniejące modele pokrywają większość potrzeb:
- **Wejście**: `FileAction` (z planu Orkiestratora) + `TaskRequest` (kontekst domeny) + `MinimizedContext` (kod AST).
- **Wyjście (result_type)**: `CodingAgentResult` (file_path + file_content) — strict schema wymuszony przez Pydantic AI.

Potrzebne jest **jedno nowe DTO wewnętrzne**: `CoderAgentInput` — agregujący payload wejściowy montowany przez Orkiestratora (serializowany do `user_message`).

### 3. Interakcja z OpenRouterLLMService
Coder Agent jest czystym konsumentem `generate_structured_response`:
```python
result = await llm_service.generate_structured_response(
    user_message=coder_input_serialized,
    schema_cls=CodingAgentResult,
    system_message=CODER_SYSTEM_PROMPT
)
```
Nie korzysta ze `stream_chat` (nie potrzebuje strumieniowania na żywo). Wynik jest od razu zwalidowanym obiektem `CodingAgentResult`.

### 4. Bezpieczeństwo i izolacja
- Coder Agent sam nie wykonuje żadnych operacji I/O — produkuje jedynie tekst kodu.
- Zapis na dysk, formatowanie (Black/Prettier) i testy odpalane są przez OEM **po** zwróceniu wyniku.
- Klucze API nie są wstrzykiwane w prompt — są izolowane w `OpenRouterLLMService`.
- Prompt systemowy zawiera instrukcje anty-injection: zakaz generowania kodu odczytującego zmienne środowiskowe, zakaz importowania `os.environ`.

### 5. Obsługa błędów i budżet
- Walidacja Pydantic (`CodingAgentResult`) łapie halucynacje formatu. Niepoprawna odpowiedź → retry w budżecie `task_budget_retries`.
- Coder Agent jest częścią pętli Coder→Gatekeeper. Każda iteracja (odrzucenie Gatekeepera + ponowna próba) dekrementuje `task_budget_retries`.
- Timeout HTTP i błędy sieciowe mają własny niezależny limit `http_max_retries`.

### 6. Human-in-the-loop
Coder Agent nie kontaktuje się bezpośrednio z użytkownikiem. HITL odbywa się wyłącznie:
- **Przed** wywołaniem Codera: Orkiestrator prezentuje plan i czeka na `Y/N`.
- **Po** pętli Coder→Gatekeeper: wynik (diff) prezentowany w CLI do zatwierdzenia commitu.
Formatowanie kodu (Black/Prettier) jest wymuszone przez OEM na pliku dyskowym pomiędzy Coder a Gatekeeper.

</analysis>

---

## 1. Przegląd Funkcjonalności

**Sub-agent Kodujący (Coder Agent)** jest wyspecjalizowanym agentem wykonawczym w architekturze pętli rozumowania systemu „fixy". Stanowi drugie ogniwo hierarchii `Orkiestrator → Coder → Gatekeeper` i odpowiada wyłącznie za **fizyczne napisanie kodu rozwiązania** w oparciu o precyzyjnie delegowany, zminimalizowany kontekst.

### Kluczowe cechy projektowe:
- **Izolacja odpowiedzialności**: Coder Agent nie zna struktury całego projektu — operuje wyłącznie na zakresie jednego pliku (`FileAction`) z dostarczonym kontekstem AST.
- **Strict Schema Output**: Odpowiedź LLM jest wymuszana przez Pydantic AI w formacie `CodingAgentResult` (strict mode), eliminując halucynacje formatowe.
- **Bezstanowość**: Każde wywołanie Codera jest atomowe. Nie przechowuje sesji — stan pętli (retry counter, trace log) zarządzany jest przez Orkiestratora.
- **Pętla korekcyjna**: W przypadku odrzucenia przez Gatekeepera, Coder Agent otrzymuje feedback (`review_comments`) i ponawia próbę w ramach budżetu `task_budget_retries`.

### Pozycja w Reasoning Loop:
```
[CLI Input] → [Parser/AST] → [Orkiestrator] → [HITL: Y/N]
                                    ↓
                              ┌─────────────┐
                              │ Coder Agent  │ ← FileAction + MinimizedContext
                              └──────┬───────┘
                                     ↓
                              [OEM: Black/Prettier + zapis na dysk]
                                     ↓
                              ┌─────────────┐
                              │ Gatekeeper   │ → is_approved?
                              └──────┬───────┘
                                     ↓
                          [TAK: diff + HITL commit] / [NIE: retry ← review_comments]
```

---

## 2. Definicje Schematów (Modele Pydantic)

### 2.1 Istniejące modele — wykorzystywane bez modyfikacji

| Model | Rola w kontekście Codera |
|---|---|
| `TaskRequest` | Kotwica domenowa — `problem_definition` i `expected_results` definiują cel edycji. |
| `FileAction` | Dyrektywa z planu Orkiestratora: co robić (`MODIFY`/`CREATE`/`DELETE`), na jakim pliku, z jakim opisem. |
| `CodingAgentResult` | **result_type** agenta Pydantic AI — strict schema wymuszający pola `file_path` (str) i `file_content` (str). |
| `MinimizedContext` | Zredukowany kontekst AST pliku docelowego (sygnatury + rozwinięta strefa edycji). |
| `GatekeeperReview` | Feedback z Bramkarza (pola `is_approved`, `review_comments`) służący jako wejście do retry. |
| `LLMConfig` | Parametry modelu: `temperature`, `max_tokens`, `task_budget_retries`. |

### 2.2 Nowy model: `CoderAgentInput` (wewnętrzne DTO)

Agregat montowany przez Orkiestratora i serializowany do `user_message` wywołania LLM:

```python
class CoderAgentInput(BaseModel):
    """
    Payload wejściowy montowany przez Orkiestratora przed wywołaniem Coder Agenta.
    Serializowany do JSON jako `user_message` w generate_structured_response.
    """
    task_context: TaskRequest = Field(
        ..., 
        description="Oryginalny opis problemu i oczekiwanych rezultatów z pliku Markdown."
    )
    file_action: FileAction = Field(
        ..., 
        description="Pojedyncza dyrektywa operacyjna: typ akcji, ścieżka pliku, opis zakresu."
    )
    current_file_content: Optional[str] = Field(
        None, 
        description=(
            "Pełna treść docelowego pliku (MODIFY) lub None (CREATE). "
            "Dla MODIFY — rozwinięty z MinimizedContext kontekst pliku do edycji."
        )
    )
    gatekeeper_feedback: Optional[str] = Field(
        None, 
        description=(
            "Feedback z poprzedniej iteracji Gatekeepera (review_comments). "
            "Obecny wyłącznie przy retry po odrzuceniu."
        )
    )
    retry_attempt: int = Field(
        default=0, ge=0, 
        description="Numer bieżącej próby (0 = pierwsza). Pomaga LLM skoncentrować się na poprawkach."
    )
```

**Uzasadnienie**: Zamiast budować prompt ad-hoc ze stringów, serializujemy ustrukturyzowany obiekt. Dzięki temu:
- Pydantic waliduje dane **przed** wysłaniem do API (fail-fast).
- Struktura jest deterministyczna i testowalna.
- W Execution Trace Log zachowujemy pełny obiekt wejściowy (audyt).

### 2.3 Nowy model: `CoderTaskResult` (opcjonalny wrapper orkiestratorowy)

```python
class CoderTaskResult(BaseModel):
    """
    Wynik pracy Coder Agenta obudowany metadanymi procesowymi
    używanymi przez Orkiestratora do zarządzania pętlą.
    """
    coding_result: CodingAgentResult = Field(
        ..., description="Surowy wynik z Pydantic AI (file_path + file_content)."
    )
    formatter_applied: bool = Field(
        default=False, description="Czy OEM zdążył zaaplikować formatter (Black/Prettier)."
    )
    formatted_file_content: Optional[str] = Field(
        None, description="Treść pliku PO przetworzeniu przez formatter (jeśli zastosowany)."
    )
```

---

## 3. Logika Agenta i Przepływ Danych

### 3.1 Cykl życia pojedynczego wywołania

```
Orkiestrator                    Coder Agent Module                OpenRouterLLMService
    │                                  │                                │
    │  1. Buduje CoderAgentInput       │                                │
    │─────────────────────────────────>│                                │
    │                                  │  2. Serializuje do JSON        │
    │                                  │  3. Montuje system_message     │
    │                                  │  4. Wywołuje LLM               │
    │                                  │───────────────────────────────>│
    │                                  │                                │
    │                                  │  5. Zwraca CodingAgentResult   │
    │                                  │<───────────────────────────────│
    │                                  │                                │
    │  6. Zwraca zwalidowany wynik     │                                │
    │<─────────────────────────────────│                                │
    │                                  │                                │
    │  7. Przekazuje do OEM            │                                │
    │     (zapis + formatter)          │                                │
    │                                  │                                │
    │  8. Przekazuje do Gatekeepera    │                                │
    │     (testy + review)             │                                │
```

### 3.2 Główna klasa: `CodingAgentService`

Plik: `src/agents/coder.py`

```python
from pydantic_ai import Agent
from src.models import (
    CodingAgentResult, CoderAgentInput, LLMConfig, ExecutionTraceLogStatus
)
from src.services.openrouter_service import OpenRouterLLMService
from src.agents.prompts.coder_prompts import CODER_SYSTEM_PROMPT

class CodingAgentService:
    """
    Enkapsuluje logikę wywołania Sub-agenta Kodującego.
    Nie zarządza pętlą retry — to odpowiedzialność Orkiestratora.
    """

    def __init__(self, llm_service: OpenRouterLLMService):
        self._llm_service = llm_service

    async def generate_code(self, agent_input: CoderAgentInput) -> CodingAgentResult:
        """
        Pojedyncze, atomowe wywołanie Coder Agenta.
        
        Args:
            agent_input: Zwalidowany payload wejściowy (CoderAgentInput).
            
        Returns:
            CodingAgentResult — strict-schema wynik z file_path i file_content.
            
        Raises:
            pydantic.ValidationError: Halucynacja formatu odpowiedzi.
            openai.APIError: Błędy sieciowe (obsługiwane wyżej przez retry HTTP).
        """
        user_message = agent_input.model_dump_json()

        result = await self._llm_service.generate_structured_response(
            user_message=user_message,
            schema_cls=CodingAgentResult,
            system_message=CODER_SYSTEM_PROMPT,
        )
        
        # Walidacja spójności: ścieżka pliku w wyniku MUSI zgadzać się z dyrektywą
        if result.file_path != agent_input.file_action.file_path:
            raise ValueError(
                f"Coder Agent zwrócił file_path='{result.file_path}', "
                f"oczekiwano '{agent_input.file_action.file_path}'. "
                "Potencjalna halucynacja ścieżki."
            )

        return result
```

### 3.3 Pętla Coder→Gatekeeper (zarządzana przez Orkiestratora)

Logika retry leży **poza** Coder Agentem — w Orkiestratorze:

```python
# Pseudokod logiki w Orkiestratorze (src/agents/orchestrator.py)
async def _execute_file_action(
    self,
    file_action: FileAction,
    task: TaskRequest,
    file_content: Optional[str],
    trace_log: ExecutionTraceLog,
    config: LLMConfig,
) -> CoderTaskResult:
    """
    Realizuje pełny cykl Coder→OEM→Gatekeeper z retry.
    """
    gatekeeper_feedback: Optional[str] = None
    
    for attempt in range(config.task_budget_retries):
        # 1. Przygotuj wejście Codera
        coder_input = CoderAgentInput(
            task_context=task,
            file_action=file_action,
            current_file_content=file_content,
            gatekeeper_feedback=gatekeeper_feedback,
            retry_attempt=attempt,
        )
        
        trace_log.trace_events_log.append(
            f"[CODER] Attempt {attempt+1}/{config.task_budget_retries} "
            f"for {file_action.file_path} ({file_action.action_type.value})"
        )
        
        # 2. Wywołaj Coder Agenta
        coding_result = await self._coder_service.generate_code(coder_input)
        
        # 3. Zapis na dysk + formatter (OEM) — zwraca WriteAndFormatResult
        format_result = await self._oem.write_and_format(
            file_path=coding_result.file_path,
            content=coding_result.file_content,
        )
        
        # 4. Uruchom testy (OEM)
        test_result = await self._oem.run_tests()
        
        # 5. Wywołaj Gatekeepera
        diff_content = await self._git_manager.get_diff()
        gatekeeper_input = GatekeeperInput(
            task_context=task,
            file_action=file_action,
            produced_code=coding_result,
            original_file_content=file_content,
            test_execution_result=test_result,
            formatter_output=format_result.formatter_result,
            diff_content=diff_content,
            attempt_number=attempt + 1,
            max_attempts=self._llm_config.task_budget_retries,
        )
        gatekeeper_review = await self._gatekeeper_service.review(gatekeeper_input)
        
        if gatekeeper_review.is_approved:
            trace_log.trace_events_log.append(
                f"[GATEKEEPER] APPROVED: {gatekeeper_review.review_comments}"
            )
            return CoderTaskResult(
                coding_result=coding_result,
                formatter_applied=True,
                formatted_file_content=format_result.formatted_content,
            )
        
        # Odrzucenie — podaj feedback do następnej iteracji
        gatekeeper_feedback = gatekeeper_review.review_comments
        trace_log.retries_used += 1
        trace_log.trace_events_log.append(
            f"[GATEKEEPER] REJECTED (attempt {attempt+1}): {gatekeeper_feedback}"
        )
    
    # Wyczerpano budżet — Fail-Safe
    trace_log.final_status = ExecutionTraceLogStatus.FAIL_SAFE_TRIGGERED
    trace_log.trace_events_log.append(
        f"[FAIL-SAFE] Budget exhausted after {config.task_budget_retries} attempts "
        f"for {file_action.file_path}. Terminating loop."
    )
    raise BudgetExhaustedError(
        f"Task budget ({config.task_budget_retries} retries) wyczerpany dla "
        f"{file_action.file_path}. Ostatni feedback: {gatekeeper_feedback}"
    )
```

### 3.4 Strategia iteracji po wielu plikach

Orkiestrator iteruje po `OrchestratorEvaluation.execution_plan` (lista `FileAction`) **sekwencyjnie**, plik po pliku. Każdy plik ma własny cykl Coder→Gatekeeper z pełnym budżetem retry. Rationale:
- Sekwencyjna obróbka pozwala na zapis pośrednich wyników (jeden plik poprawiony = jest na dysku).
- Jeśli budżet wyczerpie się na pliku N, pliki 1..N-1 pozostają poprawnie zapisane na branchu.
- Orkiestrator loguje postęp w `ExecutionTraceLog`.

---

## 4. Zarządzanie Promptami i Kontekstem

### 4.1 Prompt systemowy Coder Agenta (`CODER_SYSTEM_PROMPT`)

Plik: `src/agents/prompts/coder_prompts.py`

```python
CODER_SYSTEM_PROMPT = """Jesteś precyzyjnym sub-agentem kodującym systemu "fixy". 
Twoje JEDYNE zadanie to wygenerowanie kompletnej, gotowej do zapisu treści pliku.

## BEZWZGLĘDNE REGUŁY:
1. Zwracasz WYŁĄCZNIE pełną, kompletną treść pliku — nie fragment, nie diff, nie patch.
2. Pole `file_path` MUSI dokładnie odpowiadać ścieżce z dyrektywy `file_action.file_path`.
3. NIE dodajesz komentarzy typu "// reszta kodu bez zmian" — wstawiasz CAŁY kod pliku.
4. NIE generujesz kodu odczytującego zmienne środowiskowe (os.environ, process.env) ani importującego tajne klucze.
5. NIE modyfikujesz logiki w częściach pliku, które nie są opisane w `file_action.description`.
6. Jeżeli `file_action.action_type` to CREATE — tworzysz plik od zera zgodnie z opisem.
7. Jeżeli `file_action.action_type` to DELETE — zwracasz `file_content` jako pusty string "".

## KONTEKST WEJŚCIOWY:
- `task_context`: Cel nadrzędny (problem do rozwiązania i oczekiwany rezultat).
- `file_action`: Dyrektywa CO zrobić i GDZIE.
- `current_file_content`: Obecna treść pliku (dla MODIFY) — zachowaj wszystkie niezmienione części.
- `gatekeeper_feedback`: Jeśli obecny, oznacza że poprzednia próba została odrzucona. 
  SKONCENTRUJ SIĘ na naprawieniu opisanych problemów.

## JAKOŚĆ KODU:
- Pisz czysty, idiomatyczny kod w języku docelowego pliku.
- Zachowuj istniejące konwencje nazewnicze i styl kodu z `current_file_content`.
- Dodawaj type hints (Python) lub typy (TypeScript/Go) wszędzie.
- NIE dodawaj zbędnych importów ani zależności.
"""
```

### 4.2 Strategia redukcji kontekstu

Coder Agent otrzymuje kontekst **już po** procesie minimalizacji AST:

| Etap | Odpowiedzialny komponent | Co się dzieje |
|---|---|---|
| 1. Cały plik źródłowy (np. 3000 linii) | AST Context Minimizer | Redukuje do sygnatur (nagłówki klas, funkcji) ≈ 300 linii |
| 2. Orkiestrator identyfikuje strefę edycji | Orkiestrator | Na podstawie `FileAction.description` rozpoznaje, które funkcje/klasy wymagają pełnego rozwinięcia |
| 3. Hybrydowy kontekst | Orkiestrator → Coder | Sygnatury + **pełny kod** tylko w strefie edycji |
| 4. Serializacja do JSON | `CoderAgentInput.model_dump_json()` | Deterministyczna, walidowalna wiadomość do LLM |

### 4.3 Budowa `current_file_content` dla MODIFY

```python
async def build_coder_file_context(
    file_path: str,
    file_action: FileAction,
    minimized_context: MinimizedContext,
    full_file_content: str,
) -> str:
    """
    Dla operacji MODIFY buduje hybrydowy kontekst:
    - Sygnatury AST dla niezmienianego kodu (oszczędność tokenów).
    - Pełna treść w strefie edycji (precyzja modyfikacji).
    
    Dla plików < 500 linii zwraca pełną treść (koszt tokenowy akceptowalny).
    """
    line_count = full_file_content.count('\n')
    
    if line_count < 500:
        # Mały plik — pełna treść, brak ryzyka "lost in the middle"
        return full_file_content
    
    # Duży plik — strategia hybrydowa
    # (implementacja delegowana do AST Context Minimizer z flagą expand_zone)
    return minimized_context.minimized_content
```

### 4.4 Obsługa retry z feedbackiem Gatekeepera

Przy retry (`attempt > 0`) prompt kontekstowy jest **wzbogacony** o informację zwrotną:

```python
# Wewnątrz CoderAgentInput, pole gatekeeper_feedback jest wypełniane:
CoderAgentInput(
    task_context=task,
    file_action=file_action,
    current_file_content=ORIGINAL_file_content,  # zawsze oryginał, nie poprzednia próba!
    gatekeeper_feedback="Test test_calculate_total FAILED: AssertionError...",
    retry_attempt=1,
)
```

**WAŻNE**: `current_file_content` zawsze zawiera **oryginał** pliku (sprzed jakichkolwiek modyfikacji Codera). Dzięki temu agent nie buduje na własnych błędach z poprzedniej iteracji — zawsze startuje od czystego stanu z dodanym feedbackiem.

---

## 5. Względy Bezpieczeństwa i Izolacji

### 5.1 Izolacja kluczy API

```
┌─────────────────────────────────────────────────┐
│ Orkiestrator (Python runtime)                   │
│  ├── OpenRouterLLMService                       │
│  │    └── OPENROUTER_API_KEY (z .env.agent)     │  ← Klucz żyje WYŁĄCZNIE tutaj
│  ├── CodingAgentService                         │
│  │    └── (brak dostępu do kluczy)              │  ← Konsumuje LLMService przez interfejs
│  └── OfflineExecutionManager                    │
│       └── env = {} (czysty sandbox)             │  ← subprocess z odciętymi zmiennymi
└─────────────────────────────────────────────────┘
```

- Coder Agent **nie** otrzymuje kluczy API w prompt'cie ani w żadnym innym kanale.
- Wygenerowany kod jest uruchamiany przez OEM w **wypranym** środowisku (`env` wyczyszczone, załadowane z `.env.agent` bez kluczy API Orkiestratora).
- Prompt systemowy explicite zabrania generowania kodu odczytującego `os.environ` lub `process.env`.

### 5.2 Ochrona przed Prompt Injection

| Wektor ataku | Mitigacja |
|---|---|
| Złośliwy kod w `current_file_content` próbujący przejąć instrukcje agenta | `result_type=CodingAgentResult` (strict schema) — nawet jeśli agent „posłucha" wstrzykniętych instrukcji, output MUSI zmieścić się w dwóch polach: `file_path` (str) i `file_content` (str). |
| Wstrzyknięcie w `TaskRequest.problem_definition` | Pydantic waliduje strukturę wejścia PRZED wysłaniem — brak pól „otwartych" na arbitralne komendy. System Prompt ma wyższy priorytet niż User Message. |
| Wygenerowany kod próbujący odczytać klucze | OEM uruchamia testy z `env={}` (czysty kontekst). Nawet jeśli kod zawiera `os.environ.get("OPENROUTER_API_KEY")`, zwróci `None`. |

### 5.3 Walidacja ścieżek plików (Path Traversal Guard)

```python
def validate_file_path(file_path: str, project_root: str) -> str:
    """
    Sprawdza, czy ścieżka pliku mieści się w katalogu projektu.
    Chroni przed path traversal (../../etc/passwd).
    """
    resolved = Path(project_root, file_path).resolve()
    project_resolved = Path(project_root).resolve()
    
    if not str(resolved).startswith(str(project_resolved)):
        raise SecurityError(
            f"Path traversal detected: '{file_path}' resolves outside project root."
        )
    
    return str(resolved)
```

Ta walidacja jest wywołana **dwukrotnie**:
1. Na wejściu: przy deserializacji `FileAction.file_path` od Orkiestratora.
2. Na wyjściu: przy odbiorze `CodingAgentResult.file_path` od Codera (obrona przed halucynacją ścieżki).

---

## 6. Obsługa Błędów i Fail-Safe

### 6.1 Hierarchia błędów Coder Agenta

```
CodingAgentService.generate_code()
    │
    ├── [1] pydantic.ValidationError (halucynacja formatu)
    │       → Orkiestrator: retry w ramach task_budget_retries
    │       → Trace: "[CODER] ValidationError: ..."
    │
    ├── [2] ValueError (niezgodność file_path)
    │       → Orkiestrator: retry w ramach task_budget_retries
    │       → Trace: "[CODER] Path mismatch: ..."
    │
    ├── [3] openai.APIError / httpx.TimeoutException (sieć)
    │       → Obsługa przez tenacity.retry w OpenRouterLLMService
    │       → Limit: ExecutionConfig.http_max_retries (domyślnie 3)
    │       → NIE konsumuje task_budget_retries
    │
    └── [4] BudgetExhaustedError (task_budget_retries == 0)
            → Orkiestrator: FAIL_SAFE_TRIGGERED
            → Branch pozostaje z ostatnią próbą do ręcznego wglądu
            → Trace: "[FAIL-SAFE] Budget exhausted..."
```

### 6.2 Separacja liczników retry

```
┌─────────────────────────────────────────────────────────┐
│                    task_budget_retries = 3              │
│  (pętla Coder→Gatekeeper: biznesowe ponowienia)        │
│                                                         │
│  Konsumowane WYŁĄCZNIE gdy:                             │
│  • GatekeeperReview.is_approved == False                │
│  • pydantic.ValidationError przy parsowaniu CodingAgent │
│  • ValueError (niezgodność ścieżki pliku)              │
│                                                         │
│  NIE konsumowane przez:                                 │
│  • HTTP timeouts / 429 (własny limit http_max_retries)  │
│  • OEM subprocess timeouts (kill-switch 20s, własny)    │
└─────────────────────────────────────────────────────────┘
```

> **Strategia retry przy `ValidationError`**: Każdy `ValidationError` (zarówno z Codera jak i Bramkarza) konsumuje jedną iterację `task_budget_retries` i restartuje **pełny** cykl Coder→OEM→Gatekeeper. Rationale: ponowne wywołanie tego samego sub-agenta z identycznym wejściem jest mało prawdopodobne do rozwiązania halucynacji formatu — nowe wejście (od Codera) daje Bramkarzowi szansę na inną odpowiedź.

### 6.3 Logowanie do Execution Trace Log

Każde wywołanie Codera generuje wpisy w `ExecutionTraceLog.trace_events_log`:

```python
# Wzorce loggowania:
"[CODER] Attempt 1/3 for src/services/api.py (MODIFY)"
"[CODER] LLM response received. file_path='src/services/api.py', content_length=2847"
"[OEM] Formatter 'black' applied to src/services/api.py"
"[OEM] Tests executed: exit_code=0, duration=3.2s"
"[GATEKEEPER] APPROVED: Kod poprawny, testy przechodzą."
# lub w przypadku odrzucenia:
"[GATEKEEPER] REJECTED (attempt 1): Test test_foo FAILED — brak obsługi None."
"[CODER] Attempt 2/3 for src/services/api.py (MODIFY) — retry with feedback"
# lub w przypadku wyczerpania budżetu:
"[FAIL-SAFE] Budget exhausted after 3 attempts for src/services/api.py."
```

### 6.4 Obsługa akcji DELETE

Dla `ActionType.DELETE`, logika jest deterministyczna (nie wymaga wywołania LLM):

```python
async def handle_delete_action(
    file_action: FileAction,
    trace_log: ExecutionTraceLog,
) -> CodingAgentResult:
    """
    DELETE nie wymaga LLM — Orkiestrator sam produkuje wynik.
    Plik kasowany jest przez OEM (os.remove w sandboxie).
    """
    trace_log.trace_events_log.append(
        f"[CODER] DELETE action for {file_action.file_path} — no LLM call required."
    )
    return CodingAgentResult(
        file_path=file_action.file_path,
        file_content="",  # Pusty content = sygnał kasowania dla OEM
    )
```

---

## 7. Etapy Wdrożenia

### Krok 1: Rozszerzenie modeli Pydantic (`src/models.py`)

**Plik**: `src/models.py`

Dodanie nowych modeli DTO:
- `CoderAgentInput` — wejściowy payload (sekcja 2.2).
- `CoderTaskResult` — wrapper wyniku z metadanymi procesowymi (sekcja 2.3).
- `BudgetExhaustedError` — dedykowany wyjątek (python Exception, nie Pydantic model, ale w `src/exceptions.py` lub bezpośrednio w agentach).

**Sprawdzenie**:
- Model `CoderAgentInput` poprawnie serializuje się do JSON (`model_dump_json()`).
- Walidacja Pydantic odrzuca wejście bez wymaganego `task_context` lub `file_action`.

---

### Krok 2: Budowa promptów systemowych (`src/agents/prompts/coder_prompts.py`)

**Plik**: `src/agents/prompts/coder_prompts.py`

Utworzenie stałej `CODER_SYSTEM_PROMPT` (sekcja 4.1) z regułami:
- Zwracaj PEŁNY plik, nie fragment.
- `file_path` musi zgadzać się z dyrektywą.
- Zakaz odczytywania zmiennych środowiskowych.
- Zachowanie konwencji istniejącego kodu.
- Koncentracja na feedbacku Gatekeepera przy retry.

**Sprawdzenie**:
- Prompt nie zawiera placeholder'ów — jest kompletny i deterministyczny.
- Długość prompta mieści się w rozsądnych ramach (< 500 tokenów).

---

### Krok 3: Implementacja `CodingAgentService` (`src/agents/coder.py`)

**Plik**: `src/agents/coder.py`

Klasa z metodą `async generate_code(agent_input: CoderAgentInput) -> CodingAgentResult`:
1. Serializacja `CoderAgentInput` do JSON.
2. Wywołanie `OpenRouterLLMService.generate_structured_response` z `result_type=CodingAgentResult`.
3. Walidacja spójności `file_path` (guard przed halucynacją ścieżki).
4. Zwrot zwalidowanego `CodingAgentResult`.

**Sprawdzenie**:
- Unit test z `pydantic_ai.models.test.TestModel` symulujący poprawną odpowiedź.
- Unit test na `ValueError` przy niezgodności ścieżki pliku.
- Unit test na `ValidationError` przy złamaniu schematu odpowiedzi.

---

### Krok 4: Implementacja walidacji ścieżek (`src/utils/path_validator.py`)

**Plik**: `src/utils/path_validator.py`

Funkcja `validate_file_path(file_path, project_root)` (sekcja 5.3):
- Rozwiązanie ścieżki (`Path.resolve()`).
- Sprawdzenie przynależności do katalogu projektu.
- Rzucenie `SecurityError` przy path traversal.

**Sprawdzenie**:
- Test: `../../etc/passwd` → `SecurityError`.
- Test: `src/main.py` → poprawna ścieżka absolutna.
- Test: Ścieżka z symlinkiem wyychodzącym poza projekt → `SecurityError`.

---

### Krok 5: Budowa helpera kontekstowego (`src/agents/context_builder.py`)

**Plik**: `src/agents/context_builder.py`

Funkcja `build_coder_file_context()` (sekcja 4.3):
- Dla plików < 500 linii: pełna treść.
- Dla plików > 500 linii: sygnatury AST + rozwinięta strefa edycji.
- Determinuje, czy plik jest MODIFY (potrzebna treść) czy CREATE (brak treści).

**Sprawdzenie**:
- Test z plikiem 100 linii → pełna treść.
- Test z plikiem 1000 linii → zredukowana treść z zachowaną strefą edycji.
- Test z akcją CREATE → `current_file_content=None`.

---

### Krok 6: Wpięcie w Orkiestratora (integracja pętli Coder→Gatekeeper)

**Plik**: `src/agents/orchestrator.py` (modyfikacja)

Dodanie metody `_execute_file_action()` (sekcja 3.3):
1. Iteracja po budżecie `task_budget_retries`.
2. Montaż `CoderAgentInput` z opcjonalnym feedbackiem.
3. Wywołanie `CodingAgentService.generate_code()`.
4. Przekazanie wyniku do OEM (`write_and_format`).
5. Uruchomienie testów (`run_tests`).
6. Wywołanie Gatekeepera.
7. Obsługa approve/reject/fail-safe.
8. Logging do `ExecutionTraceLog`.

**Sprawdzenie**:
- Test integracyjny: Coder→OEM→Gatekeeper (z mock'ami serwisów).
- Test fail-safe: 3 odrzucenia → `BudgetExhaustedError` + `FAIL_SAFE_TRIGGERED`.
- Test sukcesu z pierwszej próby → 0 retry.

---

### Krok 7: Obsługa akcji DELETE (fast-path bez LLM)

**Plik**: `src/agents/coder.py` (rozszerzenie)

Metoda `handle_delete_action()` (sekcja 6.4):
- Deterministic path — brak wywołania LLM.
- Zwrot pustego `CodingAgentResult`.
- OEM kasuje plik z dysku.

**Sprawdzenie**:
- Test: DELETE → brak wywołania `generate_structured_response`.
- Test: CodingAgentResult.file_content == "".

---

### Krok 8: Testy jednostkowe i integracyjne

**Plik**: `tests/test_coder_agent.py`

1. **Test z `TestModel`** (Pydantic AI): Symulacja poprawnej odpowiedzi modelu pod `CodingAgentResult`.
2. **Test halucynacji ścieżki**: Model zwraca `file_path != oczekiwana` → `ValueError`.
3. **Test halucynacji formatu**: Model zwraca niepoprawny JSON → `ValidationError`.
4. **Test retry z feedbackiem**: Sprawdzenie, że `gatekeeper_feedback` jest poprawnie przekazywany.
5. **Test budżetu**: 3 odrzucenia → `BudgetExhaustedError`.
6. **Test sekwencyjnej obróbki plików**: 2 `FileAction` → 2 pełne cykle, niezależne budżety.
7. **Test security**: Path traversal w `CodingAgentResult.file_path` → `SecurityError`.

---

### Krok 9: Dokumentacja Execution Trace Log

**Plik**: `src/agents/coder.py` + `src/agents/orchestrator.py`

Zapewnienie, że każdy krok w cyklu życia Codera generuje wpis w `trace_events_log` zgodny z formatem audytu:
- `[CODER] Attempt X/Y for <file> (<action_type>)`
- `[CODER] LLM response: content_length=N`
- `[CODER] Validation passed / failed: <reason>`
- `[OEM] Formatter applied / Tests executed`
- `[GATEKEEPER] APPROVED / REJECTED`
- `[FAIL-SAFE] Budget exhausted`

---

## Podsumowanie Pliku Projektu

```
src/
├── models.py                          # + CoderAgentInput, CoderTaskResult
├── exceptions.py                      # + BudgetExhaustedError, SecurityError (NEW)
├── agents/
│   ├── __init__.py
│   ├── coder.py                       # CodingAgentService (NEW)
│   ├── orchestrator.py                # + _execute_file_action() (MODIFY)
│   └── prompts/
│       ├── __init__.py
│       └── coder_prompts.py           # CODER_SYSTEM_PROMPT (NEW)
├── utils/
│   ├── __init__.py
│   └── path_validator.py              # validate_file_path() (NEW)
├── services/
│   ├── openrouter_service.py          # (bez zmian — konsumowany)
│   └── execution.py                   # (OEM — bez zmian, konsumowany)
tests/
├── test_coder_agent.py                # Unit + integration tests (NEW)
```
