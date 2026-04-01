from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, ConfigDict


class LLMConfig(BaseModel):
    """
    Model opsiujący konfigurację wdrożeniową usługi LLM Service.
    Definiuje parametry budżetu dla pętli, temperaturę oraz domyślne nazewnictwa dla providerów (OpenRouter/Gemini).
    Pole 'task_budget_retries' liczy wyłącznie iteracje pętli Coder→Gatekeeper (biznesowe retry).
    Timeouty OEM i retry sieciowe HTTP mają własne, niezależne limity w ExecutionConfig.
    """
    model_config = ConfigDict(populate_by_name=True)

    default_model: str = Field(default="google/gemini-2.5-pro", description="Domyślny identyfikator modelu dla API (Gemini via OpenRouter). Nadpisywany przez OrchestratorConfig per etap.")
    temperature: float = Field(default=0.2, ge=0.0, le=1.0, description="Niska temperatura minimalizująca kreatywne halucynacje w kodzie.")
    max_tokens: int = Field(default=4096, gt=0, description="Zgłoszony globalny limit generowanych tokenów chroniąc api fund.")
    task_budget_retries: int = Field(default=3, ge=1, description="Maksymalny budżet ponownych prób pętli Coder→Gatekeeper (Fail-Safe limit). NIE obejmuje timeoutów OEM ani retry sieciowych.")


class ExecutionConfig(BaseModel):
    """
    Konfiguracja parametrów operacyjnych Offline Execution Managera (OEM).
    Oddzielona od LLMConfig — dotyczy wyłącznie egzekucji poleceń systemowych, nie wywołań LLM.
    """
    model_config = ConfigDict(populate_by_name=True)

    subprocess_timeout_seconds: float = Field(default=20.0, gt=0, description="Twardy limit czasowy (kill-switch) dla pojedynczego polecenia subprocess w sekundach.")
    env_file_path: str = Field(default=".env.agent", description="Ścieżka do pliku konfiguracji środowiskowej dla sandboxu.")
    allowed_formatters: List[str] = Field(default=["black", "prettier"], description="Lista dozwolonych formatterów kodu uruchamianych przez OEM.")
    http_max_retries: int = Field(default=3, ge=0, description="Maksymalna liczba ponownych prób dla wywołań HTTP do LLM provider (niezależna od task_budget_retries).")


class CommandExecutionResult(BaseModel):
    """
    Wynik hermetycznego uruchomienia polecenia systemowego przez OEM.
    Używany jako wejście do walidacji Bramkarza i śledzenia wyników subprocess.
    """
    exit_code: int = Field(..., description="Kod wyjścia procesu (0 = sukces).")
    stdout: str = Field(default="", description="Standardowe wyjście procesu.")
    stderr: str = Field(default="", description="Standardowe wyjście błędów procesu.")
    execution_time_seconds: float = Field(..., ge=0, description="Czas wykonania polecenia w sekundach.")
    timeout_triggered: bool = Field(
        default=False,
        description="True jeśli Fail-Safe kill-switch przerwał proces po przekroczeniu limitu czasu."
    )


class WriteAndFormatResult(BaseModel):
    """
    Wynik operacji zapisu pliku i formatowania przez OEM.
    Łączy sformatowaną treść pliku z wynikiem subprocess formattera.
    Rozwiązuje niejednoznaczność zwracanego typu z OEM.write_and_format().
    """
    formatted_content: str = Field(..., description="Treść pliku PO przetworzeniu przez formatter (Black/Prettier).")
    formatter_result: CommandExecutionResult = Field(
        ..., description="Wynik uruchomienia formattera jako subprocess (exit_code, stdout, stderr)."
    )


class TaskRequest(BaseModel):
    """
    Model reprezentujący parsowane i ustrukturyzowane zgłoszenie wprowadzane z pliku Markdown.
    Używany przez głównego Orkiestratora jako wejście i rdzeń działania w architekturze.
    """
    problem_definition: str = Field(..., description="Dokładny opis defektu wprowadzony przez użytkownika w pliku ewaluacyjnym.")
    proposed_solution: Optional[str] = Field(None, description="Sugestie dewelopera co do drogi naprawczej.")
    expected_results: str = Field(..., description="Warunki, które muszą być spełnione do akceptacji testów błędu i zadania.")


class MinimizedContext(BaseModel):
    """
    Zredukowany kontekst AST pliku docelowego, produkowany przez Context Minimizer.
    Zawiera okrojoną wersję kodu (np. same sygnatury klas/funkcji) oszczędzającą tokeny LLM.
    """
    file_path: str = Field(..., description="Ścieżka do analizowanego pliku.")
    original_lines: int = Field(..., gt=0, description="Oryginalna liczba linii pliku przed minimalizacją.")
    minimized_content: str = Field(..., description="Kod obcięty za pomocą AST (np. same nagłówki metod i klas).")


class ActionType(str, Enum):
    """Decyzyjny typ modyfikacji pojedynczego pliku ułatwiający zadeklarowanie akcji agentowi naprawczemu."""
    MODIFY = "MODIFY"
    CREATE = "CREATE"
    DELETE = "DELETE"


class FileAction(BaseModel):
    """
    Reprezentuje szczegółowe zlecenie dla agenta kodującego, uwzględniające typ, ścieżkę pliku środowiska
    oraz dokładny opis zakresu akcji z wyjęciem halucynacji poza kontekst tego jednego pliku.
    """
    action_type: ActionType = Field(..., description="Charakter zmian wykonywanych na tym pliku (Modify, Create, Delete).")
    file_path: str = Field(..., description="Ścieżka do docelowego pliku (np. 'src/services/api.py').")
    description: str = Field(..., description="Specyficzny opis, co ma w pliku zostać napisane/zmienione dla wyodrębnionego Sub-Agenta.")


class OrchestratorEvaluation(BaseModel):
    """
    Twardy format decyzyjny (strict schema) Orkiestratora na wejście dewelopera. 
    Klasyfikuje prośbę lub domaga się interakcji by wymusić Human-in-the-loop (Klaryfikacja).
    """
    is_actionable: bool = Field(..., description="Wybierz True, jeśli wejście udostępnia dostateczną precyzje by zacząć działanie środowiskowe.")
    clarification_question: Optional[str] = Field(
        None, 
        description="Jezeli w 'is_actionable' wybrano False, umieść tu krótkie, konkretne pytanie do użytkownika w CLI o dookreślenie zadań."
    )
    execution_plan: Optional[List[FileAction]] = Field(
        None, 
        description="Gdy wymogi są jasne (True), podaj gotowy zestaw plików do obróbki (akcja bezinwazyjna dla nieruszanych skryptów).",
        min_length=1
    )


class CodingAgentResult(BaseModel):
    """
    Jednostkowy zwrot kodu wynikowy dla agenta kodującego (w trybie Strict Schema).
    Budowa zapobiega "przyjaznym wiadomościom" od LLMa, generując surowy gotowy do wdrożenia blok testowy kodu lub nadpis pliku.
    """
    file_path: str = Field(..., description="Identyfikator docelowej edycji rzutowany by podwiązać dane ze środowiskiem zapisu.")
    file_content: str = Field(..., description="Całkowita, kompletna treść pliku lub ustrukturyzowanego wymaganego kodu przygotowana pod bezbłędny zapis IO.")


class GatekeeperReview(BaseModel):
    """
    Wynik logiki modelu Bramkarza (Gatekeeper) decydującego o estetyce (Prettier/Black), 
    poprawności kompilacji testów oraz powstrzymaniu ewentualnych halucynacji LLM.
    """
    is_approved: bool = Field(..., description="Oznacz True tylko jeśli kod de facto pomyślnie rozwiązuje zdanie z Wejścia i linterów bez ryzyka awarii.")
    review_comments: str = Field(..., description="Szczegółowy opis błędów zebranych dla sub_agenta przy zwróceniu obiekcji, lub nota o sukcesie.")


class ExecutionTraceLogStatus(str, Enum):
    """Status pojedynczego powołanego procesu lub końca iteracyjnej pętli."""
    PENDING = "PENDING"
    CLARIFICATION_NEEDED = "CLARIFICATION_NEEDED"
    PLAN_APPROVED = "PLAN_APPROVED"
    EXECUTING = "EXECUTING"
    GATEKEEPER_FAILED_RETRYING = "GATEKEEPER_FAILED_RETRYING"
    FAIL_SAFE_TRIGGERED = "FAIL_SAFE_TRIGGERED"
    SUCCESS = "SUCCESS"


class ExecutionTraceLog(BaseModel):
    """
    Ostateczny dokument stanu wykonania i zdarzeń zbierający cały Execution Trace od zgłoszenia plikiem, 
    przez interakcję 'human in the loop', aż do statystyk odrzuceń i podsumowania zablokowanego Brancha zapisanego offline.
    """
    original_task: TaskRequest = Field(..., description="Kopia danych źródłowych wniesionych w żądaniu do agenta.")
    plan: Optional[List[FileAction]] = Field(None, description="Lista intencyjna kroków nadpisanych po Orkiestratorze.")
    retries_used: int = Field(default=0, description="Globalny sumaryczny licznik ponowień pętli Coder→Gatekeeper across ALL FileActions. Może przekroczyć task_budget_retries gdy zadanie obejmuje wiele plików (każdy plik ma własny budżet).")
    retries_per_file: Dict[str, int] = Field(default_factory=dict, description="Szczegółowy rozkład ponowień per plik (klucz: file_path, wartość: liczba retry). Uzupełnia retries_used o granularność.")
    final_status: ExecutionTraceLogStatus = Field(default=ExecutionTraceLogStatus.PENDING, description="Globalnie rozpoznany los dla zapisanego na dysku powołanego raportu Git.")
    trace_events_log: List[str] = Field(default_factory=list, description="Sukcesywny, uporządkowany rejestr śladu zdarzeń generowany w trakcie runtime agenta.")


# ---------------------------------------------------------------------------
# Modele agregujące i DTOs wewnętrzne (cross-agent communication)
# ---------------------------------------------------------------------------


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
    task_id: str = Field(
        default="",
        description=(
            "Unikalny identyfikator zadania używany do nazwy brancha (fixy/task-<id>). "
            "Generowany automatycznie przez Orkiestratora jeśli pusty."
        )
    )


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


class ClarificationExchange(BaseModel):
    """Pojedyncza wymiana klaryfikacyjna między systemem a użytkownikiem."""
    question: str = Field(..., description="Pytanie wygenerowane przez Orkiestratora.")
    user_answer: str = Field(..., description="Odpowiedź użytkownika z CLI.")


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


class ValidationPhase(str, Enum):
    """Identyfikator fazy walidacji deterministycznej Bramkarza."""
    TESTS = "TESTS"
    FORMATTER = "FORMATTER"
    SYNTAX_CHECK = "SYNTAX_CHECK"


class ValidationCheckResult(BaseModel):
    """
    Wynik pojedynczej deterministycznej kontroli walidacyjnej (Faza 1 Bramkarza).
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


class GitBranchConfig(BaseModel):
    """Wynik operacji GitManager.create_branch(). Konsumowany przez Orkiestratora."""
    branch_name: str = Field(
        ..., description="Nazwa brancha (np. 'fixy/task-001')."
    )
    base_branch: str = Field(
        ..., description="Branch bazowy (np. 'main'), używany do git diff."
    )
    untracked_files: List[str] = Field(
        default_factory=list,
        description="Lista nowo utworzonych plików (untracked) na branchu."
    )
