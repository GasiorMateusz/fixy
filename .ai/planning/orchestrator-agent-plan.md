# Implementation Plan: Orkiestrator (Główny Agent / Planner)

<analysis>

## Analiza wstępna

### 1. Rola w pętli rozumowania (Reasoning Loop)
Orkiestrator jest **centralnym węzłem decyzyjnym** systemu „fixy" — „mózgiem" pętli rozumowania. Stoi na szczycie hierarchii `Orkiestrator → Coder → Gatekeeper` i jest jedynym komponentem, który:
- Odbiera sparsowany `TaskRequest` z Parsera Markdown.
- Podejmuje **decyzję architektoniczną**: czy problem jest wystarczająco jasny do działania (`is_actionable`), czy wymaga Trybu Klaryfikacji.
- Buduje `execution_plan` (listę `FileAction`) poprzez wywołanie LLM z `result_type=OrchestratorEvaluation`.
- Prezentuje plan w terminalu CLI do zatwierdzenia przez użytkownika (Human-in-the-loop: Y/N).
- Deleguje sekwencyjnie każdy `FileAction` do pętli Coder→OEM→Gatekeeper.
- Zarządza globalnym budżetem pętli (`task_budget_retries`) i wyzwala Fail-Safe.
- Agreguje i finalizuje `ExecutionTraceLog`.
- Po sukcesie: zleca Git Managerowi commit na dedykowany branch i prezentuje diff użytkownikowi.

### 2. Schematy Pydantic
Istniejące modele pokrywają:
- **Wejście planowania**: `TaskRequest` (z parsera).
- **Wyjście planowania**: `OrchestratorEvaluation` (is_actionable, clarification_question, execution_plan).
- **Delegacja do Codera**: `CoderAgentInput`, `CodingAgentResult`, `CoderTaskResult`.
- **Delegacja do Bramkarza**: `GatekeeperInput`, `GatekeeperReview`.
- **Kontekst**: `MinimizedContext`.
- **Trace**: `ExecutionTraceLog`, `ExecutionTraceLogStatus`.
- **Konfiguracja**: `LLMConfig`, `ExecutionConfig`.

Potrzebne nowe modele:
- `OrchestratorInput` — agregat wejściowy montowany z CLI (TaskRequest + MinimizedContext + metadane).
- `ClarificationExchange` — zapis wymiany klaryfikacyjnej (pytanie → odpowiedź użytkownika).
- `OrchestratorConfig` — konfiguracja specyficzna dla Orkiestratora (model planujący, model bramkarski, limity klaryfikacji).

### 3. Interakcja z OpenRouterLLMService
Orkiestrator korzysta z LLM na **dwóch etapach**:
1. **Planowanie**: `generate_structured_response(result_type=OrchestratorEvaluation)` — analiza `TaskRequest` i wygenerowanie planu.
2. **Delegacja do sub-agentów**: pośrednio, przez `CodingAgentService` i `GatekeeperService`, które same konsumują `OpenRouterLLMService`.

Orkiestrator opcjonalnie przełącza model LLM (`set_model`) między sub-agentami (Pro dla Codera, Flash dla Bramkarza).

### 4. Bezpieczeństwo i izolacja
- Orkiestrator to **jedyny komponent** mający pośredni dostęp do klucza API (przez `OpenRouterLLMService`).
- Klucz nigdy nie trafia do promptów ani do danych wejściowych sub-agentów.
- OEM uruchamia testy z `env={}` — Orkiestrator nie ingeruje w sandbox.
- Git Manager operuje wyłącznie na dedykowanym branchu — Orkiestrator blokuje merge/push.

### 5. Obsługa błędów i budżet
- `task_budget_retries` liczy iteracje Coder→Gatekeeper **per FileAction**.
- HTTP retry (`http_max_retries`) i subprocess timeout mają niezależne limity.
- Wyczerpanie budżetu → `FAIL_SAFE_TRIGGERED` → branch zachowany do ręcznego wglądu.
- Maksymalna liczba rund klaryfikacji ograniczona (domyślnie 3) by nie blokować użytkownika.

### 6. Human-in-the-loop
Orkiestrator realizuje HITL na **trzech etapach**:
1. **Tryb Klaryfikacji**: LLM mówi `is_actionable=False` → CLI wyświetla pytanie → użytkownik odpowiada → retry planowania.
2. **Zatwierdzenie planu**: LLM mówi `is_actionable=True` → CLI wyświetla `execution_plan` → użytkownik akceptuje (Y) lub odrzuca (N).
3. **Zatwierdzenie commitu**: po pętli Coder→Gatekeeper → diff w CLI → użytkownik akceptuje commit (Y/N).

</analysis>

---

## 1. Przegląd Funkcjonalności

**Orkiestrator (Główny Agent / Planner)** jest centralnym komponentem decyzyjnym systemu „fixy". Odpowiada za pełen cykl życia zadania — od odbioru sparsowanego `TaskRequest`, przez analizę LLM, budowę planu, interakcję z użytkownikiem, delegację do sub-agentów, aż po finalizację na branchu Git.

### Kluczowe cechy projektowe:
- **Jednopunktowe wejście**: Jedyny komponent widzący pełen obraz zadania. Sub-agenci (Coder, Gatekeeper) operują na delegowanym, ograniczonym kontekście.
- **Trójfazowy HITL**: Klaryfikacja → Zatwierdzenie planu → Zatwierdzenie commitu.
- **Budżet i Fail-Safe**: Twardy limit iteracji per plik, z graceful degradation i zachowaniem brancha.
- **Adaptacyjny wybór modelu**: Przełączanie modelu LLM między etapami (Pro → Flash).
- **Pełen audyt**: Każda decyzja zapisana w `ExecutionTraceLog`.

### Pozycja w Reasoning Loop:
```
[CLI: fixy run ./issue.md -targets ...]
         ↓
[Parser Markdown → TaskRequest]
[AST Context Minimizer → MinimizedContext[]]
         ↓
┌──────────────────────────────────┐
│        ORKIESTRATOR              │  ← TEN KOMPONENT
│  (src/agents/orchestrator.py)    │
│                                  │
│  1. Planowanie (LLM)             │
│     → OrchestratorEvaluation     │
│                                  │
│  2. Tryb Klaryfikacji (HITL)     │
│     ← is_actionable=False        │
│     → pytanie użytkownikowi       │
│                                  │
│  3. Zatwierdzenie Planu (HITL)   │
│     ← execution_plan             │
│     → Y/N w CLI                  │
│                                  │
│  4. Pętla Coder→OEM→Gatekeeper   │
│     (per FileAction, sekwencja)  │
│                                  │
│  5. Finalizacja (Git + HITL)     │
│     → diff + commit na branch    │
└──────────────────────────────────┘
```

---

## 2. Definicje Schematów (Modele Pydantic)

### 2.1 Istniejące modele — wykorzystywane bez modyfikacji

| Model | Rola w Orkiestratorze |
|---|---|
| `TaskRequest` | Wejście: sparsowany problem z pliku Markdown. |
| `OrchestratorEvaluation` | **result_type** agenta planującego: `is_actionable`, `clarification_question`, `execution_plan`. |
| `FileAction` / `ActionType` | Elementy planu delegowane do Codera. |
| `CodingAgentResult` | Wynik pracy Codera (konsumowany pośrednio). |
| `GatekeeperReview` | Werdykt Bramkarza (decyzja o retry/approve). |
| `MinimizedContext` | Zredukowany kontekst AST pliku (z Parsera). |
| `ExecutionTraceLog` / `ExecutionTraceLogStatus` | Audyt pełnego przebiegu zadania. |
| `LLMConfig` / `ExecutionConfig` | Parametry modelu i OEM. |
| `CoderAgentInput` / `CoderTaskResult` | DTOs Codera. |
| `GatekeeperInput` / `CommandExecutionResult` | DTOs Bramkarza i OEM. |

### 2.2 Nowy model: `OrchestratorInput`

Agregat wejściowy montowany z CLI przed wywołaniem planowania:

```python
class OrchestratorInput(BaseModel):
    """
    Pełny payload inicjujący Orkiestratora.
    Montowany przez CLI po zakończeniu parsowania i minimalizacji kontekstu.
    """
    task: TaskRequest = Field(
        ..., description="Sparsowany opis problemu z pliku Markdown."
    )
    minimized_contexts: List[MinimizedContext] = Field(
        default_factory=list,
        description="Lista zredukowanych kontekstów AST plików docelowych."
    )
    target_files: List[str] = Field(
        default_factory=list,
        description="Lista ścieżek plików podanych explicite przez użytkownika (-targets)."
    )
    project_root: str = Field(
        ..., description="Absolutna ścieżka do korzenia repozytorium projektu."
    )
```

### 2.3 Nowy model: `ClarificationExchange`

Zapis jednej rundy klaryfikacyjnej:

```python
class ClarificationExchange(BaseModel):
    """Pojedyncza wymiana klaryfikacyjna między systemem a użytkownikiem."""
    question: str = Field(..., description="Pytanie wygenerowane przez Orkiestratora.")
    user_answer: str = Field(..., description="Odpowiedź użytkownika z CLI.")
```

### 2.4 Nowy model: `OrchestratorConfig`

Konfiguracja specyficzna dla Orkiestratora:

```python
class OrchestratorConfig(BaseModel):
    """Parametry operacyjne specyficzne dla modułu Orkiestratora."""
    max_clarification_rounds: int = Field(
        default=3, ge=1,
        description="Limit rund klaryfikacyjnych z użytkownikiem."
    )
    planning_model: str = Field(
        default="google/gemini-2.5-pro",
        description="Model LLM do planowania (analiza + budowa execution_plan)."
    )
    gatekeeper_model: Optional[str] = Field(
        default="google/gemini-2.0-flash",
        description="Opcjonalny tańszy model do review Bramkarza. None = użyj domyślnego."
    )
```

---

## 3. Logika Agenta i Przepływ Danych

### 3.1 Główna klasa: `OrchestratorService`

Plik: `src/agents/orchestrator.py`

```python
class OrchestratorService:
    """
    Centralny komponent decyzyjny systemu fixy.
    Zarządza pełnym cyklem: planowanie → HITL → delegacja → finalizacja.
    """

    def __init__(
        self,
        llm_service: OpenRouterLLMService,
        coder_service: CodingAgentService,
        gatekeeper_service: GatekeeperService,
        oem: OfflineExecutionManager,
        git_manager: GitManager,
        llm_config: LLMConfig,
        exec_config: ExecutionConfig,
        orchestrator_config: OrchestratorConfig,
    ):
        # Wstrzyknięcie zależności (Dependency Injection)
        ...

    async def run(
        self,
        orchestrator_input: OrchestratorInput,
        cli_callback: CLICallbackProtocol,  # interfejs do interakcji z CLI
    ) -> ExecutionTraceLog:
        """
        Główny punkt wejścia Orkiestratora.
        Realizuje pełen cykl życia zadania.
        """
        ...
```

### 3.2 Pełny przepływ danych (sekwencja kroków)

```
OrchestratorService.run()
│
├── [KROK 1] Inicjalizacja ExecutionTraceLog
│   └── trace.original_task = input.task
│
├── [KROK 2] Walidacja wstępna
│   ├── Git: Dirty Working Tree Guard
│   └── Env: Sprawdzenie .env.agent
│
├── [KROK 3] Faza Planowania (LLM)
│   ├── Budowa system_message (z minimized_contexts)
│   ├── Serializacja OrchestratorInput → user_message 
│   ├── generate_structured_response(result_type=OrchestratorEvaluation)
│   └── Wynik: OrchestratorEvaluation
│
├── [KROK 4] Tryb Klaryfikacji (pętla HITL, max N rund)
│   ├── while eval.is_actionable == False AND rundy < max:
│   │   ├── CLI: wyświetl clarification_question
│   │   ├── CLI: czekaj na odpowiedź użytkownika
│   │   ├── Dołącz odpowiedź do kontekstu
│   │   └── Ponów planowanie LLM z wzbogaconym kontekstem
│   └── Jeśli wyczerpano rundy → FAIL_SAFE + abort
│
├── [KROK 5] Prezentacja planu (HITL)
│   ├── CLI: wyświetl execution_plan (lista FileAction)
│   ├── CLI: czekaj na Y/N
│   ├── Y → trace.final_status = PLAN_APPROVED → kontynuuj
│   └── N → trace.final_status = FAIL_SAFE_TRIGGERED → abort
│
├── [KROK 6] Git: stworzenie brancha fixy/task-XXX
│
├── [KROK 7] Pętla wykonawcza (per FileAction, sekwencyjnie)
│   ├── for file_action in execution_plan:
│   │   ├── trace.final_status = EXECUTING
│   │   ├── Opcjonalny model switch (Pro → Flash dla Gatekeeper)
│   │   └── _execute_file_action(file_action, ...)
│   │       ├── for attempt in range(task_budget_retries):
│   │       │   ├── [A] Montaż CoderAgentInput
│   │       │   ├── [B] CodingAgentService.generate_code()
│   │       │   ├── [C] OEM: zapis + formatter (Black/Prettier)
│   │       │   ├── [D] OEM: uruchomienie testów
│   │       │   ├── [E] Git Manager: generacja diff
│   │       │   ├── [F] Montaż GatekeeperInput
│   │       │   ├── [G] GatekeeperService.review()
│   │       │   ├── is_approved=True → break (sukces)
│   │       │   └── is_approved=False → feedback → retry
│   │       └── Budżet wyczerpany → FAIL_SAFE_TRIGGERED
│   └── Jeśli BudgetExhaustedError → abort z zapisem brancha
│
├── [KROK 8] Git: commit zmian z logiem
│
├── [KROK 9] Prezentacja diff (HITL końcowy)
│   ├── CLI: wyświetl pełny diff + podsumowanie 
│   ├── CLI: Y → commit finalizowany
│   └── CLI: N → branch zachowany, ale niezatwierdzony
│
└── [KROK 10] Generacja i zapis ExecutionTraceLog
    ├── trace.final_status = SUCCESS (jeśli zatwierdzono)
    └── Zapis pliku trace na dysk
```

### 3.3 Metoda `_execute_file_action` (pętla Coder→Gatekeeper)

Ta metoda została w pełni opisana w planie Coder Agenta (sekcja 3.3) i Bramkarza (sekcja 3.3). Orkiestrator **implementuje** ją jako swoją prywatną metodę:

```python
    async def _execute_file_action(
        self,
        file_action: FileAction,
        task: TaskRequest,
        file_content: Optional[str],
        trace_log: ExecutionTraceLog,
    ) -> CoderTaskResult:
        """Realizuje pełny cykl Coder→OEM→Gatekeeper z retry per FileAction."""
        
        # Opcjonalna ścieżka dla DELETE
        if file_action.action_type == ActionType.DELETE:
            await self._oem.delete_file(file_action.file_path)
            trace_log.trace_events_log.append(f"[OEM] Usunięto plik: {file_action.file_path}")
            return CoderTaskResult(
                coding_result=CodingAgentResult(file_path=file_action.file_path, file_content=""),
                formatter_applied=False,
                formatted_file_content=None
            )

        gatekeeper_feedback: Optional[str] = None

        for attempt in range(self._llm_config.task_budget_retries):
            # 1. Montaż + wywołanie Codera
            coder_input = CoderAgentInput(
                task_context=task,
                file_action=file_action,
                current_file_content=file_content,  # zawsze oryginał!
                gatekeeper_feedback=gatekeeper_feedback,
                retry_attempt=attempt,
            )
            coding_result = await self._coder_service.generate_code(coder_input)

        # 2. OEM: zapis + formatter (zwraca WriteAndFormatResult)
        format_result = await self._oem.write_and_format(
            file_path=coding_result.file_path,
            content=coding_result.file_content,
        )

        # 3. OEM: testy
        test_result = await self._oem.run_tests()

        # 4. Git diff
        diff_content = await self._git_manager.get_diff()

        # 5. Opcjonalny model switch przed Bramkarzem
        if self._orchestrator_config.gatekeeper_model:
            self._llm_service.set_model(self._orchestrator_config.gatekeeper_model)

        # 6. Wywołanie Bramkarza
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
        review = await self._gatekeeper_service.review(gatekeeper_input)

        # 7. Przywróć model główny
        self._llm_service.set_model(self._orchestrator_config.planning_model)

        if review.is_approved:
            return CoderTaskResult(
                coding_result=coding_result,
                formatter_applied=True,
                formatted_file_content=format_result.formatted_content,
            )

        gatekeeper_feedback = review.review_comments
        trace_log.retries_used += 1

    # Budżet wyczerpany
    trace_log.final_status = ExecutionTraceLogStatus.FAIL_SAFE_TRIGGERED
    raise BudgetExhaustedError(f"Budget exhausted for {file_action.file_path}")
```

### 3.4 Strategia sekwencyjnej iteracji po plikach

Orkiestrator iteruje po `execution_plan` **sekwencyjnie** (plik po pliku):
- Każdy plik ma **własny** cykl Coder→Gatekeeper z pełnym budżetem retry.
- Pliki poprawione we wcześniejszych iteracjach **pozostają na branchu** — nawet jeśli budżet wyczerpie się na pliku N, pliki 1..N-1 są zachowane.
- Rationale: izolacja awarii per plik + możliwość ręcznego dokończenia przez dewelopera.

---

## 4. Zarządzanie Promptami i Kontekstem

### 4.1 Prompt systemowy Orkiestratora (`ORCHESTRATOR_SYSTEM_PROMPT`)

Plik: `src/agents/prompts/orchestrator_prompts.py`

```python
ORCHESTRATOR_SYSTEM_PROMPT = """Jesteś Orkiestratorem systemu "fixy" — głównym planistą i koordynatorem.
Twoje zadanie to analiza zgłoszenia programistycznego i przygotowanie precyzyjnego planu naprawy.

## TWOJA ROLA:
Otrzymujesz opis problemu (TaskRequest) z pliku Markdown oraz zredukowany kontekst AST plików projektu.
Musisz zdecydować:
1. Czy masz WYSTARCZAJĄCO informacji, by stworzyć plan naprawy (is_actionable=True).
2. Czy potrzebujesz DOPRECYZOWANIA od użytkownika (is_actionable=False + clarification_question).

## REGUŁY PLANOWANIA:
1. Jeśli `is_actionable=True`, MUSISZ podać `execution_plan` — listę FileAction.
2. Każdy FileAction MUSI zawierać: `action_type` (MODIFY/CREATE/DELETE), `file_path`, `description`.
3. Pole `description` musi być PRECYZYJNE — opisz CO DOKŁADNIE zmienić w pliku.
4. Ograniczaj plan do MINIMUM niezbędnych plików — nie modyfikuj plików niezwiązanych z problemem.
5. NIE wymyślaj ścieżek plików — używaj WYŁĄCZNIE plików widocznych w kontekście AST.
6. Dla nowych plików (CREATE) podaj pełną ścieżkę względem korzenia projektu.

## TRYB KLARYFIKACJI:
Jeśli `is_actionable=False`:
- Zadaj JEDNO konkretne pytanie w `clarification_question`.
- Pytanie musi być precyzyjne i działaniowe (nie ogólnikowe).
- Skup się na: brakujących ścieżkach plików, niejasnymi wymaganiami, niejednoznacznej logice.

## KONTEKST WEJŚCIOWY:
- `task.problem_definition`: opis problemu od użytkownika.
- `task.expected_results`: warunki akceptacji.
- `task.proposed_solution` (opcjonalnie): sugestia użytkownika.
- Kontekst AST plików (w system_message): zredukowane sygnatury klas/funkcji.

## BEZPIECZEŃSTWO:
- NIE planuj modyfikacji plików konfiguracyjnych (.env, .env.agent).
- NIE planuj modyfikacji plików Git (.gitignore, .git/).
- NIE dodawaj do planu akcji niezwiązanych z opisanym problemem.
"""
```

### 4.2 Budowa `system_message` z kontekstem AST

```python
def build_orchestrator_system_message(
    minimized_contexts: List[MinimizedContext],
) -> str:
    """
    Buduje system_message dla fazy planowania Orkiestratora.
    Zawiera prompt systemowy + zredukowane konteksty AST.
    """
    parts = [ORCHESTRATOR_SYSTEM_PROMPT]

    if minimized_contexts:
        parts.append("\n## KONTEKST PLIKÓW PROJEKTU (AST — zredukowany):\n")
        for ctx in minimized_contexts:
            parts.append(
                f"### Plik: `{ctx.file_path}` "
                f"(oryginał: {ctx.original_lines} linii)\n"
                f"```\n{ctx.minimized_content}\n```\n"
            )

    return "\n".join(parts)
```

### 4.3 Wzbogacanie kontekstu przy klaryfikacji

Przy ponownym planowaniu po odpowiedzi użytkownika, `user_message` jest **wzbogacany** o historię klaryfikacji:

```python
def build_planning_user_message(
    task: TaskRequest,
    clarification_history: List[ClarificationExchange],
) -> str:
    """Buduje user_message dla planowania, opcjonalnie z historią klaryfikacji."""
    base = task.model_dump_json()

    if clarification_history:
        history_text = "\n\n## HISTORIA KLARYFIKACJI:\n"
        for i, exchange in enumerate(clarification_history, 1):
            history_text += (
                f"### Pytanie {i}: {exchange.question}\n"
                f"### Odpowiedź: {exchange.user_answer}\n\n"
            )
        return base + history_text

    return base
```

---

## 5. Względy Bezpieczeństwa i Izolacji

### 5.1 Izolacja kluczy API — Orkiestrator jako jedyny strażnik

```
┌─────────────────────────────────────────────────────┐
│ OrchestratorService (Python runtime)                │
│  ├── OpenRouterLLMService                           │
│  │    └── OPENROUTER_API_KEY (z .env.agent)         │ ← Klucz żyje WYŁĄCZNIE tutaj
│  ├── CodingAgentService                             │
│  │    └── konsumuje LLMService (brak klucza)        │
│  ├── GatekeeperService                              │
│  │    └── konsumuje LLMService (brak klucza)        │
│  ├── OfflineExecutionManager                        │
│  │    └── env = {} (sandbox bez kluczy)             │
│  └── GitManager                                     │
│       └── subprocess z ograniczonymi zmiennymi       │
└─────────────────────────────────────────────────────┘
```

### 5.2 Ochrona przed Prompt Injection na poziomie Orkiestratora

| Wektor ataku | Mitigacja |
|---|---|
| Złośliwy task.md z instrukcjami przejęcia systemu | `result_type=OrchestratorEvaluation` — output ograniczony do `is_actionable`, `clarification_question`, `execution_plan`. Brak pola na arbitralne komendy. |
| Path traversal w `execution_plan.file_path` | Walidacja `validate_file_path` przed delegacją do Codera (guard z `src/utils/path_validator.py`). |
| Próba zaplanowania modyfikacji `.env.agent` | Prompt systemowy explicite zabrania. Dodatkowo: blacklista ścieżek chronionych w walidacji. |

### 5.3 Blacklista chronionych ścieżek

```python
PROTECTED_PATHS = [
    ".env", ".env.agent", ".git/", ".gitignore",
    "node_modules/", "__pycache__/", ".venv/",
]

def validate_plan_security(execution_plan: List[FileAction], project_root: str) -> None:
    """Sprawdza, czy plan nie modyfikuje chronionych ścieżek."""
    for action in execution_plan:
        for protected in PROTECTED_PATHS:
            if action.file_path.startswith(protected) or action.file_path.endswith(protected):
                raise SecurityError(
                    f"Plan próbuje modyfikować chroniony plik: '{action.file_path}'"
                )
        validate_file_path(action.file_path, project_root)
```

---

## 6. Obsługa Błędów i Fail-Safe

### 6.1 Hierarchia błędów Orkiestratora

```
OrchestratorService.run()
    │
    ├── [WALIDACJA] Dirty Working Tree
    │       → GitDirtyWorkingTreeError → abort natychmiastowy (CLI error)
    │
    ├── [WALIDACJA] Brak .env.agent / klucza API
    │       → ValueError → abort natychmiastowy (CLI error)
    │
    ├── [PLANOWANIE] LLM → OrchestratorEvaluation
    │       ├── pydantic.ValidationError (halucynacja formatu)
    │       │       → retry w ramach max_clarification_rounds
    │       └── openai.APIError (sieć)
    │               → retry przez tenacity (http_max_retries)
    │
    ├── [KLARYFIKACJA] Wyczerpanie rund
    │       → FAIL_SAFE_TRIGGERED → abort z trace
    │
    ├── [HITL] Odrzucenie planu (N)
    │       → FAIL_SAFE_TRIGGERED → abort z trace
    │
    ├── [DELEGACJA] Pętla Coder→Gatekeeper
    │       └── BudgetExhaustedError
    │               → FAIL_SAFE_TRIGGERED → branch zachowany
    │
    └── [GIT] Błąd operacji Git
            → Trace log + abort (branch zachowany w stanie bieżącym)
```

### 6.2 Separacja budżetów — widok z poziomu Orkiestratora

```
┌───────────────────────────────────────────────────────────┐
│ max_clarification_rounds = 3  (Orkiestrator)              │
│ Niezależny od budżetu LLM.                                │
│ Konsumowane WYŁĄCZNIE przez:                              │
│ • LLM zwraca is_actionable=False → pytanie w CLI          │
│ • ValidationError przy parsowaniu OrchestratorEvaluation   │
├───────────────────────────────────────────────────────────┤
│ task_budget_retries = 3  (per FileAction)                  │
│ Konsumowane WYŁĄCZNIE przez:                              │
│ • GatekeeperReview.is_approved == False                    │
│ • ValidationError przy parsowaniu CodingAgentResult        │
│ • ValidationError przy parsowaniu GatekeeperReview         │
│ • ValueError (niezgodność ścieżki pliku)                  │
├───────────────────────────────────────────────────────────┤
│ http_max_retries = 3  (OpenRouterLLMService)              │
│ Niezależny. Konsumowane wyłącznie przez błędy sieciowe.   │
├───────────────────────────────────────────────────────────┤
│ subprocess_timeout = 20s  (OEM)                           │
│ Niezależny. Kill-switch per subprocess.                    │
└───────────────────────────────────────────────────────────┘
```

> **Strategia retry przy `ValidationError`**: Każdy `ValidationError` (zarówno z Codera jak i Bramkarza) konsumuje jedną iterację `task_budget_retries` i restartuje **pełny** cykl Coder→OEM→Gatekeeper. Rationale: ponowne wywołanie tego samego sub-agenta z identycznym wejściem jest mało prawdopodobne do rozwiązania halucynacji formatu — nowe wejście (od Codera) daje Bramkarzowi szansę na inną odpowiedź.

### 6.3 Logowanie do Execution Trace Log

Orkiestrator generuje wpisy o formatach:
```
"[ORCHESTRATOR] Planowanie rozpoczęte. Model: google/gemini-2.5-pro"
"[ORCHESTRATOR] LLM response: is_actionable=True, plan: 2 FileActions"
"[ORCHESTRATOR] CLARIFICATION: 'Który plik zawiera funkcję calculate_total?'"
"[ORCHESTRATOR] User odpowiedział: 'src/utils/math.py'"
"[ORCHESTRATOR] Plan zatwierdzony przez użytkownika (Y)."
"[ORCHESTRATOR] Rozpoczynanie FileAction 1/2: MODIFY src/utils/math.py"
"[CODER] Attempt 1/3 for src/utils/math.py (MODIFY)"
"[GATEKEEPER] APPROVED (attempt 1): ..."
"[ORCHESTRATOR] FileAction 1/2 zakończona sukcesem."
"[ORCHESTRATOR] Git: commit na branch fixy/task-001."
"[ORCHESTRATOR] Diff prezentowany użytkownikowi. Czekam na Y/N."
"[ORCHESTRATOR] Użytkownik zatwierdził commit (Y). Zadanie zakończone."
```

---

## 7. Etapy Wdrożenia

### Krok 1: Rozszerzenie modeli Pydantic (`src/models.py`)

**Plik**: `src/models.py`

Dodanie nowych modeli DTO:
- `OrchestratorInput` — wejściowy payload z CLI (sekcja 2.2).
- `ClarificationExchange` — zapis rundy klaryfikacyjnej (sekcja 2.3).
- `OrchestratorConfig` — konfiguracja Orkiestratora (sekcja 2.4).

**Sprawdzenie**:
- `OrchestratorInput` poprawnie serializuje się do JSON (`model_dump_json()`).
- Walidacja Pydantic odrzuca wejście bez `task` lub `project_root`.
- `OrchestratorConfig.max_clarification_rounds` ma domyślną wartość 3.

---

### Krok 2: Budowa promptów systemowych (`src/agents/prompts/orchestrator_prompts.py`)

**Plik**: `src/agents/prompts/orchestrator_prompts.py`

Utworzenie stałych:
- `ORCHESTRATOR_SYSTEM_PROMPT` — reguły planowania, klaryfikacji, bezpieczeństwa (sekcja 4.1).
- `build_orchestrator_system_message()` — helper budujący system_message z kontekstem AST (sekcja 4.2).
- `build_planning_user_message()` — helper budujący user_message z historią klaryfikacji (sekcja 4.3).

**Sprawdzenie**:
- Prompt nie zawiera placeholder'ów — jest kompletny.
- Długość prompta bazowego mieści się w < 600 tokenów.
- `build_orchestrator_system_message` poprawnie formatuje kontekst AST.

---

### Krok 3: Definicja interfejsu CLI callback (`src/agents/cli_protocol.py`)

**Plik**: `src/agents/cli_protocol.py`

Definicja `Protocol` (interfejsu) do interakcji Orkiestratora z CLI:

```python
from typing import Protocol, List

class CLICallbackProtocol(Protocol):
    async def display_plan(self, plan: List[FileAction]) -> None: ...
    async def ask_approval(self, prompt: str) -> bool: ...
    async def ask_clarification(self, question: str) -> str: ...
    async def display_diff(self, diff: str) -> None: ...
    async def display_trace(self, trace: ExecutionTraceLog) -> None: ...
    async def display_error(self, message: str) -> None: ...
```

Taka separacja pozwala Orkiestratorowi być testowanym z mock'owym CLI.

**Sprawdzenie**:
- Interfejs jest kompletny dla wszystkich punktów HITL.
- Brak zależności od konkretnej implementacji CLI (czysta abstrakcja).

---

### Krok 4: Implementacja `OrchestratorService` — szkielet (`src/agents/orchestrator.py`)

**Plik**: `src/agents/orchestrator.py`

Klasa z:
1. Konstruktorem przyjmującym wszystkie zależności (DI).
2. Metodą publiczną `async run(orchestrator_input, cli_callback) -> ExecutionTraceLog`.
3. Prywatnymi metodami:
   - `_initialize_trace()` — tworzy `ExecutionTraceLog`.
   - `_validate_prerequisites()` — Git dirty check, .env.agent check.
   - `_plan()` — wywołanie LLM z `result_type=OrchestratorEvaluation`.
   - `_handle_clarification()` — pętla klaryfikacji (HITL).
   - `_present_plan_for_approval()` — HITL zatwierdzenie planu.
   - `_execute_file_action()` — pętla Coder→OEM→Gatekeeper.
   - `_finalize()` — Git commit + diff + HITL końcowy.

**Sprawdzenie**:
- Unit test: plan `is_actionable=True` → bezpośrednie zatwierdzenie → delegacja.
- Unit test: plan `is_actionable=False` → klaryfikacja → ponowne planowanie.
- Unit test: użytkownik odrzuca plan (N) → `FAIL_SAFE_TRIGGERED`.

---

### Krok 5: Implementacja fazy planowania (`_plan`)

**Plik**: `src/agents/orchestrator.py`

Metoda `_plan()`:
1. Budowa `system_message` z `build_orchestrator_system_message(minimized_contexts)`.
2. Budowa `user_message` z `build_planning_user_message(task, clarification_history)`.
3. Wywołanie `llm_service.generate_structured_response(result_type=OrchestratorEvaluation)`.
4. Walidacja planu: `validate_plan_security(execution_plan, project_root)`.
5. Trace logging.

**Sprawdzenie**:
- Test z `TestModel`: symulacja `is_actionable=True` z 2 FileActions.
- Test z `TestModel`: symulacja `is_actionable=False` z pytaniem.
- Test: Path traversal w planie → `SecurityError`.

---

### Krok 6: Implementacja trybu klaryfikacji (`_handle_clarification`)

**Plik**: `src/agents/orchestrator.py`

Metoda `_handle_clarification()`:
1. Pętla do `max_clarification_rounds`.
2. Wyświetlenie pytania w CLI (`cli_callback.ask_clarification`).
3. Zapis odpowiedzi w `ClarificationExchange`.
4. Ponowne wywołanie `_plan()` z wzbogaconym kontekstem.
5. Jeśli wyczerpano rundy → `FAIL_SAFE_TRIGGERED`.

**Sprawdzenie**:
- Test: 1 runda klaryfikacji → sukces na 2. próbie.
- Test: 3 rundy klaryfikacji → wyczerpanie → abort.
- Test: trace log zawiera pełną historię klaryfikacji.

---

### Krok 7: Implementacja pętli wykonawczej (`_execute_file_action`)

**Plik**: `src/agents/orchestrator.py`

Pełna implementacja metody z sekcji 3.3:
- Montaż `CoderAgentInput` z opcjonalnym feedbackiem Gatekeepera.
- Delegacja do `CodingAgentService.generate_code()`.
- OEM: zapis, formatter, testy.
- Delegacja do `GatekeeperService.review()`.
- Obsługa approve/reject/fail-safe.
- Model switching (Pro → Flash → Pro).
- Obsługa `ActionType.DELETE` jako fast-path bez LLM (deterministyczny).

**Sprawdzenie**:
- Integration test: pełny cykl Coder→OEM→Gatekeeper (z mock'ami serwisów).
- Test: approve z pierwszej próby → 0 retry.
- Test: 2 odrzucenia + 1 approve → 2 retry.
- Test: 3 odrzucenia → `BudgetExhaustedError`.
- Test: DELETE → brak wywołania LLM.

---

### Krok 8: Implementacja finalizacji (`_finalize`)

**Plik**: `src/agents/orchestrator.py`

Metoda `_finalize()`:
1. Git Manager: commit wszystkich zmian na branchu `fixy/task-XXX`.
2. Git Manager: generacja pełnego diff'u.
3. CLI: prezentacja diff'u użytkownikowi.
4. CLI: `Y/N` — zatwierdzenie commitu.
5. Aktualizacja `ExecutionTraceLog.final_status = SUCCESS`.
6. Zapis trace log na dysk (np. `execution-trace-<timestamp>.json`).

**Sprawdzenie**:
- Test: zatwierdzenie (Y) → `SUCCESS`.
- Test: odrzucenie (N) → branch zachowany, status `FAIL_SAFE_TRIGGERED`.
- Test: trace log zawiera pełną historię zdarzeń.

---

### Krok 9: Walidacja bezpieczeństwa planu (`src/utils/plan_validator.py`)

**Plik**: `src/utils/plan_validator.py`

Funkcje:
- `validate_plan_security()` — blacklista chronionych ścieżek (sekcja 5.3).
- `validate_plan_consistency()` — sprawdzenie, że pliki z planu istnieją (dla MODIFY) lub nie istnieją (dla CREATE).

**Sprawdzenie**:
- Test: plan z `.env.agent` → `SecurityError`.
- Test: plan z `../../etc/passwd` → `SecurityError`.
- Test: plan MODIFY z nieistniejącym plikiem → warning w trace.

---

### Krok 10: Testy jednostkowe i integracyjne

**Plik**: `tests/test_orchestrator.py`

1. **Test planowania** (`TestModel`): `is_actionable=True` → poprawne `execution_plan`.
2. **Test klaryfikacji**: `is_actionable=False` → pytanie → odpowiedź → retry → sukces.
3. **Test HITL odrzucenia**: plan wyświetlony → użytkownik mówi N → abort.
4. **Test pętli wykonawczej**: 2 FileActions → 2 cykle Coder→Gatekeeper.
5. **Test fail-safe**: budżet retry wyczerpany → `BudgetExhaustedError`.
6. **Test security**: path traversal w planie → `SecurityError`.
7. **Test dirty working tree**: Git dirty → natychmiastowy abort.
8. **Test trace log**: pełna ścieżka audytu od planowania do commitu.
9. **Test model switching**: weryfikacja że Gatekeeper używa Flash, Coder używa Pro.
10. **Test DELETE fast-path**: DELETE bez LLM.

---

## Podsumowanie Pliku Projektu

```
src/
├── models.py                          # + OrchestratorInput, ClarificationExchange,
│                                      #   OrchestratorConfig
├── exceptions.py                      # + BudgetExhaustedError, SecurityError,
│                                      #   GitDirtyWorkingTreeError (NEW jeśli brak)
├── agents/
│   ├── __init__.py
│   ├── orchestrator.py                # OrchestratorService (NEW — główny komponent)
│   ├── cli_protocol.py               # CLICallbackProtocol (NEW)
│   ├── coder.py                       # (bez zmian — konsumowany)
│   ├── gatekeeper.py                  # (bez zmian — konsumowany)
│   └── prompts/
│       ├── __init__.py
│       ├── orchestrator_prompts.py    # ORCHESTRATOR_SYSTEM_PROMPT + helpery (NEW)
│       ├── coder_prompts.py           # (bez zmian)
│       └── gatekeeper_prompts.py      # (bez zmian)
├── utils/
│   ├── __init__.py
│   ├── path_validator.py              # (bez zmian — konsumowany)
│   └── plan_validator.py              # validate_plan_security (NEW)
├── services/
│   ├── openrouter_service.py          # (bez zmian — konsumowany)
│   ├── execution.py                   # (OEM — bez zmian, konsumowany)
│   └── git_ops.py                     # (Git Manager — bez zmian, konsumowany)
tests/
├── test_orchestrator.py               # Unit + integration tests (NEW)
```
