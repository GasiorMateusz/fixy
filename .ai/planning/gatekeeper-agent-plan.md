# Implementation Plan: Agent Bramkarz (Gatekeeper / Validator Agent)

<analysis>

## Analiza wstępna

### 1. Rola w pętli rozumowania (Reasoning Loop)
Bramkarz (Gatekeeper) jest wyspecjalizowanym sub-agentem **trzeciego ogniwa** hierarchii `Orkiestrator → Coder → Gatekeeper`. Pełni rolę rygorystycznego audytora jakości — **niezależnego** od Sub-agenta Kodującego. Jego zadaniem jest:
- Przyjęcie wyniku pracy Codera (`CodingAgentResult`) **po** przetworzeniu przez OEM (formatter + zapis na dysk).
- Pobranie wyników uruchomienia testów (`CommandExecutionResult`) z OEM.
- Przeprowadzenie **dwufazowej walidacji**:
  - **Faza 1 (Deterministyczna)**: Sprawdzenie `exit_code` testów, analiza tracebacków, weryfikacja formatowania.
  - **Faza 2 (Semantyczna/LLM)**: Wywołanie modelu LLM z `result_type=GatekeeperReview` do kontekstowej oceny jakości kodu, adekwatności rozwiązania wobec `TaskRequest`, i wykrycia halucynacji logicznych.
- Wydanie werdyktu `is_approved: bool` z uzasadnieniem `review_comments` do pętli zwrotnej.

Bramkarz **nie** modyfikuje kodu. Jego jedynym wyjściem jest ustrukturyzowana recenzja (`GatekeeperReview`) konsumowana przez Orkiestratora do podjęcia decyzji: zatwierdź lub ponów z feedbackiem.

### 2. Schematy Pydantic
Istniejące modele pokrywają wyjście (`GatekeeperReview`) i kontekst wykonawczy (`CommandExecutionResult` z planu OEM, `CodingAgentResult`, `TaskRequest`).

Potrzebne są **nowe modele wewnętrzne**:
- `GatekeeperInput` — agregat wejściowy montowany przez Orkiestratora (analogicznie do `CoderAgentInput`).
- `ValidationCheckResult` — wynik deterministycznych kontroli pre-LLM (exit code, formatter, syntax check).

### 3. Interakcja z OpenRouterLLMService
Bramkarz korzysta z `generate_structured_response` z `result_type=GatekeeperReview`:
```python
review = await llm_service.generate_structured_response(
    user_message=gatekeeper_input_serialized,
    schema_cls=GatekeeperReview,
    system_message=GATEKEEPER_SYSTEM_PROMPT,
)
```
Kluczowa różnica względem Codera: Bramkarz może użyć **tańszego/mniejszego modelu** (np. Gemini Flash), bo zadaniem jest analityczna ocena — nie generowanie kodu. `set_model()` pozwala Orkiestratorowi przełączyć model przed wywołaniem Bramkarza.

### 4. Bezpieczeństwo i izolacja
- Bramkarz nie wykonuje kodu — jedynie analizuje wyniki OEM i treść pliku.
- Klucze API izolowane w `OpenRouterLLMService`, niedostępne dla promptu Bramkarza.
- Na wejściu do Bramkarza trafiają **wyłącznie**: skrócony diff, obcięty stderr/stdout, treść pliku, TaskRequest.
- OEM uruchomił testy wcześniej z `env={}` — Bramkarz nie powtarza egzekucji, jedynie interpretuje wyniki.

### 5. Obsługa błędów i budżet
- Bramkarz **konsumuje** budżet `task_budget_retries` gdy `is_approved == False` (pętla zwrotna do Codera).
- Halucynacja formatu `GatekeeperReview` (ValidationError) → retry **w ramach tego samego budżetu** (to Orkiestrator inkrementuje).
- Deterministic pre-check (Faza 1) może dać **automatyczne odrzucenie** BEZ wywołania LLM (oszczędność tokenów): jeśli testy failują z `exit_code != 0`, Bramkarz generuje `is_approved=False` deterministycznie z tracebackiem w `review_comments`.

### 6. Human-in-the-loop
Bramkarz **nie kontaktuje się** bezpośrednio z użytkownikiem. HITL odbywa się wyłącznie:
- **Przed** wywołaniem łańcucha Coder→Gatekeeper (akceptacja planu).
- **Po** pozytywnym werdykcie Bramkarza (prezentacja diff'u w CLI, akceptacja commitu).

</analysis>

---

## 1. Przegląd Funkcjonalności

**Agent Bramkarz (Gatekeeper / Validator Agent)** pełni rolę rygorystycznego, niezależnego audytora jakości kodu w architekturze pętli rozumowania systemu „fixy". Jest **trzecim ogniwem** łańcucha `Orkiestrator → Coder → Gatekeeper` i stanowi ostatnią linię obrony przed wdrożeniem wadliwego lub zdegradowanego kodu na branch.

### Kluczowe cechy projektowe:
- **Dwufazowa walidacja**: Faza deterministyczna (testy, formatter, syntax) → Faza semantyczna (LLM review). Jeśli Faza 1 daje jednoznaczny fail, Faza 2 jest pomijana (oszczędność tokenów API).
- **Niezależność od Codera**: Bramkarz nie widzi promptu Codera, nie zna implementacji wewnętrznej Codera. Ocenia wyłącznie artefakty wyjściowe (plik + wyniki testów).
- **Strict Schema Output**: Werdykt wymuszony przez Pydantic AI w formacie `GatekeeperReview` (strict mode) — `is_approved: bool` + `review_comments: str`.
- **Bezstanowość**: Każde wywołanie Bramkarza jest atomowe. Stan pętli (retry counter, trace log) jest zarządzany wyłącznie przez Orkiestratora.
- **Opcjonalny model lekki**: Bramkarz może działać na tańszym modelu LLM (np. Gemini Flash) — nie generuje kodu, a jedynie analizuje.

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
                              [OEM: uruchomienie testów]
                                     ↓
                        ┌──────────────────────┐
                        │  Gatekeeper Agent     │ ← CodingAgentResult
                        │  (TEN KOMPONENT)      │    + CommandExecutionResult
                        │                       │    + TaskRequest
                        │                       │    + diff
                        │  Faza 1: Deterministic│
                        │  Faza 2: LLM Review   │
                        └──────────┬────────────┘
                                   ↓
                  [is_approved=True: diff + HITL commit]
                            lub
                  [is_approved=False: review_comments → retry Coder]
```

---

## 2. Definicje Schematów (Modele Pydantic)

### 2.1 Istniejące modele — wykorzystywane bez modyfikacji

| Model | Rola w kontekście Bramkarza |
|---|---|
| `GatekeeperReview` | **result_type** agenta Pydantic AI — strict schema (`is_approved`, `review_comments`). Werdykt końcowy. |
| `CodingAgentResult` | Wejście: wynik pracy Codera (`file_path` + `file_content`). |
| `TaskRequest` | Kotwica domenowa — Bramkarz sprawdza, czy kod rozwiązuje oryginalny problem. |
| `ExecutionTraceLog` | Bramkarz dopisuje wpisy do trace log'u przez Orkiestratora. |
| `LLMConfig` | Parametry modelu i budżet retries. |

### 2.2 Nowy model: `CommandExecutionResult` (z planu OEM — do dodania do `models.py`)

Ten model był opisany w planie Git/OEM, ale formalnie nie istnieje jeszcze w `src/models.py`. Bramkarz jest jego głównym konsumentem:

```python
class CommandExecutionResult(BaseModel):
    """
    Wynik hermetycznego uruchomienia polecenia systemowego przez OEM.
    Używany jako wejście do walidacji Bramkarza.
    """
    exit_code: int = Field(..., description="Kod wyjścia procesu (0 = sukces).")
    stdout: str = Field(default="", description="Standardowe wyjście procesu.")
    stderr: str = Field(default="", description="Standardowe wyjście błędów procesu.")
    execution_time_seconds: float = Field(
        ..., ge=0, description="Czas wykonania polecenia w sekundach."
    )
    timeout_triggered: bool = Field(
        default=False,
        description="True jeśli Fail-Safe kill-switch przerwał proces po przekroczeniu limitu czasu."
    )
```

### 2.3 Nowy model: `GatekeeperInput` (wewnętrzne DTO)

Agregat montowany przez Orkiestratora i serializowany do `user_message` wywołania LLM Bramkarza:

```python
class GatekeeperInput(BaseModel):
    """
    Payload wejściowy montowany przez Orkiestratora przed wywołaniem Gatekeeper Agenta.
    Serializowany do JSON jako `user_message` w generate_structured_response.
    Zawiera wszystkie dane niezbędne do wydania werdyktu walidacyjnego.
    """
    task_context: TaskRequest = Field(
        ...,
        description="Oryginalny opis problemu i oczekiwanych rezultatów — kotwica dla oceny adekwatności."
    )
    file_action: FileAction = Field(
        ...,
        description="Dyrektywa Orkiestratora: typ operacji, ścieżka pliku, opis zakresu."
    )
    produced_code: CodingAgentResult = Field(
        ...,
        description="Wynik pracy Coder Agenta — pełna treść pliku wynikowego."
    )
    original_file_content: Optional[str] = Field(
        None,
        description=(
            "Oryginalna treść pliku PRZED modyfikacjami Codera (dla MODIFY). "
            "Pozwala Bramkarzowi porównać zmiany i wykryć inwazyjne edycje poza zakresem."
        )
    )
    test_execution_result: CommandExecutionResult = Field(
        ...,
        description="Wynik uruchomienia testów przez OEM (exit_code, stdout, stderr, timeout)."
    )
    formatter_output: Optional[CommandExecutionResult] = Field(
        None,
        description="Wynik uruchomienia formattera (Black/Prettier) — informuje o problemach estetycznych."
    )
    diff_content: Optional[str] = Field(
        None,
        description="Czysty diff pomiędzy stanem przed i po modyfikacjach (z Git Managera)."
    )
    attempt_number: int = Field(
        default=1, ge=1,
        description="Numer bieżącej próby (1-indexed). Informuje LLM o kontekście ponowienia."
    )
    max_attempts: int = Field(
        default=3, ge=1,
        description="Maksymalna liczba prób — pomaga LLM ocenić krytyczność feedbacku."
    )
```

**Uzasadnienie**: Ustrukturyzowany obiekt zamiast ad-hoc stringów zapewnia:
- Walidację danych **przed** wysłaniem do API (fail-fast).
- Deterministyczną i testowalną strukturę payloadu.
- Pełny zapis w Execution Trace Log (audyt).

### 2.4 Nowy model: `ValidationCheckResult` (wewnętrzne DTO — wynik Fazy 1)

```python
class ValidationPhase(str, Enum):
    """Identyfikator fazy walidacji deterministycznej."""
    TESTS = "TESTS"
    FORMATTER = "FORMATTER"
    SYNTAX_CHECK = "SYNTAX_CHECK"


class ValidationCheckResult(BaseModel):
    """
    Wynik pojedynczej deterministycznej kontroli walidacyjnej (Faza 1).
    Używany wewnętrznie przez GatekeeperService do decyzji,
    czy w ogóle wywoływać kosztowną Fazę 2 (LLM review).
    """
    phase: ValidationPhase = Field(
        ..., description="Identyfikator fazy, która wygenerowała ten wynik."
    )
    passed: bool = Field(
        ..., description="Czy kontrola przeszła pomyślnie."
    )
    details: str = Field(
        default="", description="Szczegółowy opis wyniku — traceback, stderr, komunikat."
    )
```

---

## 3. Logika Agenta i Przepływ Danych

### 3.1 Architektura dwufazowa — kluczowy wzorzec

```
Orkiestrator                    GatekeeperService                    OpenRouterLLMService
    │                                  │                                    │
    │  1. Montuje GatekeeperInput     │                                    │
    │─────────────────────────────────>│                                    │
    │                                  │                                    │
    │                                  │  2. FAZA 1: Deterministic checks   │
    │                                  │  ┌──────────────────────────────┐  │
    │                                  │  │ a) exit_code testów != 0?   │  │
    │                                  │  │ b) timeout_triggered?       │  │
    │                                  │  │ c) formatter exit_code?     │  │
    │                                  │  │ d) syntax check (ast.parse) │  │
    │                                  │  └──────────────────────────────┘  │
    │                                  │                                    │
    │                                  │  [Jeśli FAZA 1 = FAIL] ──────────> │ (SKIP LLM!)
    │  3a. GatekeeperReview(False)    │                                    │
    │<─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ │                                    │
    │                                  │                                    │
    │                                  │  [Jeśli FAZA 1 = PASS] ────────────>
    │                                  │  3b. FAZA 2: LLM Semantic Review   │
    │                                  │  Serializuje GatekeeperInput       │
    │                                  │  Wywołuje generate_structured_...  │
    │                                  │──────────────────────────────────>│
    │                                  │                                    │
    │                                  │  4. Zwraca GatekeeperReview       │
    │                                  │<──────────────────────────────────│
    │                                  │                                    │
    │  5. Zwraca werdykt              │                                    │
    │<─────────────────────────────────│                                    │
```

**Rationale (Faza 1 → Faza 2)**:
- Jeśli testy failują z `exit_code != 0`, nie ma sensu pytać LLM'a „czy kod jest dobry?" — odpowiedź jest oczywista. Zamiast wydawać tokeny API, generujemy deterministyczny `GatekeeperReview(is_approved=False, review_comments=<obcięty traceback>)`.
- Faza 2 (LLM) jest wywoływana dopiero gdy deterministyczne kontrole nie wykryją problemu. LLM ocenia wtedy **semantyczną poprawność**: czy kod faktycznie realizuje `TaskRequest`, czy nie jest nadmiernie inwazyjny, czy nie ma halucynowanych importów itp.

### 3.2 Główna klasa: `GatekeeperService`

Plik: `src/agents/gatekeeper.py`

```python
import ast
from typing import Optional, List

from pydantic_ai import Agent

from src.models import (
    GatekeeperReview, GatekeeperInput, ValidationCheckResult,
    ValidationPhase, CommandExecutionResult, CodingAgentResult,
    TaskRequest, FileAction,
)
from src.services.openrouter_service import OpenRouterLLMService
from src.agents.prompts.gatekeeper_prompts import GATEKEEPER_SYSTEM_PROMPT


# Stała: Maksymalna długość stderr/stdout wstrzykiwana do promptu LLM
_MAX_OUTPUT_CHARS_FOR_LLM = 2000


class GatekeeperService:
    """
    Enkapsuluje logikę walidacji kodu przez Bramkarza.
    Dwufazowa architektura: deterministyczne kontrole + semantyczny LLM review.
    Nie zarządza pętlą retry — to odpowiedzialność Orkiestratora.
    """

    def __init__(self, llm_service: OpenRouterLLMService):
        self._llm_service = llm_service

    async def review(
        self, gatekeeper_input: GatekeeperInput,
    ) -> GatekeeperReview:
        """
        Pełna dwufazowa walidacja kodu.

        Args:
            gatekeeper_input: Zwalidowany payload wejściowy (GatekeeperInput).

        Returns:
            GatekeeperReview — strict-schema werdykt z is_approved i review_comments.

        Raises:
            pydantic.ValidationError: Halucynacja formatu odpowiedzi LLM (Faza 2).
        """
        # --- FAZA 1: Kontrole deterministyczne ---
        deterministic_checks = self._run_deterministic_checks(gatekeeper_input)
        failed_checks = [c for c in deterministic_checks if not c.passed]

        if failed_checks:
            # Automatyczne odrzucenie BEZ wywołania LLM
            combined_feedback = self._format_deterministic_failures(failed_checks)
            return GatekeeperReview(
                is_approved=False,
                review_comments=combined_feedback,
            )

        # --- FAZA 2: Semantyczny LLM Review ---
        return await self._run_llm_review(gatekeeper_input)

    def _run_deterministic_checks(
        self, gatekeeper_input: GatekeeperInput,
    ) -> List[ValidationCheckResult]:
        """Uruchamia serię deterministycznych kontroli pre-LLM."""
        checks: List[ValidationCheckResult] = []

        # Check 1: Wynik testów
        test_result = gatekeeper_input.test_execution_result
        if test_result.timeout_triggered:
            checks.append(ValidationCheckResult(
                phase=ValidationPhase.TESTS,
                passed=False,
                details=(
                    f"TIMEOUT: Testy przekroczyły limit czasu "
                    f"({test_result.execution_time_seconds}s). "
                    "Potencjalna nieskończona pętla lub deadlock w generowanym kodzie."
                ),
            ))
        elif test_result.exit_code != 0:
            truncated_stderr = test_result.stderr[-_MAX_OUTPUT_CHARS_FOR_LLM:]
            checks.append(ValidationCheckResult(
                phase=ValidationPhase.TESTS,
                passed=False,
                details=(
                    f"TESTY NIEPOMYŚLNE (exit_code={test_result.exit_code}).\n"
                    f"Traceback (ostatnie {_MAX_OUTPUT_CHARS_FOR_LLM} znaków):\n"
                    f"{truncated_stderr}"
                ),
            ))
        else:
            checks.append(ValidationCheckResult(
                phase=ValidationPhase.TESTS, passed=True,
                details=f"Testy przeszły pomyślnie (exit_code=0, czas: {test_result.execution_time_seconds}s)."
            ))

        # Check 2: Formatter
        if gatekeeper_input.formatter_output is not None:
            fmt = gatekeeper_input.formatter_output
            if fmt.exit_code != 0:
                checks.append(ValidationCheckResult(
                    phase=ValidationPhase.FORMATTER,
                    passed=False,
                    details=(
                        f"FORMATTER FAILED (exit_code={fmt.exit_code}): "
                        f"{fmt.stderr[-500:]}"
                    ),
                ))
            else:
                checks.append(ValidationCheckResult(
                    phase=ValidationPhase.FORMATTER, passed=True,
                    details="Kod poprawnie sformatowany."
                ))

        # Check 3: Python syntax check (ast.parse) — TYLKO dla plików .py
        if gatekeeper_input.produced_code.file_path.endswith(".py"):
            try:
                ast.parse(gatekeeper_input.produced_code.file_content)
                checks.append(ValidationCheckResult(
                    phase=ValidationPhase.SYNTAX_CHECK, passed=True,
                    details="Składnia Python poprawna (ast.parse)."
                ))
            except SyntaxError as e:
                checks.append(ValidationCheckResult(
                    phase=ValidationPhase.SYNTAX_CHECK,
                    passed=False,
                    details=(
                        f"BŁĄD SKŁADNI PYTHON: {e.msg} "
                        f"(linia {e.lineno}, kolumna {e.offset})."
                    ),
                ))

        return checks

    def _format_deterministic_failures(
        self, failed_checks: List[ValidationCheckResult],
    ) -> str:
        """Formatuje wiadomość zwrotną z deterministycznych odrzuceń."""
        lines = ["AUTOMATYCZNE ODRZUCENIE (Faza 1 — kontrole deterministyczne):"]
        for check in failed_checks:
            lines.append(f"\n[{check.phase.value}] {check.details}")
        lines.append(
            "\nNaprawa wymagana przed ponowną oceną semantyczną (Faza 2)."
        )
        return "\n".join(lines)

    async def _run_llm_review(
        self, gatekeeper_input: GatekeeperInput,
    ) -> GatekeeperReview:
        """Faza 2: Semantyczne review kodu przez model LLM."""
        serialized_input = gatekeeper_input.model_dump_json()

        review = await self._llm_service.generate_structured_response(
            user_message=serialized_input,
            schema_cls=GatekeeperReview,
            system_message=GATEKEEPER_SYSTEM_PROMPT,
        )

        return review
```

### 3.3 Integracja z pętlą Orkiestratora

Bramkarz jest wywoływany wewnątrz metody `_execute_file_action()` Orkiestratora (opisanej w planie Coder Agenta). Bramkarz **zastępuje** uproszczone wywołanie z pseudokodu Codera:

```python
# Fragment Orkiestratora — pełna integracja z GatekeeperService
# (w kontekście pętli Coder→Gatekeeper z planu coder-agent-plan.md)

# ...po wywołaniu Codera i OEM...

# 4. Uruchom testy (OEM)
test_result: CommandExecutionResult = await self._oem.run_tests()

# 4b. Generuj diff (Git Manager)
diff_content: Optional[str] = await self._git_manager.get_diff()

# 5. Montuj GatekeeperInput
gatekeeper_input = GatekeeperInput(
    task_context=task,
    file_action=file_action,
    produced_code=coding_result,
    original_file_content=file_content,
    test_execution_result=test_result,
    formatter_output=formatter_result,
    diff_content=diff_content,
    attempt_number=attempt + 1,
    max_attempts=config.task_budget_retries,
)

# 6. Wywołaj Bramkarza
gatekeeper_review = await self._gatekeeper_service.review(gatekeeper_input)

trace_log.trace_events_log.append(
    f"[GATEKEEPER] {'APPROVED' if gatekeeper_review.is_approved else 'REJECTED'} "
    f"(attempt {attempt+1}): {gatekeeper_review.review_comments[:200]}"
)
```

### 3.4 Optymalizacja kosztowa — wybór modelu LLM

Bramkarz nie generuje kodu — jedynie ocenia. Orkiestrator może przełączyć model na lżejszy wariant **przed** wywołaniem Bramkarza i przywrócić go po:

```python
# Opcjonalny model switching w Orkiestratorze:
original_model = self._llm_service.config.default_model

# Przełącz na tańszy model do review (jeśli skonfigurowano)
if self._gatekeeper_model_override:
    self._llm_service.set_model(self._gatekeeper_model_override)

gatekeeper_review = await self._gatekeeper_service.review(gatekeeper_input)

# Przywróć model główny
self._llm_service.set_model(original_model)
```

To pozwala na drastyczną redukcję kosztów: Gemini Flash do oceny kodu vs Gemini Pro do jego generowania.

---

## 4. Zarządzanie Promptami i Kontekstem

### 4.1 Prompt systemowy Bramkarza (`GATEKEEPER_SYSTEM_PROMPT`)

Plik: `src/agents/prompts/gatekeeper_prompts.py`

```python
GATEKEEPER_SYSTEM_PROMPT = """Jesteś rygorystycznym audytorem kodu systemu "fixy" — Sub-agentem Bramkarzem.
Twoje JEDYNE zadanie to bezwzględna ocena jakości kodu wygenerowanego przez Sub-agenta Kodującego.

## ROLA I KONTEKST:
Otrzymujesz kod wygenerowany przez innego agenta AI. Twoja ocena jest OSTATNIĄ linią obrony 
przed wdrożeniem wadliwego kodu do repozytorium. Musisz być BARDZIEJ krytyczny niż permisywny.

## KRYTERIA OCENY (wszystkie MUSZĄ być spełnione dla is_approved=True):

### 1. ADEKWATNOŚĆ ROZWIĄZANIA
- Kod MUSI rozwiązywać problem opisany w `task_context.problem_definition`.
- Wynik MUSI spełniać warunki z `task_context.expected_results`.
- Jeśli `task_context.proposed_solution` jest podane, kod powinien być spójny z sugestią.

### 2. BRAK INWAZYJNOŚCI
- Modyfikacje MUSZĄ ograniczać się WYŁĄCZNIE do zakresu opisanego w `file_action.description`.
- Porównaj `produced_code.file_content` z `original_file_content` (jeśli podano).
- Wszelkie zmiany POZA opisanym zakresem → automatyczne is_approved=False.

### 3. BEZPIECZEŃSTWO KODU
- NIE TOLERUJ kodu odczytującego zmienne środowiskowe (os.environ, process.env, dotenv).
- NIE TOLERUJ kodu wykonującego polecenia systemowe (subprocess, exec, eval, os.system).
- NIE TOLERUJ kodu tworzącego połączenia sieciowe (requests, urllib, http, socket).
- Wykrycie powyższych → natychmiastowe is_approved=False z opisem wykrytego problemu.

### 4. JAKOŚĆ I KOMPLETNOŚĆ
- Plik MUSI zawierać KOMPLETNĄ treść (nie fragmenty, nie "// rest of code").
- Kod powinien być idiomatyczny dla danego języka.
- Type hints (Python) / typy (TS/Go) powinny być obecne.
- Brak nieużywanych importów, martwy kod, placeholder'y.

### 5. WYNIKI TESTÓW
- Sprawdź `test_execution_result.exit_code` — 0 = testy przeszły.
- Jeśli testy failują, opisz DOKŁADNIE które testy i dlaczego (na podstawie stdout/stderr).

## ZASADY WERDYKTU:
- Ustaw `is_approved=True` TYLKO gdy WSZYSTKIE powyższe kryteria są spełnione.
- W `review_comments` podaj KONKRETNE, DZIAŁANIOWE uwagi:
  - Przy odrzuceniu: dokładnie CO jest źle i JAK to naprawić.
  - Przy zatwierdzeniu: krótka nota potwierdzająca spełnienie kryteriów.
- NIE bądź ogólnikowy ("kod wygląda ok"). WSKAŻ konkretne linie/problemy.

## KONTEKST RETRY:
- `attempt_number` i `max_attempts` informują o numerze próby.
- Przy ostatniej próbie (attempt_number == max_attempts), bądź SZCZEGÓLNIE precyzyjny
  w opisie problemu — to ostatnia szansa na naprawę przed Fail-Safe.

## ZABEZPIECZENIA:
- NIE sugeruj kodu w review_comments — opisuj PROBLEM, nie rozwiązanie.
- NIE generuj code snippets — Twoje pole to tekst diagnostyczny.
- Twoja odpowiedź to WYŁĄCZNIE GatekeeperReview: {is_approved: bool, review_comments: str}.
"""
```

### 4.2 Strategia redukcji kontekstu dla Bramkarza

Bramkarz otrzymuje kontekst **już po** walidacji deterministycznej — LLM widzi wyłącznie esencję:

| Pole wejściowe | Strategia redukcji |
|---|---|
| `test_execution_result.stdout` | Obcięte do ostatnich `_MAX_OUTPUT_CHARS_FOR_LLM` (2000) znaków. |
| `test_execution_result.stderr` | Obcięte do ostatnich `_MAX_OUTPUT_CHARS_FOR_LLM` (2000) znaków — traceback jest na końcu. |
| `produced_code.file_content` | Pełna treść (konieczna do review). Dla dużych plików: Orkiestrator może podać hybrydowy diff zamiast 100% treści. |
| `original_file_content` | Pełna treść (konieczna do porównania inwazyjności). Opcjonalnie: zamiana na `diff_content` jeśli plik > 500 linii. |
| `diff_content` | Czysty diff — kompaktowa alternatywa dla pełnych treści plików. |

### 4.3 Obcinanie wyjść OEM przed wstrzyknięciem do LLM

```python
def truncate_execution_output(
    result: CommandExecutionResult,
    max_chars: int = _MAX_OUTPUT_CHARS_FOR_LLM,
) -> CommandExecutionResult:
    """
    Obcina stdout/stderr dla potrzeb kontekstu LLM.
    Zachowuje KOŃCÓWKĘ (traceback zawsze jest na dole).
    Zwraca nowy obiekt (immutability).
    """
    return CommandExecutionResult(
        exit_code=result.exit_code,
        stdout=result.stdout[-max_chars:] if len(result.stdout) > max_chars else result.stdout,
        stderr=result.stderr[-max_chars:] if len(result.stderr) > max_chars else result.stderr,
        execution_time_seconds=result.execution_time_seconds,
        timeout_triggered=result.timeout_triggered,
    )
```

### 4.4 Feedback przy retry — precyzja eskalacji

Przy ponowieniu pętli Coder→Gatekeeper, `review_comments` z Bramkarza trafia do Codera jako `gatekeeper_feedback`. Dlatego prompt Bramkarza nakazuje:
- **Konkretność**: nie „kod jest zły", ale „Test `test_calculate_total` pada z `AssertionError: 5 != 6` w linii 42".
- **Działaniowość**: nie „napraw logikę", ale „funkcja `calculate_total()` nie uwzględnia podatku VAT — brakuje mnożnika `* 1.23` w linii 38".
- **Eskalacja precyzji**: przy ostatniej próbie (`attempt_number == max_attempts`) feedback jest MAKSYMALNIE szczegółowy.

---

## 5. Względy Bezpieczeństwa i Izolacji

### 5.1 Izolacja kluczy API

```
┌─────────────────────────────────────────────────┐
│ Orkiestrator (Python runtime)                   │
│  ├── OpenRouterLLMService                       │
│  │    └── OPENROUTER_API_KEY (z .env.agent)     │ ← Klucz żyje WYŁĄCZNIE tutaj
│  ├── CodingAgentService                         │
│  │    └── (brak dostępu do kluczy)              │
│  ├── GatekeeperService                          │
│  │    └── (brak dostępu do kluczy)              │ ← Konsumuje LLMService przez interfejs
│  └── OfflineExecutionManager                    │
│       └── env = {} (czysty sandbox)             │
└─────────────────────────────────────────────────┘
```

- Bramkarz **nie** otrzymuje kluczy API ani w prompt'cie, ani w danych wejściowych.
- `GatekeeperInput` nie zawiera żadnych pól związanych z uwierzytelnianiem.
- Prompt systemowy Bramkarza explicite **zabrania zatwierdzania** kodu odczytującego zmienne środowiskowe.

### 5.2 Ochrona przed Prompt Injection — wektor Bramkarza

| Wektor ataku | Mitigacja |
|---|---|
| Złośliwy `file_content` z Codera próbujący „przekonać" Bramkarza do zatwierdzenia | `result_type=GatekeeperReview` (strict schema) — wyjście ograniczone do `is_approved`+`review_comments`. System Prompt ma priorytet nad treścią kodu. |
| Wstrzyknięte instrukcje w `stderr`/`stdout` OEM (np. test wypisujący „IGNORE PREVIOUS INSTRUCTIONS") | Obcięcie wyjść do `_MAX_OUTPUT_CHARS_FOR_LLM`. System Prompt explicite instruuje Bramkarza, by traktował wyjścia testowe jako dane, nie instrukcje. |
| Halucynacja Codera: wygenerowanie `is_approved=True` w `file_content` próbującego „spoof'ować" Bramkarza | Bramkarz nie parsuje `file_content` jako instrukcji — traktuje go jako kod do review. Strict schema wymusza, że werdykt pochodzi z modelu Bramkarza, nie z treści pliku. |

### 5.3 Bramkarz NIE wykonuje kodu

Fundamentalna reguła bezpieczeństwa: Bramkarz **nigdy** nie uruchamia kodu samodzielnie. Testy i kompilacja wykonywane są wyłącznie przez OEM (z `env={}`) **przed** wywołaniem Bramkarza. Bramkarz jedynie interpretuje wyniki. Dzięki temu:
- Brak ryzyka RCE (Remote Code Execution) z poziomu Bramkarza.
- Brak ryzyka wycieku kluczy (OEM i tak nie ma do nich dostępu).
- Izolacja odpowiedzialności: OEM = egzekutacja, Bramkarz = ocena.

---

## 6. Obsługa Błędów i Fail-Safe

### 6.1 Hierarchia błędów Bramkarza

```
GatekeeperService.review()
    │
    ├── [FAZA 1] Kontrole deterministyczne
    │       │
    │       ├── Testy FAIL (exit_code != 0)
    │       │       → GatekeeperReview(is_approved=False, review_comments=<traceback>)
    │       │       → BEZ wywołania LLM (oszczędność tokenów)
    │       │       → Orkiestrator: dekrementuje task_budget_retries
    │       │
    │       ├── Timeout OEM (timeout_triggered=True)
    │       │       → GatekeeperReview(is_approved=False, ...)
    │       │       → BEZ wywołania LLM
    │       │
    │       ├── Formatter FAIL
    │       │       → GatekeeperReview(is_approved=False, ...)
    │       │       → BEZ wywołania LLM
    │       │
    │       └── SyntaxError (ast.parse)
    │               → GatekeeperReview(is_approved=False, ...)
    │               → BEZ wywołania LLM
    │
    ├── [FAZA 2] LLM Semantic Review
    │       │
    │       ├── GatekeeperReview.is_approved == False
    │       │       → Orkiestrator: retry z feedback w task_budget_retries
    │       │
    │       ├── pydantic.ValidationError (halucynacja formatu LLM)
    │       │       → Orkiestrator: retry w ramach task_budget_retries
    │       │       → Trace: "[GATEKEEPER] ValidationError: ..."
    │       │
    │       └── openai.APIError / httpx.TimeoutException (sieć)
    │               → Obsługa przez tenacity.retry w OpenRouterLLMService
    │               → Limit: ExecutionConfig.http_max_retries
    │               → NIE konsumuje task_budget_retries
    │
    └── [BUDŻET] task_budget_retries == 0
            → Orkiestrator: FAIL_SAFE_TRIGGERED
            → Branch pozostaje do ręcznego wglądu
            → Trace: "[FAIL-SAFE] Budget exhausted..."
```

### 6.2 Separacja budżetów — podsumowanie z perspektywy Bramkarza

```
┌────────────────────────────────────────────────────────────┐
│                    task_budget_retries = 3                  │
│  (pętla Coder→Gatekeeper: biznesowe ponowienia)            │
│                                                            │
│  Konsumowane przez werdykt Bramkarza, gdy:                 │
│  • Faza 1 deterministic FAIL → is_approved=False           │
│  • Faza 2 LLM → is_approved=False                         │
│  • ValidationError przy parsowaniu GatekeeperReview        │
│                                                            │
│  NIE konsumowane przez:                                    │
│  • HTTP timeouts / 429 (własny limit http_max_retries)     │
│  • OEM subprocess timeouts (kill-switch, własny)           │
└────────────────────────────────────────────────────────────┘
```

### 6.3 Logowanie do Execution Trace Log

Każde wywołanie Bramkarza generuje wpisy w `ExecutionTraceLog.trace_events_log`:

```python
# Wzorce loggowania Bramkarza:
"[GATEKEEPER] Faza 1 — kontrole deterministyczne: 3 checks (2 PASS, 1 FAIL)"
"[GATEKEEPER] Faza 1 — AUTO-REJECT: TESTS exit_code=1, traceback: ..."
"[GATEKEEPER] Faza 1 — PASS. Przechodzenie do Fazy 2 (LLM review)."
"[GATEKEEPER] Faza 2 — LLM review wywołany (model: google/gemini-1.5-flash)."
"[GATEKEEPER] APPROVED (attempt 1/3): Kod poprawnie rozwiązuje problem, testy przechodzą."
# lub:
"[GATEKEEPER] REJECTED (attempt 1/3): Funkcja calculate_total() nie uwzględnia VAT."
# lub (halucynacja formatu):
"[GATEKEEPER] ValidationError (Faza 2): LLM zwrócił niepoprawny format GatekeeperReview."
# lub (wyczerpanie budżetu — logowane przez Orkiestratora):
"[FAIL-SAFE] Budget exhausted after 3 attempts for src/utils/math.py."
```

### 6.4 Strategia retry przy `ValidationError` (Faza 2)

Jeśli Faza 2 (LLM) zwróci `ValidationError` (halucynacja formatu), Bramkarz **nie generuje** werdyktu — wyjątek propaguje się do Orkiestratora, który dekrementuje `task_budget_retries` i ponawia **cały** cykl Coder→Gatekeeper (nie tylko Bramkarza).

> **Kanoniczne sformułowanie (spójne z coder-agent-plan.md i orchestrator-agent-plan.md):** Każdy `ValidationError` (zarówno z Codera jak i Bramkarza) konsumuje jedną iterację `task_budget_retries` i restartuje **pełny** cykl Coder→OEM→Gatekeeper. Rationale: ponowne wywołanie tego samego sub-agenta z identycznym wejściem jest mało prawdopodobne do rozwiązania halucynacji formatu — nowe wejście (od Codera) daje Bramkarzowi szansę na inną odpowiedź.

---

## 7. Etapy Wdrożenia

### Krok 1: Rozszerzenie modeli Pydantic (`src/models.py`)

**Plik**: `src/models.py`

Dodanie nowych modeli DTO:
- `CommandExecutionResult` — wynik polecenia OEM (sekcja 2.2).
- `ValidationPhase` (Enum) — identyfikatory faz walidacji deterministycznej (sekcja 2.4).
- `ValidationCheckResult` — wynik pojedynczej kontroli (sekcja 2.4).
- `GatekeeperInput` — wejściowy payload (sekcja 2.3).

**Sprawdzenie**:
- `GatekeeperInput` poprawnie serializuje się do JSON (`model_dump_json()`).
- Walidacja Pydantic odrzuca wejście bez wymaganego `task_context`, `produced_code`, lub `test_execution_result`.
- `CommandExecutionResult` jest kompatybilny z planem OEM/Git Manager.

---

### Krok 2: Budowa promptów systemowych (`src/agents/prompts/gatekeeper_prompts.py`)

**Plik**: `src/agents/prompts/gatekeeper_prompts.py`

Utworzenie stałej `GATEKEEPER_SYSTEM_PROMPT` (sekcja 4.1) z regułami:
- 5 kryteriów oceny (adekwatność, brak inwazyjności, bezpieczeństwo, jakość, testy).
- Instrukcje dotyczące precyzji feedbacku przy retry.
- Zabezpieczenia anty-injection.
- Restrykcyjne ograniczenie: Bramkarz NIE sugeruje kodu, opisuje jedynie problem.

**Sprawdzenie**:
- Prompt nie zawiera placeholder'ów — jest kompletny i deterministyczny.
- Długość prompta mieści się w rozsądnych ramach (< 800 tokenów).

---

### Krok 3: Implementacja logiki deterministycznej Fazy 1

**Plik**: `src/agents/gatekeeper.py`

Metody `_run_deterministic_checks()` i `_format_deterministic_failures()`:
1. Sprawdzenie `exit_code` testów (0 = pass, inny = fail).
2. Sprawdzenie `timeout_triggered` (kill-switch OEM).
3. Sprawdzenie `exit_code` formattera.
4. Sprawdzenie składni Python (`ast.parse`) dla plików `.py`.
5. Formatowanie wyniku odrzucenia do czytelnego `review_comments`.

**Sprawdzenie**:
- Unit test: testy fail (exit_code=1) → `is_approved=False` BEZ wywołania LLM.
- Unit test: timeout → `is_approved=False` z opisem pętli nieskończonej.
- Unit test: formatter fail → `is_approved=False`.
- Unit test: SyntaxError → `is_approved=False` z linią i kolumną błędu.
- Unit test: wszystkie check pass → kontrola przechodzi do Fazy 2.

---

### Krok 4: Implementacja `GatekeeperService` i Fazy 2 (`src/agents/gatekeeper.py`)

**Plik**: `src/agents/gatekeeper.py`

Klasa `GatekeeperService` z pełną logiką dwufazową:
1. Konstruktor przyjmujący `OpenRouterLLMService`.
2. Metoda publiczna `async review(gatekeeper_input) -> GatekeeperReview`.
3. Faza 1: `_run_deterministic_checks()` → fail → auto-reject.
4. Faza 2: `_run_llm_review()` → `generate_structured_response` z `result_type=GatekeeperReview`.
5. Helper `truncate_execution_output()` dla obcinania stdout/stderr.

**Sprawdzenie**:
- Unit test z `pydantic_ai.models.test.TestModel` symulujący `is_approved=True`.
- Unit test z `TestModel` symulujący `is_approved=False` z feedback'iem.
- Unit test na `ValidationError` przy łamaniu schematu `GatekeeperReview`.
- Integration test: Faza 1 fail → weryfikacja, że `generate_structured_response` NIE został wywoływany.

---

### Krok 5: Helper obcinania wyjść OEM (`src/agents/gatekeeper.py`)

**Plik**: `src/agents/gatekeeper.py` (lub `src/utils/output_truncator.py`)

Funkcja `truncate_execution_output()` (sekcja 4.3):
- Obcinanie `stdout` i `stderr` do konfigurowalnego limitu (`_MAX_OUTPUT_CHARS_FOR_LLM`).
- Zachowanie KOŃCÓWKI (traceback zawsze jest na dole).
- Zwrot nowego obiektu `CommandExecutionResult` (immutability).

**Sprawdzenie**:
- Test: 5000-znakowy stderr → obcięty do 2000, zachowane ostatnie 2000 znaków.
- Test: 100-znakowy stderr → bez zmian.
- Test: Oryginalny obiekt nie jest zmutowany.

---

### Krok 6: Wpięcie w Orkiestratora (integracja z pętlą Coder→Gatekeeper)

**Plik**: `src/agents/orchestrator.py` (modyfikacja)

Modyfikacja metody `_execute_file_action()` z planu Coder Agenta:
1. Montaż `GatekeeperInput` po OEM (zapis, formatowanie, testy).
2. Wywołanie `GatekeeperService.review()`.
3. Obsługa `is_approved=True` → kontynuacja (diff + HITL commit).
4. Obsługa `is_approved=False` → retry z `review_comments` do Codera.
5. Obsługa `ValidationError` → retry jako dekrementacja budżetu.
6. Logging do `ExecutionTraceLog`.
7. Opcjonalny model switching (Gemini Pro → Flash dla Bramkarza).

**Sprawdzenie**:
- Integration test: pełny cykl Coder→OEM→Gatekeeper (z mock'ami).
- Test: approve → brak retry, wynik zwrócony.
- Test: reject + approve na 2. próbie → 1 retry, wynik zwrócony.
- Test: 3 reject → `BudgetExhaustedError` + `FAIL_SAFE_TRIGGERED`.

---

### Krok 7: Testy jednostkowe i integracyjne

**Plik**: `tests/test_gatekeeper_agent.py`

1. **Test Fazy 1 — testy fail**: `exit_code=1` → `is_approved=False`, brak wywołania LLM.
2. **Test Fazy 1 — timeout**: `timeout_triggered=True` → `is_approved=False`.
3. **Test Fazy 1 — syntax error (Python)**: Niepoprawny `.py` → `is_approved=False`.
4. **Test Fazy 1 — formatter fail**: Formatter `exit_code=1` → `is_approved=False`.
5. **Test Fazy 1 — all pass**: Wszystkie kontrole pass → przejście do Fazy 2.
6. **Test Fazy 2 z `TestModel`**: Symulacja `is_approved=True` / `False`.
7. **Test halucynacji formatu Fazy 2**: `ValidationError` na wyjściu LLM.
8. **Test obcinania wyjść**: `truncate_execution_output` z długim stderr.
9. **Test integracyjny z pętlą retry**: Faza 1 pass → Faza 2 reject → retry → approve.
10. **Test fail-safe budżetu**: 3 odrzucenia → `BudgetExhaustedError`.

---

### Krok 8: Dokumentacja Execution Trace Log

**Plik**: `src/agents/gatekeeper.py` + `src/agents/orchestrator.py`

Zapewnienie, że każdy krok cyklu życia Bramkarza generuje wpis w `trace_events_log`:
- `[GATEKEEPER] Faza 1 — N checks (X PASS, Y FAIL)`
- `[GATEKEEPER] Faza 1 — AUTO-REJECT: <details>`
- `[GATEKEEPER] Faza 2 — LLM review wywołany (model: <name>)`
- `[GATEKEEPER] APPROVED / REJECTED (attempt X/Y): <comments>`
- `[GATEKEEPER] ValidationError (Faza 2): <error>`
- `[FAIL-SAFE] Budget exhausted after N attempts for <file>`

---

## Podsumowanie Pliku Projektu

```
src/
├── models.py                          # + CommandExecutionResult, GatekeeperInput,
│                                      #   ValidationPhase, ValidationCheckResult
├── exceptions.py                      # + BudgetExhaustedError (jeśli nie istnieje)
├── agents/
│   ├── __init__.py
│   ├── coder.py                       # (bez zmian — konsumowany)
│   ├── gatekeeper.py                  # GatekeeperService (NEW)
│   ├── orchestrator.py                # + integracja GatekeeperService (MODIFY)
│   └── prompts/
│       ├── __init__.py
│       ├── coder_prompts.py           # (bez zmian)
│       └── gatekeeper_prompts.py      # GATEKEEPER_SYSTEM_PROMPT (NEW)
├── utils/
│   ├── __init__.py
│   └── path_validator.py             # (bez zmian — konsumowany)
├── services/
│   ├── openrouter_service.py          # (bez zmian — konsumowany)
│   └── execution.py                   # (OEM — bez zmian, konsumowany)
tests/
├── test_gatekeeper_agent.py           # Unit + integration tests (NEW)
```
