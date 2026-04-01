# Implementation Plan: Warstwa CLI i CLICallbackProtocol

<analysis>

## Analiza wstępna

### 1. Rola w pętli rozumowania (Reasoning Loop)
Warstwa CLI to **jedyny punkt kontaktu użytkownika z systemem "fixy"**. Nie jest agentem AI — jest deterministyczną warstwą I/O, która:
- Parsuje argumenty wiersza poleceń (`fixy run <path-to-md> [-targets <file>...]`).
- Uruchamia asynchroniczny pipeline: Parser → AST Minimizer → Orkiestrator.
- Implementuje `CLICallbackProtocol` — interfejs 6 metod wywołań zwrotnych zdefiniowany w planie Orkiestratora (§3.1, linia 212; §Krok 3, linie 624-646). Dzięki temu Orkiestrator komunikuje się z użytkownikiem bez wiedzy o szczegółach renderowania terminala.
- Prezentuje dane Rich'em: tabele (plan), syntax-highlighted diff, kolorowe trace logi, spinnery (czekanie na LLM).
- Realizuje Human-in-the-Loop (HITL): approval Y/N, input klaryfikacyjny, zatwierdzenie commitu.

CLI **nie** wykonuje żadnych operacji LLM, Git, ani OEM bezpośrednio — deleguje je do Orkiestratora. Relacja jest jednokierunkowa:
```
CLI (tworzy OrchestratorInput) → OrchestratorService.run(input, cli_callback)
                                         ↓
                          Orkiestrator wywołuje cli_callback.*() wstecz
```

### 2. Schematy Pydantic — istniejące, bez nowych modeli
CLI nie definiuje nowych modeli Pydantic. Konsumuje wyłącznie istniejące:
- `TaskRequest` — wynik parsera, wchodzi do `OrchestratorInput`.
- `OrchestratorInput` — payload montowany przez CLI i przekazywany do Orkiestratora.
- `MinimizedContext` — wynik AST Minimizera, trafia do `OrchestratorInput.minimized_contexts`.
- `FileAction` / `ActionType` — wyświetlane jako plan do zatwierdzenia.
- `ExecutionTraceLog` / `ExecutionTraceLogStatus` — renderowane jako podsumowanie końcowe.
- `LLMConfig` / `ExecutionConfig` / `OrchestratorConfig` — tworzone z domyślnymi wartościami (lub nadpisywane z `.env.agent`).

### 3. Interakcja z LLM — BRAK
CLI nie wywołuje `OpenRouterLLMService`. Cała logika LLM jest enkapsulowana w Orkiestratorze i sub-agentach. CLI jedynie:
- Tworzy instancję `OpenRouterLLMService` z kluczem z `.env.agent`.
- Wstrzykuje ją do `OrchestratorService` przez Dependency Injection.

### 4. Bezpieczeństwo i izolacja
- CLI ładuje `.env.agent` przez `python-dotenv` raz przy starcie.
- Klucz API (`OPENROUTER_API_KEY`) jest przekazywany do `OpenRouterLLMService` — nigdy nie trafia do stdout, logów, ani promptów.
- Tryb `--yes` (auto-approve) wyświetla ostrzeżenie o ryzyku i omija interaktywne HITL, ale **nie** omija walidacji bezpieczeństwa (path validation, dirty tree check).

### 5. Obsługa błędów
CLI jest ostatnią barierą — łapie wyjątki z Orkiestratora i tłumaczy je na czytelne komunikaty terminala:
- `GitDirtyWorkingTreeError` → instrukcja `git stash` / `git commit`.
- `BudgetExhaustedError` → informacja o wyczerpaniu budżetu + wskazanie brancha do ręcznego wglądu.
- `SecurityError` → ostrzeżenie o próbie path traversal.
- `ValueError` (parser) → informacja o brakujących sekcjach Markdown.
- `KeyboardInterrupt` → graceful shutdown z trace log.

### 6. Human-in-the-loop
Sześć metod `CLICallbackProtocol` mapuje się na trzy punkty HITL z planu Orkiestratora:
1. **Klaryfikacja** → `ask_clarification(question)` → Rich Panel z pytaniem + `prompt_toolkit` input.
2. **Zatwierdzenie planu** → `display_plan(plan)` → Rich Table + `ask_approval("Zatwierdzić plan?")`.
3. **Zatwierdzenie commitu** → `display_diff(diff)` → Rich Syntax (syntax highlighting diff) + `ask_approval("Zacommitować?")`.
Plus: `display_trace(trace)` i `display_error(message)` dla raportowania.

Tryb `--yes` zamienia `ask_approval` i `ask_clarification` na auto-odpowiedzi z ostrzeżeniem w logach.

</analysis>

---

## 1. Przegląd Funkcjonalności

**Warstwa CLI** to deterministyczny interfejs terminalowy systemu „fixy", będący jedynym punktem styku użytkownika z pętlą rozumowania AI. Składa się z dwóch plików:

| Plik | Odpowiedzialność |
|---|---|
| `src/cli.py` | Entry point (`fixy run`), parsowanie argumentów, montaż zależności (DI), uruchomienie async pipeline, obsługa wyjątków top-level. |
| `src/cli_callback.py` | Implementacja `CLICallbackProtocol` (6 metod Rich UI): renderowanie planu, diff, trace, klaryfikacja, approval. |

### Pozycja w Reasoning Loop:
```
Użytkownik
    │
    │  fixy run ./issue.md -targets src/main.py
    ▼
┌──────────────────────────────────────────────────────┐
│                    src/cli.py                         │  ← TEN KOMPONENT
│                                                      │
│  1. Parsowanie argumentów (argparse)                 │
│  2. Walidacja wejścia (ścieżka .md istnieje?)        │
│  3. Ładowanie .env.agent (python-dotenv)             │
│  4. Montaż zależności (DI):                           │
│     LLMConfig, ExecutionConfig, OrchestratorConfig   │
│     OpenRouterLLMService, CodingAgentService,        │
│     GatekeeperService, OEM, GitManager               │
│     OrchestratorService                              │
│  5. Parser Markdown → TaskRequest                    │
│  6. AST Minimizer → MinimizedContext[]               │
│  7. Montaż OrchestratorInput                         │
│  8. OrchestratorService.run(input, cli_callback)     │
│  9. Obsługa wyjątków top-level                       │
└──────────────────────────────────────────────────────┘
                        ↑↓
              (CLICallbackProtocol)
                        ↑↓
┌──────────────────────────────────────────────────────┐
│              src/cli_callback.py                      │
│                                                      │
│  RichCLICallback (implementacja Protokołu):           │
│  • display_plan()     → Rich Table z FileActions     │
│  • ask_approval()     → prompt Y/N z ostrzeżeniem    │
│  • ask_clarification()→ Rich Panel + input           │
│  • display_diff()     → Rich Syntax (git diff)       │
│  • display_trace()    → Rich Table + Panel           │
│  • display_error()    → Rich Panel (czerwony)        │
└──────────────────────────────────────────────────────┘
```

### Kluczowe cechy projektowe:
- **Brak logiki LLM** — CLI to czysta warstwa I/O; nie wywołuje API, nie interpretuje odpowiedzi modeli.
- **Separacja przez Protocol** — `CLICallbackProtocol` oddziela Orkiestratora od terminala; testy Orkiestratora używają mock'owego callbacku.
- **Async-first** — pipeline jest w pełni asynchroniczny (`asyncio.run`); blocking input (`input()`) opakowywany przez `asyncio.to_thread`.
- **Tryb `--yes`** — auto-approve dla HITL z ostrzeżeniem, bez omijania walidacji bezpieczeństwa.
- **Rich UI** — tabele, syntax highlighting, panele, spinnery, kolorowe statusy.

---

## 2. Definicje Schematów (Modele Pydantic)

CLI **nie definiuje nowych modeli Pydantic**. Konsumuje wyłącznie istniejące struktury:

### 2.1 Modele używane bezpośrednio przez CLI

| Model | Miejsce użycia w CLI |
|---|---|
| `TaskRequest` | Wynik parsera Markdown — wchodzi do `OrchestratorInput.task`. |
| `OrchestratorInput` | Montowany przez `cli.py`: `task` + `minimized_contexts` + `target_files` + `project_root`. |
| `MinimizedContext` | Wynik AST Minimizera — trafia do `OrchestratorInput.minimized_contexts`. |
| `FileAction` / `ActionType` | Renderowane w `display_plan()` jako Rich Table (kolumny: Typ, Ścieżka, Opis). |
| `ExecutionTraceLog` | Renderowany w `display_trace()` — status, retries, eventy. |
| `ExecutionTraceLogStatus` | Kolorowanie statusu w trace (SUCCESS=zielony, FAIL_SAFE=czerwony, etc.). |
| `LLMConfig` | Tworzony z domyślnymi wartościami w DI; `task_budget_retries` wyświetlany w potwierdzeniu. |
| `ExecutionConfig` | Tworzony z domyślnymi wartościami w DI; `env_file_path` używany do ładowania `.env.agent`. |
| `OrchestratorConfig` | Tworzony z domyślnymi wartościami w DI. |

### 2.2 Interfejs `CLICallbackProtocol` (zdefiniowany w orchestrator-plan)

Plik: `src/agents/cli_protocol.py` (zdefiniowany w planie Orkiestratora, Krok 3)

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

CLI implementuje ten interfejs w `src/cli_callback.py` jako klasę `RichCLICallback`.

---

## 3. Logika Agenta i Przepływ Danych

### 3.1 Punkt wejścia: `src/cli.py`

```python
import argparse
import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.models import (
    LLMConfig, ExecutionConfig, OrchestratorConfig, OrchestratorInput,
)
from src.services.openrouter_service import OpenRouterLLMService
from src.services.parser import parse_task_markdown
from src.services.ast_minimizer import minimize_context
from src.services.execution import OfflineExecutionManager
from src.services.git_ops import GitManager
from src.agents.coder import CodingAgentService
from src.agents.gatekeeper import GatekeeperService
from src.agents.orchestrator import OrchestratorService
from src.cli_callback import RichCLICallback
from src.exceptions import (
    FixyError, BudgetExhaustedError, SecurityError, GitDirtyWorkingTreeError,
)


def build_argument_parser() -> argparse.ArgumentParser:
    """Buduje parser argumentów CLI."""
    parser = argparse.ArgumentParser(
        prog="fixy",
        description="AI-powered bug fixer with human-in-the-loop.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run",
        help="Uruchom fixy z plikiem zgłoszenia Markdown.",
    )
    run_parser.add_argument(
        "task_file",
        type=str,
        help="Ścieżka do pliku .md ze zgłoszeniem zadania.",
    )
    run_parser.add_argument(
        "-targets",
        nargs="+",
        default=[],
        metavar="FILE",
        help="Lista plików docelowych do analizy kontekstowej (opcjonalne).",
    )
    run_parser.add_argument(
        "--yes",
        action="store_true",
        default=False,
        help="Auto-approve wszystkich HITL (z ostrzeżeniem o ryzyku).",
    )

    return parser


async def async_main(args: argparse.Namespace) -> int:
    """
    Główna funkcja asynchroniczna CLI.
    Montuje zależności (DI), parsuje wejście, uruchamia Orkiestratora.
    Zwraca exit code (0 = sukces, 1 = błąd).
    """
    console = rich.console.Console(stderr=True)

    # --- 1. Walidacja wejścia ---
    task_file = Path(args.task_file)
    if not task_file.exists() or not task_file.is_file():
        console.print(f"[red]Błąd:[/] Plik '{args.task_file}' nie istnieje.")
        return 1

    project_root = str(Path.cwd().resolve())

    # --- 2. Ładowanie .env.agent ---
    env_path = Path(project_root) / ".env.agent"
    if not env_path.exists():
        console.print(
            f"[red]Błąd:[/] Plik '{env_path}' nie istnieje. "
            "Utwórz go z kluczem OPENROUTER_API_KEY."
        )
        return 1
    load_dotenv(dotenv_path=str(env_path), override=False)

    # --- 3. Parsowanie Markdown → TaskRequest ---
    try:
        task_request = parse_task_markdown(str(task_file))
    except ValueError as e:
        console.print(f"[red]Błąd parsowania pliku Markdown:[/] {e}")
        return 1

    # --- 4. AST Minimalizacja kontekstu ---
    minimized_contexts = []
    for target in args.targets:
        target_path = Path(target)
        if target_path.exists() and target_path.is_file():
            try:
                ctx = minimize_context(str(target_path))
                minimized_contexts.append(ctx)
            except Exception as e:
                console.print(
                    f"[yellow]Ostrzeżenie:[/] Minimalizacja '{target}' "
                    f"nie powiodła się: {e}. Pomijam."
                )

    # --- 5. Montaż OrchestratorInput ---
    import uuid
    orchestrator_input = OrchestratorInput(
        task=task_request,
        minimized_contexts=minimized_contexts,
        target_files=args.targets,
        project_root=project_root,
        task_id=uuid.uuid4().hex[:8],
    )

    # --- 6. Dependency Injection ---
    llm_config = LLMConfig()
    exec_config = ExecutionConfig()
    orch_config = OrchestratorConfig()

    llm_service = OpenRouterLLMService(config=llm_config)
    oem = OfflineExecutionManager(config=exec_config, project_root=project_root)
    git_manager = GitManager(project_root=project_root, oem=oem)
    coder_service = CodingAgentService(llm_service=llm_service)
    gatekeeper_service = GatekeeperService(llm_service=llm_service)

    orchestrator = OrchestratorService(
        llm_service=llm_service,
        coder_service=coder_service,
        gatekeeper_service=gatekeeper_service,
        oem=oem,
        git_manager=git_manager,
        llm_config=llm_config,
        exec_config=exec_config,
        orchestrator_config=orch_config,
    )

    # --- 7. CLI Callback ---
    cli_callback = RichCLICallback(
        console=console,
        auto_approve=args.yes,
    )

    # --- 8. Uruchomienie Orkiestratora ---
    trace = await orchestrator.run(orchestrator_input, cli_callback)

    # --- 9. Finalne podsumowanie ---
    await cli_callback.display_trace(trace)

    if trace.final_status.value == "SUCCESS":
        return 0
    return 1


def main() -> None:
    """Entry point CLI — synchroniczny wrapper nad async_main."""
    parser = build_argument_parser()
    args = parser.parse_args()

    if args.command == "run":
        try:
            exit_code = asyncio.run(async_main(args))
        except KeyboardInterrupt:
            rich.console.Console(stderr=True).print(
                "\n[yellow]Przerwano przez użytkownika (Ctrl+C).[/]"
            )
            exit_code = 130
        except FixyError as e:
            rich.console.Console(stderr=True).print(
                f"[red]Błąd fixy:[/] {e}"
            )
            exit_code = 1
        except Exception as e:
            rich.console.Console(stderr=True).print(
                f"[red]Nieoczekiwany błąd:[/] {type(e).__name__}: {e}"
            )
            exit_code = 1

        sys.exit(exit_code)


if __name__ == "__main__":
    main()
```

### 3.2 Sekwencja uruchomienia (linia czasu)

```
fixy run ./issue.md -targets src/api.py
│
├── [1] argparse: walidacja argumentów
│
├── [2] Sprawdzenie istnienia pliku .md
│
├── [3] load_dotenv(".env.agent")
│       └── os.environ["OPENROUTER_API_KEY"] dostępny
│
├── [4] parse_task_markdown("./issue.md") → TaskRequest
│       └── ValueError → wyświetl błąd i exit(1)
│
├── [5] minimize_context("src/api.py") → MinimizedContext
│
├── [6] Montaż OrchestratorInput(task, contexts, targets, cwd)
│
├── [7] DI: tworzenie serwisów
│       └── OpenRouterLLMService → CodingAgentService, GatekeeperService
│       └── OEM, GitManager
│       └── OrchestratorService(wszystkie serwisy)
│
├── [8] RichCLICallback(console, auto_approve=args.yes)
│
├── [9] await orchestrator.run(input, cli_callback)
│       │
│       ├── Orkiestrator → cli_callback.display_plan(plan)
│       │                → cli_callback.ask_approval("Zatwierdzić plan?")
│       ├── Orkiestrator → cli_callback.ask_clarification("Pytanie?")
│       ├── Orkiestrator → cli_callback.display_diff(diff)
│       │                → cli_callback.ask_approval("Zacommitować?")
│       ├── Orkiestrator → cli_callback.display_error("Błąd: ...")
│       └── Zwraca ExecutionTraceLog
│
├── [10] cli_callback.display_trace(trace) → podsumowanie końcowe
│
└── [11] sys.exit(0 | 1)
```

### 3.3 Przepływ asynchroniczny

`async_main` to funkcja `async def` uruchomiona przez `asyncio.run()`. Blocking I/O (input od użytkownika) jest opakowywane przez `asyncio.to_thread(input, prompt)` wewnątrz `RichCLICallback`, żeby nie blokować event loop:

```python
# Wewnątrz RichCLICallback:
async def _get_user_input(self, prompt: str) -> str:
    """Blocking input() opakowywany w asyncio.to_thread."""
    return await asyncio.to_thread(input, prompt)
```

---

## 4. Zarządzanie Promptami i Kontekstem

### 4.1 Brak promptów LLM — CLI jest bezpromptowe

CLI nie buduje żadnych `system_message` ani `user_message` do modeli LLM. Za to odpowiadają:
- `orchestrator_prompts.py` → `build_orchestrator_system_message()`, `build_planning_user_message()`.
- `coder_prompts.py` → `CODER_SYSTEM_PROMPT`.
- `gatekeeper_prompts.py` → `GATEKEEPER_SYSTEM_PROMPT`.

### 4.2 Kontekst CLI — komunikaty terminala

CLI definiuje statyczne stałe komunikatów dla warstwy prezentacyjnej:

```python
# src/cli_callback.py — stałe komunikatów (deterministyczne, brak LLM)

BANNER = "[bold blue]🔧 fixy[/bold blue] — AI Bug Fixer"

PLAN_HEADER = "[bold]📋 Plan wykonania[/bold] (FileActions do zatwierdzenia):"

APPROVAL_PROMPT_PLAN = (
    "[yellow]Czy zatwierdzić powyższy plan?[/yellow] "
    "[dim](Y/n, Enter = Yes)[/dim]: "
)

APPROVAL_PROMPT_COMMIT = (
    "[yellow]Czy zacommitować zmiany na branchu?[/yellow] "
    "[dim](Y/n, Enter = Yes)[/dim]: "
)

CLARIFICATION_HEADER = "[bold yellow]❓ Orkiestrator wymaga doprecyzowania:[/bold yellow]"

DIFF_HEADER = "[bold]📝 Diff zmian (do zatwierdzenia):[/bold]"

AUTO_APPROVE_WARNING = (
    "[bold red]⚠  TRYB AUTO-APPROVE (--yes) AKTYWNY[/bold red]\n"
    "[red]Wszystkie zatwierdzenia HITL zostaną automatycznie zaakceptowane.\n"
    "NIE zalecane dla produkcyjnych repozytoriów.[/red]"
)

STATUS_COLORS = {
    "PENDING":                      "dim",
    "CLARIFICATION_NEEDED":         "yellow",
    "PLAN_APPROVED":                "green",
    "EXECUTING":                    "blue",
    "GATEKEEPER_FAILED_RETRYING":   "yellow",
    "FAIL_SAFE_TRIGGERED":          "red",
    "SUCCESS":                      "bold green",
}
```

---

## 5. Względy Bezpieczeństwa i Izolacji

### 5.1 Izolacja kluczy API w CLI

```
┌───────────────────────────────────────────────────────────────┐
│  cli.py                                                       │
│  ├── load_dotenv(".env.agent")                               │
│  │    └── OPENROUTER_API_KEY → os.environ (tylko w procesie) │
│  ├── OpenRouterLLMService(api_key=os.environ[...])           │
│  │    └── Klucz żyje WYŁĄCZNIE w instancji serwisu LLM      │
│  └── RichCLICallback                                          │
│       └── ZERO dostępu do kluczy, logów API, promptów        │
│                                                               │
│  Gwarancje:                                                   │
│  • Klucz API NIGDY nie trafia do stdout/stderr               │
│  • display_trace() renderuje EventsLog bez ujawniania kluczy │
│  • --yes NIE omija walidacji bezpieczeństwa                  │
└───────────────────────────────────────────────────────────────┘
```

### 5.2 Tryb `--yes` — ograniczenia bezpieczeństwa

| Co `--yes` robi | Co `--yes` NIE robi |
|---|---|
| Auto-approve planu (HITL punkt 2) | NIE omija Dirty Working Tree Guard |
| Auto-approve commitu (HITL punkt 3) | NIE omija walidacji ścieżek (SecurityError) |
| Auto-odpowiedź na klaryfikację (pusta odpowiedź = „brak dodatkowych informacji") | NIE omija walidacji pliku Markdown (ValueError) |
| Wyświetla ostrzeżenie `AUTO_APPROVE_WARNING` | NIE omija budżetu Fail-Safe |

### 5.3 Walidacja ścieżki pliku wejściowego

```python
def validate_task_file_path(task_file: str, project_root: str) -> Path:
    """
    Sprawdza, że plik .md istnieje i leży w obrębie katalogu projektu.
    Chroni przed path traversal na samym wejściu CLI.
    """
    resolved = Path(task_file).resolve()
    project_resolved = Path(project_root).resolve()

    if not str(resolved).startswith(str(project_resolved)):
        raise SecurityError(
            f"Ścieżka pliku '{task_file}' wskazuje poza katalog projektu."
        )

    if not resolved.exists() or not resolved.is_file():
        raise ValueError(f"Plik '{task_file}' nie istnieje lub nie jest plikiem.")

    return resolved
```

---

## 6. Obsługa Błędów i Fail-Safe

### 6.1 Hierarchia błędów na poziomie CLI

```
cli.py main()
│
├── [ARGPARSE] Brak wymaganego argumentu
│       → argparse: automatyczny komunikat błędu + exit(2)
│
├── [WALIDACJA] Plik .md nie istnieje
│       → "Błąd: Plik 'X' nie istnieje." + exit(1)
│
├── [WALIDACJA] Brak .env.agent
│       → "Błąd: Plik '.env.agent' nie istnieje. Utwórz go z kluczem..." + exit(1)
│
├── [PARSER] ValueError (brak wymaganych sekcji Markdown)
│       → "Błąd parsowania: Brak wymaganej sekcji: Definicja problemu" + exit(1)
│
├── [AST] Błąd minimalizacji kontekstu
│       → "Ostrzeżenie: Minimalizacja 'X' nie powiodła się. Pomijam." (kontynuacja)
│
├── [ORKIESTRATOR] GitDirtyWorkingTreeError
│       → Panel z instrukcją "git stash" / "git commit" + exit(1)
│
├── [ORKIESTRATOR] SecurityError
│       → Panel z ostrzeżeniem o path traversal + exit(1)
│
├── [ORKIESTRATOR] BudgetExhaustedError
│       → Panel z informacją o wyczerpaniu budżetu + nazwa brancha + exit(1)
│
├── [ORKIESTRATOR] ValueError (brak klucza API)
│       → "Błąd: OPENROUTER_API_KEY nie ustawiony w .env.agent" + exit(1)
│
├── [USER] KeyboardInterrupt (Ctrl+C)
│       → "Przerwano przez użytkownika" + exit(130)
│
└── [NIEOCZEKIWANY] Exception
        → "Nieoczekiwany błąd: <typ>: <opis>" + exit(1)
```

### 6.2 Mapowanie wyjątków na komunikaty Rich

```python
ERROR_HANDLERS: dict[type[Exception], Callable[[Exception], Panel]] = {
    GitDirtyWorkingTreeError: lambda e: Panel(
        f"[red]{e}[/red]\n\n"
        "[yellow]Rozwiązanie:[/yellow] Wykonaj jedno z poniższych:\n"
        "  • [bold]git stash[/bold] — schowa zmiany tymczasowo\n"
        "  • [bold]git commit -am 'wip'[/bold] — zacommituj bieżące zmiany",
        title="[bold red]❌ Dirty Working Tree[/bold red]",
        border_style="red",
    ),
    BudgetExhaustedError: lambda e: Panel(
        f"[red]{e}[/red]\n\n"
        "[yellow]Branch z ostatnią próbą został zachowany do ręcznego wglądu.[/yellow]",
        title="[bold red]❌ Budżet wyczerpany (Fail-Safe)[/bold red]",
        border_style="red",
    ),
    SecurityError: lambda e: Panel(
        f"[red]{e}[/red]",
        title="[bold red]🛡️ Naruszenie bezpieczeństwa[/bold red]",
        border_style="red",
    ),
}
```

### 6.3 Obsługa błędów w `RichCLICallback`

Metody callbacku **nie łapią wyjątków** — propagują je do Orkiestratora, który sam zarządza pętlą. Jedyny wyjątek: `ask_approval` i `ask_clarification` mogą rzucać `KeyboardInterrupt`, który jest łapany w `cli.py::main()`.

---

## 7. Etapy Wdrożenia

### Krok 1: Instalacja zależności (`pyproject.toml`)

**Plik**: `pyproject.toml`

Dodanie biblioteki `rich` do zależności projektu:

```toml
dependencies = [
    "python-dotenv>=1.2.2",
    "ruff>=0.15.8",
    "rich>=14.0.0",
]
```

> **Uwaga**: `prompt_toolkit` nie jest wymagany — `asyncio.to_thread(input, ...)` jest wystarczający dla MVP. `prompt_toolkit` może zostać dodany post-MVP jeśli potrzebna będzie historia input, auto-complete, etc.

**Sprawdzenie**:
- `uv add rich` instaluje się bez konfliktów.
- `from rich.console import Console` działa w Python 3.14+.

---

### Krok 2: Implementacja `CLICallbackProtocol` (Protocol — `src/agents/cli_protocol.py`)

**Plik**: `src/agents/cli_protocol.py`

> Ten plik jest zdefiniowany w planie Orkiestratora (§Krok 3). Implementacja CLI go **nie modyfikuje**, jedynie importuje.

```python
from typing import Protocol, List
from src.models import FileAction, ExecutionTraceLog


class CLICallbackProtocol(Protocol):
    """
    Interfejs (structural typing) do komunikacji Orkiestratora z CLI.
    Implementowany przez RichCLICallback.
    Może być zamockowany w testach Orkiestratora.
    """
    async def display_plan(self, plan: List[FileAction]) -> None: ...
    async def ask_approval(self, prompt: str) -> bool: ...
    async def ask_clarification(self, question: str) -> str: ...
    async def display_diff(self, diff: str) -> None: ...
    async def display_trace(self, trace: ExecutionTraceLog) -> None: ...
    async def display_error(self, message: str) -> None: ...
```

**Sprawdzenie**:
- Interfejs ma dokładnie 6 metod asynchronicznych.
- `mypy` potwierdza, że `RichCLICallback` jest strukturalnie zgodny z `CLICallbackProtocol`.

---

### Krok 3: Implementacja `RichCLICallback` (`src/cli_callback.py`)

**Plik**: `src/cli_callback.py`

Główna klasa implementująca callback z Rich UI:

```python
import asyncio
from typing import List

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.syntax import Syntax

from src.models import (
    FileAction, ExecutionTraceLog, ExecutionTraceLogStatus,
)


STATUS_COLORS = {
    ExecutionTraceLogStatus.PENDING:                    "dim",
    ExecutionTraceLogStatus.CLARIFICATION_NEEDED:       "yellow",
    ExecutionTraceLogStatus.PLAN_APPROVED:              "green",
    ExecutionTraceLogStatus.EXECUTING:                  "blue",
    ExecutionTraceLogStatus.GATEKEEPER_FAILED_RETRYING: "yellow",
    ExecutionTraceLogStatus.FAIL_SAFE_TRIGGERED:        "red",
    ExecutionTraceLogStatus.SUCCESS:                    "bold green",
}

AUTO_APPROVE_WARNING = (
    "[bold red]⚠  TRYB AUTO-APPROVE (--yes) AKTYWNY[/bold red]\n"
    "[red]Wszystkie zatwierdzenia HITL zostaną automatycznie zaakceptowane.\n"
    "NIE zalecane dla produkcyjnych repozytoriów.[/red]"
)


class RichCLICallback:
    """
    Implementacja CLICallbackProtocol z biblioteką Rich.
    Renderuje plan, diff, trace, klaryfikację i approval w terminalu.
    """

    def __init__(self, console: Console, auto_approve: bool = False) -> None:
        self._console = console
        self._auto_approve = auto_approve

        if self._auto_approve:
            self._console.print(Panel(AUTO_APPROVE_WARNING, border_style="red"))

    async def display_plan(self, plan: List[FileAction]) -> None:
        """Renderuje plan wykonania jako Rich Table z FileActions."""
        self._console.print()
        self._console.print("[bold]📋 Plan wykonania[/bold]")

        table = Table(show_header=True, header_style="bold cyan")
        table.add_column("#", style="dim", width=4)
        table.add_column("Typ", style="bold", width=8)
        table.add_column("Ścieżka pliku", style="green")
        table.add_column("Opis zmian", style="white")

        action_styles = {
            "MODIFY": "[yellow]MODIFY[/yellow]",
            "CREATE": "[green]CREATE[/green]",
            "DELETE": "[red]DELETE[/red]",
        }

        for i, action in enumerate(plan, 1):
            styled_type = action_styles.get(
                action.action_type.value, action.action_type.value
            )
            table.add_row(
                str(i),
                styled_type,
                action.file_path,
                action.description,
            )

        self._console.print(table)
        self._console.print()

    async def ask_approval(self, prompt: str) -> bool:
        """
        Wyświetla prompt zatwierdzenia i oczekuje Y/N.
        W trybie --yes automatycznie zwraca True z ostrzeżeniem.
        """
        if self._auto_approve:
            self._console.print(
                f"[dim]{prompt}[/dim] → [yellow]AUTO-APPROVED (--yes)[/yellow]"
            )
            return True

        response = await asyncio.to_thread(
            input, f"{prompt} (Y/n, Enter = Yes): "
        )
        return response.strip().lower() in ("", "y", "yes", "tak")

    async def ask_clarification(self, question: str) -> str:
        """
        Wyświetla pytanie klaryfikacyjne i oczekuje odpowiedzi.
        W trybie --yes zwraca pusty string (brak dodatkowych informacji).
        """
        self._console.print()
        self._console.print(
            Panel(
                question,
                title="[bold yellow]❓ Wymagane doprecyzowanie[/bold yellow]",
                border_style="yellow",
            )
        )

        if self._auto_approve:
            self._console.print(
                "[dim]→ AUTO-SKIP (--yes): brak dodatkowych informacji.[/dim]"
            )
            return ""

        response = await asyncio.to_thread(
            input, "Twoja odpowiedź: "
        )
        return response.strip()

    async def display_diff(self, diff: str) -> None:
        """Renderuje diff zmian z syntax highlighting."""
        self._console.print()
        self._console.print("[bold]📝 Diff zmian:[/bold]")

        syntax = Syntax(
            diff,
            "diff",
            theme="monokai",
            line_numbers=True,
            word_wrap=True,
        )
        self._console.print(syntax)
        self._console.print()

    async def display_trace(self, trace: ExecutionTraceLog) -> None:
        """Renderuje podsumowanie ExecutionTraceLog jako Rich Panels + Table."""
        self._console.print()

        # --- Status panel ---
        status_color = STATUS_COLORS.get(trace.final_status, "white")
        self._console.print(
            Panel(
                f"[{status_color}]{trace.final_status.value}[/{status_color}]",
                title="[bold]📊 Status końcowy[/bold]",
                border_style=status_color.split()[-1],  # extract color name
            )
        )

        # --- Statystyki ---
        stats_table = Table(show_header=False, box=None)
        stats_table.add_column("Klucz", style="dim")
        stats_table.add_column("Wartość", style="bold")
        stats_table.add_row("Retries użyte (globalnie)", str(trace.retries_used))
        stats_table.add_row(
            "Retries per plik",
            ", ".join(
                f"{k}: {v}" for k, v in trace.retries_per_file.items()
            ) or "—",
        )
        stats_table.add_row(
            "Plan (plików)",
            str(len(trace.plan)) if trace.plan else "—",
        )
        self._console.print(stats_table)

        # --- Event Log ---
        if trace.trace_events_log:
            self._console.print()
            self._console.print("[bold]📜 Execution Trace Log:[/bold]")
            for event in trace.trace_events_log:
                # Kolorowanie per prefix
                if event.startswith("[FAIL-SAFE]"):
                    self._console.print(f"  [red]{event}[/red]")
                elif event.startswith("[GATEKEEPER] REJECTED"):
                    self._console.print(f"  [yellow]{event}[/yellow]")
                elif event.startswith("[GATEKEEPER] APPROVED"):
                    self._console.print(f"  [green]{event}[/green]")
                elif event.startswith("[CODER]"):
                    self._console.print(f"  [cyan]{event}[/cyan]")
                elif event.startswith("[ORCHESTRATOR]"):
                    self._console.print(f"  [blue]{event}[/blue]")
                elif event.startswith("[OEM]"):
                    self._console.print(f"  [magenta]{event}[/magenta]")
                else:
                    self._console.print(f"  {event}")

        self._console.print()

    async def display_error(self, message: str) -> None:
        """Renderuje błąd w czerwonym panelu Rich."""
        self._console.print(
            Panel(
                f"[red]{message}[/red]",
                title="[bold red]❌ Błąd[/bold red]",
                border_style="red",
            )
        )
```

**Sprawdzenie**:
- `mypy` potwierdza structural typing z `CLICallbackProtocol`.
- Każda metoda jest `async` (wymagane przez Protocol).
- `ask_approval` i `ask_clarification` używają `asyncio.to_thread(input, ...)` — nie blokują event loop.
- Tryb `--yes` poprawnie auto-zatwierdza.

---

### Krok 4: Implementacja entry pointu CLI (`src/cli.py`)

**Plik**: `src/cli.py`

Pełna implementacja z sekcji 3.1. Kluczowe elementy:
1. `build_argument_parser()` — argparse z subcommand `run`.
2. `async_main(args)` — asynchroniczny pipeline: parse → minimize → DI → orchestrator.run().
3. `main()` — synchroniczny wrapper z `asyncio.run()` + obsługa wyjątków top-level.

**Sprawdzenie**:
- `fixy run ./issue.md` bez -targets → poprawne uruchomienie (pusta lista targets).
- `fixy run ./issue.md -targets src/a.py src/b.py` → 2 pliki w targets.
- `fixy run` bez ścieżki → argparse error.
- `fixy run ./nonexistent.md` → error „Plik nie istnieje".
- `fixy run ./issue.md --yes` → ostrzeżenie o auto-approve.

---

### Krok 5: Wpięcie entry pointu w `main.py` / `pyproject.toml`

**Plik**: `main.py`

```python
from src.cli import main

if __name__ == "__main__":
    main()
```

**Plik**: `pyproject.toml` (opcjonalnie, console script):

```toml
[project.scripts]
fixy = "src.cli:main"
```

Po `uv pip install -e .` (lub `pip install -e .`), komenda `fixy run ...` będzie dostępna globalnie.

**Sprawdzenie**:
- `python main.py run ./issue.md` działa.
- `fixy run ./issue.md` działa (po instalacji console script).

---

### Krok 6: Testy jednostkowe CLICallback (`tests/test_cli_callback.py`)

**Plik**: `tests/test_cli_callback.py`

```python
import pytest
from io import StringIO
from rich.console import Console
from unittest.mock import AsyncMock, patch

from src.cli_callback import RichCLICallback
from src.models import (
    FileAction, ActionType, ExecutionTraceLog, ExecutionTraceLogStatus,
    TaskRequest,
)


@pytest.fixture
def console() -> Console:
    """Console renderujący do StringIO (bez rzeczywistego terminala)."""
    return Console(file=StringIO(), force_terminal=True)


@pytest.fixture
def callback(console: Console) -> RichCLICallback:
    return RichCLICallback(console=console, auto_approve=False)


@pytest.fixture
def auto_callback(console: Console) -> RichCLICallback:
    return RichCLICallback(console=console, auto_approve=True)


# --- display_plan ---

@pytest.mark.asyncio
async def test_display_plan_renders_table(callback: RichCLICallback):
    """Plan wyświetla Rich Table z poprawnymi kolumnami."""
    plan = [
        FileAction(
            action_type=ActionType.MODIFY,
            file_path="src/main.py",
            description="Napraw import",
        ),
        FileAction(
            action_type=ActionType.CREATE,
            file_path="src/utils.py",
            description="Nowy moduł pomocniczy",
        ),
    ]
    await callback.display_plan(plan)
    output = callback._console.file.getvalue()
    assert "src/main.py" in output
    assert "src/utils.py" in output
    assert "MODIFY" in output
    assert "CREATE" in output


# --- ask_approval ---

@pytest.mark.asyncio
async def test_ask_approval_yes(callback: RichCLICallback):
    """Odpowiedź 'y' → True."""
    with patch("src.cli_callback.asyncio.to_thread", return_value="y"):
        result = await callback.ask_approval("Zatwierdzić?")
    assert result is True


@pytest.mark.asyncio
async def test_ask_approval_empty_enter(callback: RichCLICallback):
    """Pusty Enter → True (domyślne Yes)."""
    with patch("src.cli_callback.asyncio.to_thread", return_value=""):
        result = await callback.ask_approval("Zatwierdzić?")
    assert result is True


@pytest.mark.asyncio
async def test_ask_approval_no(callback: RichCLICallback):
    """Odpowiedź 'n' → False."""
    with patch("src.cli_callback.asyncio.to_thread", return_value="n"):
        result = await callback.ask_approval("Zatwierdzić?")
    assert result is False


@pytest.mark.asyncio
async def test_ask_approval_auto_mode(auto_callback: RichCLICallback):
    """Tryb --yes → zawsze True bez pytania."""
    result = await auto_callback.ask_approval("Zatwierdzić?")
    assert result is True


# --- ask_clarification ---

@pytest.mark.asyncio
async def test_ask_clarification_returns_input(callback: RichCLICallback):
    """Zwraca odpowiedź użytkownika (stripped)."""
    with patch("src.cli_callback.asyncio.to_thread", return_value="  src/api.py  "):
        result = await callback.ask_clarification("Podaj ścieżkę pliku")
    assert result == "src/api.py"


@pytest.mark.asyncio
async def test_ask_clarification_auto_mode(auto_callback: RichCLICallback):
    """Tryb --yes → pusty string."""
    result = await auto_callback.ask_clarification("Podaj ścieżkę")
    assert result == ""


# --- display_diff ---

@pytest.mark.asyncio
async def test_display_diff_renders_syntax(callback: RichCLICallback):
    """Diff renderuje się z syntax highlighting (nie rzuca wyjątku)."""
    diff = "--- a/src/main.py\n+++ b/src/main.py\n@@ -1,3 +1,3 @@\n-old\n+new\n same"
    await callback.display_diff(diff)
    output = callback._console.file.getvalue()
    assert "old" in output or "new" in output  # Rich renderuje z kolorami


# --- display_trace ---

@pytest.mark.asyncio
async def test_display_trace_renders_status(callback: RichCLICallback):
    """Trace wyświetla status i eventy."""
    trace = ExecutionTraceLog(
        original_task=TaskRequest(
            problem_definition="Bug w API",
            expected_results="Testy przechodzą",
        ),
        final_status=ExecutionTraceLogStatus.SUCCESS,
        retries_used=1,
        trace_events_log=[
            "[ORCHESTRATOR] Plan zatwierdzony.",
            "[CODER] Attempt 1/3 for src/api.py (MODIFY)",
            "[GATEKEEPER] APPROVED: OK",
        ],
    )
    await callback.display_trace(trace)
    output = callback._console.file.getvalue()
    assert "SUCCESS" in output


# --- display_error ---

@pytest.mark.asyncio
async def test_display_error_renders_panel(callback: RichCLICallback):
    """Błąd renderuje się w czerwonym panelu."""
    await callback.display_error("Coś poszło nie tak")
    output = callback._console.file.getvalue()
    assert "Coś poszło nie tak" in output
```

**Sprawdzenie**:
- Testy nie wymagają rzeczywistego terminala (Rich Console z `file=StringIO()`).
- 10 testów pokrywających wszystkie 6 metod CLICallbackProtocol.
- Testy trybu `--yes` potwierdzają auto-approve.
- Mock'owany `asyncio.to_thread` — brak blocking I/O w testach.

---

### Krok 7: Testy integracyjne CLI (`tests/test_cli_integration.py`)

**Plik**: `tests/test_cli_integration.py`

```python
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from src.cli import build_argument_parser, async_main


def test_argparse_run_with_task_file():
    """Poprawne parsowanie 'run ./issue.md'."""
    parser = build_argument_parser()
    args = parser.parse_args(["run", "./issue.md"])
    assert args.command == "run"
    assert args.task_file == "./issue.md"
    assert args.targets == []
    assert args.yes is False


def test_argparse_run_with_targets():
    """Poprawne parsowanie z -targets."""
    parser = build_argument_parser()
    args = parser.parse_args(["run", "./issue.md", "-targets", "a.py", "b.py"])
    assert args.targets == ["a.py", "b.py"]


def test_argparse_run_with_yes():
    """Poprawne parsowanie --yes."""
    parser = build_argument_parser()
    args = parser.parse_args(["run", "./issue.md", "--yes"])
    assert args.yes is True


def test_argparse_missing_command():
    """Brak subcommand → SystemExit."""
    parser = build_argument_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])
```

**Sprawdzenie**:
- Testy argparse nie wymagają serwisów ani I/O.
- Walidacja poprawności parsowania flag `--yes`, `-targets`.

---

## Podsumowanie Pliku Projektu

```
src/
├── cli.py                             # Entry point: argparse, DI, async pipeline (NEW)
├── cli_callback.py                    # RichCLICallback — implementacja Protokołu (NEW)
├── models.py                          # (bez zmian — konsumowany)
├── exceptions.py                      # (bez zmian — konsumowany, zakłada G-5 ukończone)
├── agents/
│   ├── cli_protocol.py               # CLICallbackProtocol (zdefiniowany w orchestrator-plan)
│   ├── orchestrator.py                # (konsumuje CLICallbackProtocol — bez zmian)
│   └── ...
├── services/
│   ├── parser.py                      # parse_task_markdown() (konsumowany — bez zmian)
│   ├── ast_minimizer.py               # minimize_context() (konsumowany — bez zmian)
│   ├── openrouter_service.py          # (konsumowany — bez zmian)
│   ├── execution.py                   # OEM (konsumowany — bez zmian)
│   └── git_ops.py                     # GitManager (konsumowany — bez zmian)
main.py                                # Zaktualizowany: from src.cli import main (MODIFY)
pyproject.toml                         # + rich, + [project.scripts] (MODIFY)
tests/
├── test_cli_callback.py               # Unit testy RichCLICallback (NEW — 10 testów)
├── test_cli_integration.py            # Testy argparse + DI (NEW — 4 testy)
```

### Zależności od innych planów:
| Plan | Status | Wymagany przez CLI? |
|---|---|---|
| Orchestrator (`orchestrator-agent-plan.md`) | ✅ Gotowy | **TAK** — definiuje `CLICallbackProtocol` i `OrchestratorService.run()` |
| Parser (`parser-plan.md`) | 🟡 Do rozbudowy (G-7) | **TAK** — `parse_task_markdown()` wywoływana z `cli.py` |
| AST Minimizer (w `parser-plan.md`) | 🟡 Do rozbudowy (G-7) | **TAK** — `minimize_context()` wywoływana z `cli.py` |
| Exceptions (`src/exceptions.py`) | 🟡 Do zrobienia (G-5) | **TAK** — importowane w `cli.py` error handling |
| LLM Service | ✅ Gotowy | **TAK** — instancjonowany w DI wewnątrz `cli.py` |
| Coder Agent | ✅ Gotowy | Pośrednio — wstrzykiwany do Orkiestratora |
| Gatekeeper Agent | ✅ Gotowy | Pośrednio — wstrzykiwany do Orkiestratora |
| Git/OEM Manager | 🟡 Do rozbudowy (G-6) | **TAK** — instancjonowane w DI wewnątrz `cli.py` |
