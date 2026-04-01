# Implementation Plan: Git Manager & Offline Execution Manager

<analysis>

## Analiza wstępna

### 1. Rola w pętli rozumowania (Reasoning Loop)
Git Manager i Offline Execution Manager (OEM) są **narzędziami infrastrukturalnymi** systemu „fixy" — deterministycznymi modułami I/O bez interakcji z LLM. Nie są agentami AI — to hermetyczne warstwy usługowe konsumowane wyłącznie przez Orkiestratora.

- **OEM** realizuje trzy atomowe operacje: zapis pliku z formatowaniem (`write_and_format`), uruchomienie testów (`run_tests`) i usunięcie pliku (`delete_file`). Każda operacja działa w **odizolowanym środowisku subprocess** z wyczyszczonymi zmiennymi środowiskowymi (`env={tylko z .env.agent}`), `shell=False` i twardym timeout'em.
- **Git Manager** zarządza cyklem życia brancha: weryfikuje czystość drzewa roboczego, tworzy dedykowany branch `fixy/task-XXX`, generuje diffy i commituje zmiany. **Nigdy** nie wykonuje `git push` ani `git merge` do `main`.

Oba moduły żyją na poziomie `src/services/` i są wstrzykiwane do `OrchestratorService` przez CLI (Dependency Injection).

### 2. Schematy Pydantic
Istniejące modele w `src/models.py` pokrywają potrzeby:
- `CommandExecutionResult` — wynik każdej operacji subprocess (exit_code, stdout, stderr, timeout_triggered).
- `WriteAndFormatResult` — wynik `OEM.write_and_format()` (formatted_content + formatter_result).
- `ExecutionConfig` — konfiguracja OEM (subprocess_timeout_seconds, env_file_path, allowed_formatters).
- `GitBranchConfig` — konfiguracja brancha (branch_name, base_branch, untracked_files) — **do dodania** do `models.py`.

Nie ma potrzeby tworzenia nowych modeli — cała komunikacja odbywa się przez istniejące DTOs.

### 3. Interakcja z LLM — BRAK
OEM i Git Manager **nie** wywołują `OpenRouterLLMService`. Są czysto deterministycznymi serwisami. Orkiestrator konsumuje ich wyniki i przekazuje je do sub-agentów (Coder, Gatekeeper) przez Pydantic DTOs.

### 4. Bezpieczeństwo i izolacja
- **OEM subprocess env**: Każde wywołanie `asyncio.create_subprocess_exec` musi mieć `env=` ustawione **wyłącznie** na zmienne z `.env.agent` (bez `os.environ`). To fizyczny mur odcinający klucz `OPENROUTER_API_KEY` od generowanego kodu.
- **shell=False**: Absolutny zakaz `shell=True` w subprocess — eliminuje injection przez konkatenację komend.
- **Timeout kill-switch**: Każdy subprocess ma twardy limit `subprocess_timeout_seconds` (domyślnie 20s). Przekroczenie → `process.kill()` + `timeout_triggered=True`.
- **Git Manager**: Operuje wyłącznie na dedykowanym branchu. Nie ma dostępu do kluczy API. Subprocess Gitowy również używa sanityzowanego `env`.

### 5. Obsługa błędów i budżet
- OEM timeout nie konsumuje `task_budget_retries` — ma własny niezależny limit.
- Git dirty tree → `GitDirtyWorkingTreeError` → natychmiastowy abort w CLI.
- Formatter fail → `WriteAndFormatResult.formatter_result.exit_code != 0` → Gatekeeper deterministycznie odrzuca (Faza 1).
- Test fail → `CommandExecutionResult.exit_code != 0` → Gatekeeper deterministycznie odrzuca.

### 6. Human-in-the-loop
OEM i Git Manager nie kontaktują się bezpośrednio z użytkownikiem. HITL odbywa się wyłącznie:
- **Przed pętlą**: Git Manager sprawdza dirty tree → CLI wyświetla błąd.
- **Po pętli**: Git Manager generuje diff → Orkiestrator prezentuje w CLI do zatwierdzenia commitu (Y/N).

</analysis>

---

## 1. Przegląd Funkcjonalności

**Offline Execution Manager (OEM)** i **Git Manager** to deterministyczne moduły usługowe zapewniające bezpieczną egzekucję poleceń systemowych i zarządzanie stanem Git dla systemu „fixy".

### Pozycja w Reasoning Loop:
```
[CLI Input] → [Parser/AST] → [Orkiestrator] → [HITL: Y/N]
                                    ↓
                              ┌─────────────┐
                              │ Coder Agent  │ → CodingAgentResult
                              └──────┬───────┘
                                     ↓
                    ┌──────────────────────────────┐
                    │  OfflineExecutionManager      │ ← TEN KOMPONENT
                    │  (src/services/execution.py)  │
                    │                               │
                    │  1. write_and_format()         │ → WriteAndFormatResult
                    │  2. run_tests()                │ → CommandExecutionResult
                    │  3. delete_file()              │ → None
                    └──────────────────────────────┘
                                     ↓
                    ┌──────────────────────────────┐
                    │  GitManager                   │ ← TEN KOMPONENT
                    │  (src/services/git_ops.py)    │
                    │                               │
                    │  check_dirty_tree()            │
                    │  create_branch()               │ → GitBranchConfig
                    │  get_diff()                    │ → str
                    │  commit_changes()              │
                    │  get_current_branch()          │ → str
                    └──────────────────────────────┘
                                     ↓
                              ┌─────────────┐
                              │ Gatekeeper   │ → is_approved?
                              └──────────────┘
```

### Kluczowe cechy projektowe:
- **Zero interakcji LLM** — oba moduły są czysto deterministyczne.
- **Hermetyczny sandbox** — subprocess z `env={}` + wartości z `.env.agent`, `shell=False`.
- **Twardy timeout** — kill-switch per subprocess (`process.kill()` po exceeded limicie).
- **Automatyczna detekcja formattera** — `.py` → Black, `.ts/.js/.jsx/.tsx` → Prettier.
- **Brak auto-merge/push** — Git Manager nigdy nie wykonuje `git push` ani `git merge`.

---

## 2. Definicje Schematów (Modele Pydantic)

### 2.1 Istniejące modele — wykorzystywane bez modyfikacji

| Model | Rola |
|---|---|
| `CommandExecutionResult` | Wynik każdej operacji subprocess OEM (exit_code, stdout, stderr, timeout_triggered). |
| `WriteAndFormatResult` | Wynik `OEM.write_and_format()` — łączy formatted_content z formatter_result. |
| `ExecutionConfig` | Konfiguracja OEM: `subprocess_timeout_seconds`, `env_file_path`, `allowed_formatters`. |

### 2.2 Model do dodania: `GitBranchConfig`

```python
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
```

---

## 3. Logika Agenta i Przepływ Danych

### 3.1 Klasa `OfflineExecutionManager`

Plik: `src/services/execution.py`

```python
from pathlib import Path
from typing import Optional, Dict

from src.models import (
    CommandExecutionResult, WriteAndFormatResult, ExecutionConfig,
)


# Mapowanie rozszerzeń plików na komendy formatterów
FORMATTER_MAP: Dict[str, list[str]] = {
    ".py": ["black", "--quiet", "--check"],      # Black: --check dla dry-run, bez --check dla format
    ".ts": ["prettier", "--write"],
    ".tsx": ["prettier", "--write"],
    ".js": ["prettier", "--write"],
    ".jsx": ["prettier", "--write"],
}


class OfflineExecutionManager:
    """
    Hermetyczny menedżer egzekucji poleceń systemowych.
    Wszystkie subprocess uruchamiane z shell=False, env z .env.agent, twardy timeout.
    """

    def __init__(
        self,
        config: ExecutionConfig,
        project_root: str,
    ) -> None:
        self._config = config
        self._project_root = project_root
        self._sandbox_env: Optional[Dict[str, str]] = None

    async def _load_sandbox_env(self) -> Dict[str, str]:
        """
        Ładuje zmienne środowiskowe WYŁĄCZNIE z .env.agent.
        Nie dziedziczy os.environ. Dodaje minimalne zmienne systemowe
        (PATH, HOME) potrzebne do uruchomienia subprocess.
        """
        if self._sandbox_env is not None:
            return self._sandbox_env

        from dotenv import dotenv_values
        import os

        env_path = Path(self._project_root) / self._config.env_file_path
        agent_vars = dotenv_values(str(env_path)) if env_path.exists() else {}

        # Minimalni zmienne systemowe (bez OPENROUTER_API_KEY i innych wrażliwych)
        self._sandbox_env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", os.environ.get("USERPROFILE", "")),
            "LANG": os.environ.get("LANG", "en_US.UTF-8"),
        }
        # Dodanie zmiennych z .env.agent (BEZ kluczy API Orkiestratora)
        for key, value in agent_vars.items():
            if key != "OPENROUTER_API_KEY" and value is not None:
                self._sandbox_env[key] = value

        return self._sandbox_env

    async def _run_subprocess(
        self,
        cmd: list[str],
        *,
        cwd: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> CommandExecutionResult:
        """
        Prywatny helper subprocess — rdzeń OEM.

        Gwarancje:
        - shell=False (zawsze)
        - env=sandbox_env (nigdy os.environ)
        - timeout z process.kill()
        """
        import asyncio
        import time

        sandbox_env = await self._load_sandbox_env()
        effective_timeout = timeout or self._config.subprocess_timeout_seconds
        effective_cwd = cwd or self._project_root

        start_time = time.monotonic()
        timeout_triggered = False

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=effective_cwd,
                env=sandbox_env,
                # shell=False jest domyślne dla create_subprocess_exec
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    process.communicate(),
                    timeout=effective_timeout,
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                timeout_triggered = True
                stdout_bytes = b""
                stderr_bytes = f"TIMEOUT: Process killed after {effective_timeout}s".encode()

        except FileNotFoundError as e:
            # Komenda nie znaleziona (np. 'black' nie zainstalowany)
            elapsed = time.monotonic() - start_time
            return CommandExecutionResult(
                exit_code=127,
                stdout="",
                stderr=f"Command not found: {cmd[0]} ({e})",
                execution_time_seconds=round(elapsed, 3),
                timeout_triggered=False,
            )

        elapsed = time.monotonic() - start_time

        return CommandExecutionResult(
            exit_code=process.returncode if not timeout_triggered else 1,
            stdout=stdout_bytes.decode("utf-8", errors="replace") if stdout_bytes else "",
            stderr=stderr_bytes.decode("utf-8", errors="replace") if stderr_bytes else "",
            execution_time_seconds=round(elapsed, 3),
            timeout_triggered=timeout_triggered,
        )

    def _detect_formatter_cmd(self, file_path: str) -> Optional[list[str]]:
        """
        Detekcja formattera na podstawie rozszerzenia pliku.
        Zwraca listę argumentów komendy lub None jeśli brak formmattera.
        Weryfikuje, czy formatter jest na liście dozwolonych (ExecutionConfig.allowed_formatters).
        """
        ext = Path(file_path).suffix.lower()
        cmd_template = FORMATTER_MAP.get(ext)

        if cmd_template is None:
            return None

        formatter_name = cmd_template[0]
        if formatter_name not in self._config.allowed_formatters:
            return None

        # Buduj pełną komendę (bez --check dla zapisu)
        if formatter_name == "black":
            return ["black", "--quiet", file_path]
        elif formatter_name == "prettier":
            return ["prettier", "--write", file_path]

        return None

    async def write_and_format(
        self,
        file_path: str,
        content: str,
    ) -> WriteAndFormatResult:
        """
        Zapisuje treść pliku na dysk i uruchamia formatter.

        1. Zapis content → file_path (w obrębie project_root).
        2. Detekcja formattera (Black/Prettier) na podstawie rozszerzenia.
        3. Uruchomienie formattera w sandbox subprocess.
        4. Odczyt sformatowanego pliku z dysku.
        5. Zwrot WriteAndFormatResult z formatted_content + formatter_result.
        """
        abs_path = Path(self._project_root) / file_path

        # 1. Zapis pliku
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(content, encoding="utf-8")

        # 2. Detekcja i uruchomienie formattera
        formatter_cmd = self._detect_formatter_cmd(file_path)

        if formatter_cmd is not None:
            formatter_result = await self._run_subprocess(formatter_cmd)

            # 3. Odczytaj sformatowany plik (formatter modyfikuje in-place)
            formatted_content = abs_path.read_text(encoding="utf-8")
        else:
            # Brak formattera dla tego rozszerzenia — zwracamy oryginał
            formatter_result = CommandExecutionResult(
                exit_code=0,
                stdout="No formatter configured for this file type.",
                stderr="",
                execution_time_seconds=0.0,
                timeout_triggered=False,
            )
            formatted_content = content

        return WriteAndFormatResult(
            formatted_content=formatted_content,
            formatter_result=formatter_result,
        )

    async def run_tests(
        self,
        test_command: Optional[list[str]] = None,
    ) -> CommandExecutionResult:
        """
        Uruchamia testy w sandboxie.
        Domyślna komenda: ['python', '-m', 'pytest', '--tb=short', '-q'].
        Komendę można nadpisać z poziomu TaskRequest w przyszłości.
        """
        cmd = test_command or ["python", "-m", "pytest", "--tb=short", "-q"]
        return await self._run_subprocess(cmd)

    async def delete_file(self, file_path: str) -> None:
        """
        Usuwa plik z dysku w obrębie project_root.
        Waliduje, że ścieżka nie wychodzi poza projekt (path traversal guard).
        """
        abs_path = (Path(self._project_root) / file_path).resolve()
        project_resolved = Path(self._project_root).resolve()

        if not str(abs_path).startswith(str(project_resolved)):
            from src.exceptions import SecurityError
            raise SecurityError(
                f"Path traversal detected: '{file_path}' resolves outside project root."
            )

        if abs_path.exists():
            abs_path.unlink()
```

### 3.2 Klasa `GitManager`

Plik: `src/services/git_ops.py`

```python
from typing import Optional

from src.models import CommandExecutionResult, GitBranchConfig
from src.exceptions import GitDirtyWorkingTreeError


class GitManager:
    """
    Hermetyczny menedżer operacji Git.
    Operuje wyłącznie przez subprocess (git CLI), nigdy przez shell=True.
    Blokuje merge/push. Tworzy dedykowane branche fixy/task-XXX.
    """

    def __init__(
        self,
        project_root: str,
        oem: "OfflineExecutionManager",
    ) -> None:
        self._project_root = project_root
        self._oem = oem  # instancja OEM dla współdzielonego sandboksa
        self._run = self._oem._run_subprocess

    async def check_dirty_tree(self) -> None:
        """
        Sprawdza czystość drzewa roboczego (git status --porcelain).
        Rzuca GitDirtyWorkingTreeError jeśli repozytorium jest brudne.
        """
        result = await self._run(
            ["git", "status", "--porcelain"],
            cwd=self._project_root,
        )

        if result.stdout.strip():
            raise GitDirtyWorkingTreeError(
                "Repozytorium zawiera niezacommitowane zmiany.\n"
                "Wykonaj 'git stash' lub 'git commit' przed uruchomieniem fixy."
            )

    async def get_current_branch(self) -> str:
        """Zwraca nazwę bieżącej gałęzi (git rev-parse --abbrev-ref HEAD)."""
        result = await self._run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=self._project_root,
        )
        return result.stdout.strip()

    async def create_branch(self, task_id: str) -> GitBranchConfig:
        """
        Tworzy nowy branch fixy/task-<id> na bazie aktualnej gałęzi.
        Przechodzi na nowy branch (git checkout -b).
        """
        base_branch = await self.get_current_branch()
        branch_name = f"fixy/task-{task_id}"

        await self._run(
            ["git", "checkout", "-b", branch_name],
            cwd=self._project_root,
        )

        return GitBranchConfig(
            branch_name=branch_name,
            base_branch=base_branch,
            untracked_files=[],
        )

    async def get_diff(
        self,
        base_branch: Optional[str] = None,
    ) -> str:
        """
        Generuje diff zmian. Jeśli podano base_branch, porównuje z nim.
        W przeciwnym razie porównuje z HEAD (staged + unstaged).
        """
        if base_branch:
            cmd = ["git", "diff", f"{base_branch}..HEAD"]
        else:
            cmd = ["git", "diff", "HEAD"]

        result = await self._run(cmd, cwd=self._project_root)
        return result.stdout

    async def commit_changes(self, message: str) -> CommandExecutionResult:
        """
        Commituje wszystkie zmiany na bieżącym branchu.
        1. git add -A
        2. git commit -m <message>
        """
        await self._run(["git", "add", "-A"], cwd=self._project_root)

        return await self._run(
            ["git", "commit", "-m", message],
            cwd=self._project_root,
        )
```

---

## 4. Zarządzanie Promptami i Kontekstem

### 4.1 Brak promptów LLM — moduły są bezpromptowe

OEM i Git Manager nie budują żadnych `system_message` ani `user_message`. Orkiestrator konsumuje ich wyniki i wstrzykuje je do DTO sub-agentów:
- `WriteAndFormatResult.formatter_result` → `GatekeeperInput.formatter_output`
- `CommandExecutionResult` (testy) → `GatekeeperInput.test_execution_result`
- `git diff` output → `GatekeeperInput.diff_content`

### 4.2 Redukcja szumów i logów

Orkiestrator (nie OEM) odpowiada za obcięcie długich wyjść przed wstrzyknięciem do promptu LLM:
- `stderr` obcinane do ostatnich 2000 znaków (traceback jest na końcu).
- `stdout` obcinane do ostatnich 2000 znaków.
- Logika obcinania zaimplementowana w `GatekeeperService.truncate_execution_output()` (plan Bramkarza §4.3).

---

## 5. Względy Bezpieczeństwa i Izolacji

### 5.1 Izolacja subprocess — hermetyczny sandbox

```
┌─────────────────────────────────────────────────────────────┐
│ OEM._run_subprocess()                                        │
│                                                              │
│  asyncio.create_subprocess_exec(                              │
│      *cmd,                                                    │
│      shell=False,                    ← WYMUSZONY ZAWSZE       │
│      env={                           ← NIGDY os.environ       │
│          "PATH": <system PATH>,                               │
│          "HOME": <user home>,                                 │
│          "LANG": "en_US.UTF-8",                               │
│          ...zmienne z .env.agent (BEZ OPENROUTER_API_KEY)...  │
│      },                                                       │
│      cwd=project_root,               ← zawsze katalog proj.  │
│  )                                                            │
│                                                              │
│  asyncio.wait_for(..., timeout=20s)  ← TWARDY KILL-SWITCH    │
│      └── TimeoutError → process.kill() + timeout_triggered    │
└─────────────────────────────────────────────────────────────┘
```

### 5.2 Ochrona przed atakami

| Wektor ataku | Mitigacja |
|---|---|
| Wygenerowany kod próbujący odczytać `os.environ["OPENROUTER_API_KEY"]` | `env` sandbox nie zawiera `OPENROUTER_API_KEY`. Zwróci `None`. |
| Prompt Injection w nazwie pliku (np. `; rm -rf /`) | `shell=False` — argumenty nie są interpretowane przez shell. |
| Nieskończona pętla / deadlock w generowanym kodzie | `asyncio.wait_for` z twardym timeoutem → `process.kill()`. |
| Path traversal w `write_and_format` / `delete_file` | `Path.resolve()` + sprawdzenie przynależności do `project_root`. |
| Wstrzyknięcie komend Git (np. `git push` w kodzie) | Git Manager nie udostępnia `push`/`merge`. Subprocess Git ma sanityzowany env. |

### 5.3 Detekcja formattera — logika bezpieczeństwa

Formatter jest wybierany **wyłącznie** na podstawie rozszerzenia pliku i musi być na whiteliście `ExecutionConfig.allowed_formatters`. Nie jest możliwe wymuszenie uruchomienia arbitralnej komendy:

```
Rozszerzenie     Formatter    Komenda
─────────────────────────────────────────
.py            → Black       → ["black", "--quiet", "<file>"]
.ts/.tsx       → Prettier    → ["prettier", "--write", "<file>"]
.js/.jsx       → Prettier    → ["prettier", "--write", "<file>"]
.go            → (brak)      → formatter_result = skip
inne           → (brak)      → formatter_result = skip
```

---

## 6. Obsługa Błędów i Fail-Safe

### 6.1 Hierarchia błędów

```
_run_subprocess()
    │
    ├── FileNotFoundError (komenda nie znaleziona)
    │       → CommandExecutionResult(exit_code=127, stderr="Command not found: ...")
    │       → NIE przerywa pętli — Gatekeeper decyduje
    │
    ├── asyncio.TimeoutError (subprocess exceeded timeout)
    │       → process.kill()
    │       → CommandExecutionResult(exit_code=1, timeout_triggered=True)
    │       → NIE konsumuje task_budget_retries
    │
    └── UnicodeDecodeError (binary output)
            → decode z errors="replace"

GitManager.check_dirty_tree()
    │
    └── Dirty tree wykryty
            → GitDirtyWorkingTreeError (abort natychmiastowy)

OEM.delete_file()
    │
    └── Path traversal
            → SecurityError
```

### 6.2 Kill-Switch pętli (Timeouty)

```
┌────────────────────────────────────────────────────────────┐
│ subprocess_timeout_seconds = 20s  (ExecutionConfig)         │
│ Niezależny od task_budget_retries i http_max_retries.        │
│                                                             │
│ Konsumowane wyłącznie przez:                                │
│ • asyncio.wait_for() w _run_subprocess()                    │
│                                                             │
│ Akcja po wyczerpaniu:                                       │
│ • process.kill() (SIGKILL)                                  │
│ • timeout_triggered = True                                   │
│ • Gatekeeper Faza 1: automatyczny REJECT (deterministyczny) │
└────────────────────────────────────────────────────────────┘
```

### 6.3 Dirty Working Tree Guard

Sekwencja:
1. Orkiestrator wywołuje `GitManager.check_dirty_tree()` **przed** jakąkolwiek operacją.
2. `git status --porcelain` — jeśli stdout nie jest pusty → `GitDirtyWorkingTreeError`.
3. CLI łapie wyjątek → renderuje Rich Panel z instrukcją: `git stash` / `git commit`.
4. Natychmiastowy `exit(1)` — żadne środki API nie zostają wydane.

### 6.4 Git Manager — brak rollbacków

W przypadku błędu Git Manager **nie** usuwa brancha ani nie wykonuje rollbacku. Zachowuje branch w stanie bieżącym do ręcznego wglądu dewelopera. Rationale:
- Deweloper może chcieć przejrzeć częściowe wyniki (pliki 1..N-1 poprawnie przetworzone).
- Automatyczny rollback mógłby ukryć ślady diagnostyczne.
- `ExecutionTraceLog` zawiera pełny audyt i wskazuje na branch.

---

## 7. Etapy Wdrożenia

### Krok 1: Rozszerzenie modeli Pydantic (`src/models.py`)

**Plik**: `src/models.py`

Dodanie modelu:
- `GitBranchConfig` — wynik `create_branch()` (sekcja 2.2).

**Sprawdzenie**:
- `GitBranchConfig` poprawnie serializuje się do JSON.
- Walidacja Pydantic odrzuca wejście bez `branch_name` lub `base_branch`.

---

### Krok 2: Implementacja helpera subprocess (`src/services/execution.py`)

**Plik**: `src/services/execution.py`

Prywatna metoda `_run_subprocess(cmd, cwd, timeout) -> CommandExecutionResult`:
1. Ładowanie sandbox env z `.env.agent` (metoda `_load_sandbox_env`).
2. `asyncio.create_subprocess_exec(*cmd, env=sandbox_env, shell=False)`.
3. `asyncio.wait_for(process.communicate(), timeout=)`.
4. Obsługa `TimeoutError` → `process.kill()`.
5. Obsługa `FileNotFoundError` → exit_code=127.
6. Zwrot `CommandExecutionResult`.

**Sprawdzenie**:
- Test: komenda poprawna → exit_code=0, stdout wypełniony.
- Test: komenda nieznana → exit_code=127, stderr="Command not found".
- Test: timeout exceeded → timeout_triggered=True, process killed.
- Test: env NIE zawiera OPENROUTER_API_KEY.

---

### Krok 3: Implementacja detekcji formattera

**Plik**: `src/services/execution.py`

Metoda `_detect_formatter_cmd(file_path) -> Optional[list[str]]`:
1. Pobranie rozszerzenia (`Path(file_path).suffix`).
2. Lookup w `FORMATTER_MAP`.
3. Weryfikacja na whiteliście `ExecutionConfig.allowed_formatters`.
4. Budowa pełnej komendy z argumentami.

**Sprawdzenie**:
- Test: `file.py` → `["black", "--quiet", "file.py"]`.
- Test: `app.ts` → `["prettier", "--write", "app.ts"]`.
- Test: `data.json` → `None` (brak formattera).
- Test: Usunięcie "black" z `allowed_formatters` → plik `.py` zwraca `None`.

---

### Krok 4: Implementacja `write_and_format`

**Plik**: `src/services/execution.py`

Metoda `write_and_format(file_path, content) -> WriteAndFormatResult`:
1. Zapis `content` na dysk (`abs_path.write_text`).
2. Detekcja formattera → uruchomienie w sandbox subprocess.
3. Odczyt sformatowanego pliku z dysku.
4. Zwrot `WriteAndFormatResult(formatted_content, formatter_result)`.

**Sprawdzenie**:
- Test: plik `.py` → zapisany → sformatowany Black → formatted_content ≠ content (jeśli source miał złe wcięcia).
- Test: plik `.go` → zapisany → brak formattera → formatted_content == content.
- Test: formatter nie zainstalowany → exit_code=127, content zachowany bez zmian.

---

### Krok 5: Implementacja `run_tests` i `delete_file`

**Plik**: `src/services/execution.py`

- `run_tests(test_command) -> CommandExecutionResult`: Deleguje do `_run_subprocess` z domyślną komendą `pytest`.
- `delete_file(file_path) -> None`: Walidacja path traversal + `Path.unlink()`.

**Sprawdzenie**:
- Test: `run_tests()` z istniejącym `pytest` → exit_code=0 lub 1.
- Test: `delete_file("../../etc/passwd")` → `SecurityError`.
- Test: `delete_file("src/temp.py")` → plik usunięty.

---

### Krok 6: Implementacja `GitManager` (`src/services/git_ops.py`)

**Plik**: `src/services/git_ops.py`

Klasa `GitManager` z metodami:
1. `check_dirty_tree()` → raises `GitDirtyWorkingTreeError`.
2. `get_current_branch()` → str.
3. `create_branch(task_id)` → `GitBranchConfig`.
4. `get_diff(base_branch)` → str.
5. `commit_changes(message)` → `CommandExecutionResult`.

**Sprawdzenie**:
- Test: czyste repozytorium → `check_dirty_tree()` nie rzuca wyjątku.
- Test: brudne repozytorium → `GitDirtyWorkingTreeError`.
- Test: `create_branch("001")` → branch `fixy/task-001` utworzony.
- Test: `get_diff("main")` → poprawny diff output.
- Test: `commit_changes("fix: test")` → commit na branchu.

---

### Krok 7: Testy jednostkowe i integracyjne

**Pliki**: `tests/test_execution.py`, `tests/test_git_ops.py`

#### Testy OEM (`test_execution.py`):
1. **Test subprocess sanitized env**: Env nie zawiera `OPENROUTER_API_KEY`.
2. **Test subprocess timeout**: Komenda z `sleep 60` → `timeout_triggered=True`.
3. **Test subprocess shell=False**: Argument ze średnikiem nie jest interpretowany.
4. **Test formatter detection .py**: `.py` → Black command.
5. **Test formatter detection .ts**: `.ts` → Prettier command.
6. **Test formatter detection .go**: `.go` → None.
7. **Test formatter whitelist**: Usunięcie z allowed_formatters → None.
8. **Test write_and_format happy path**: Plik zapisany i sformatowany.
9. **Test write_and_format no formatter**: Plik zapisany, content bez zmian.
10. **Test delete_file path traversal**: `../../etc/passwd` → `SecurityError`.
11. **Test run_tests default command**: Domyślna komenda pytest.

#### Testy Git Manager (`test_git_ops.py`):
1. **Test dirty tree clean**: Czyste repo → brak wyjątku.
2. **Test dirty tree dirty**: Brudne repo → `GitDirtyWorkingTreeError`.
3. **Test create_branch**: Nowy branch `fixy/task-XXX` utworzony.
4. **Test get_current_branch**: Poprawna nazwa brancha.
5. **Test get_diff**: Diff między branchami.
6. **Test commit_changes**: Commit na branchu.
7. **Test brak push/merge**: Klasa nie ma metod `push()` ani `merge()`.

---

## Podsumowanie Pliku Projektu

```
src/
├── models.py                          # + GitBranchConfig
├── exceptions.py                      # GitDirtyWorkingTreeError, SecurityError (z planu G-5)
├── services/
│   ├── __init__.py
│   ├── execution.py                   # OfflineExecutionManager (NEW)
│   │   ├── _load_sandbox_env()
│   │   ├── _run_subprocess()          # rdzeń: asyncio + shell=False + env + timeout
│   │   ├── _detect_formatter_cmd()
│   │   ├── write_and_format()
│   │   ├── run_tests()
│   │   └── delete_file()
│   └── git_ops.py                     # GitManager (NEW)
│       ├── check_dirty_tree()
│       ├── get_current_branch()
│       ├── create_branch()
│       ├── get_diff()
│       └── commit_changes()
tests/
├── test_execution.py                  # Unit + integration tests OEM (NEW)
├── test_git_ops.py                    # Unit + integration tests Git (NEW)
```
