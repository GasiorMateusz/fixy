# Implementation Plan: Narzędzia Otoczenia — Parser Markdown i Context Minimizer (AST)

<analysis>

## Analiza wstępna

### 1. Rola w pętli rozumowania (Reasoning Loop)
Parser Markdown i AST Context Minimizer to **narzędzia wstępne** systemu „fixy" — deterministyczne moduły uruchamiane na samym początku pętli rozumowania, **przed** jakimkolwiek wywołaniem LLM. Nie są agentami AI.

- **Parser Markdown (`MarkdownParser`)**: Parsuje plik zgłoszeniowy użytkownika (np. `task.md`) do ustrukturyzowanego obiektu `TaskRequest`. Używa wyrażeń regularnych do dopasowania nagłówków `## Definicja problemu (*)`, `## Oczekiwany rezultat (*)`, `## Proponowane rozwiązanie`. Waliduje obecność wymaganych sekcji i czyści komentarze HTML.
- **AST Context Minimizer (`ASTContextMinimizer`)**: Parsuje pliki źródłowe Pythona przez moduł `ast` i redukuje ich drzewo do sygnatur (klasy, funkcje, dekoratory, importy) z obciętymi ciałami (`pass` / `...`). Obsługuje **expansion zones** — pozwala Orkiestratorowi zażądać rozwinięcia wybranej funkcji/klasy do pełnego kodu.

Oba moduły żyją na poziomie `src/services/` i są konsumowane przez CLI (DI) przed wstrzyknięciem wyników do `OrchestratorInput`.

### 2. Schematy Pydantic
Istniejące modele pokrywają potrzeby:
- `TaskRequest` — wynik parsera Markdown (problem_definition, expected_results, proposed_solution).
- `MinimizedContext` — wynik minimalizacji AST (file_path, original_lines, minimized_content).

Nie ma potrzeby tworzenia nowych modeli Pydantic. Oba wyjścia są już zdefiniowane w `src/models.py`.

### 3. Interakcja z LLM — BRAK
Parser i AST Minimizer **nie** wywołują `OpenRouterLLMService`. Są czysto deterministycznymi transformatorami tekstu. Ich wyniki trafiają do Orkiestratora, który buduje z nich `system_message` i `user_message` dla LLM.

### 4. Bezpieczeństwo i izolacja
- **Brak RCE**: `ast.parse()` dokonuje wyłącznie statycznej analizy drzewa AST — nie wykonuje kodu (brak `eval()`, `exec()`, `compile()` z trybem "exec").
- **Path Traversal Guard**: Parser waliduje, czy ścieżka pliku leży w obrębie `project_root` (CWD).
- **Brak połączeń sieciowych**: Zero callów HTTP. Moduły operują wyłącznie na lokalnym systemie plików.
- **Bezpieczne odczytywanie plików**: Ograniczenie rozmiaru pliku wejściowego (np. max 50 000 linii) chroni przed atakiem memory exhaustion.

### 5. Obsługa błędów
- **Parser Markdown**: Brak wymaganej sekcji → `ValueError` → CLI prosi o poprawę pliku (nie zużywamy tokenów LLM).
- **AST Minimizer**: `SyntaxError` → fallback do surowego tekstu obciętego do 500 linii.
- **Ograniczenie MVP**: AST minimalizacja TYLKO dla plików Python (`.py`). Pliki TypeScript (`.ts`), Go (`.go`) i inne → fallback do surowego tekstu obciętego do 500 linii.

### 6. Human-in-the-loop
Parser i Minimizer nie kontaktują się z użytkownikiem. HITL odbywa się jedynie gdy:
- Parser wykryje brak wymaganych sekcji → CLI (nie parser!) wyświetla błąd i prosi o poprawę.
- AST minimalizacja nie powiedzie się → CLI wyświetla ostrzeżenie (warning), ale kontynuuje z fallbackiem.

</analysis>

---

## 1. Przegląd Funkcjonalności

**Parser Markdown** i **AST Context Minimizer** to deterministyczne narzędzia wstępne uruchamiane na początku pętli rozumowania, zanim jakiekolwiek środki API zostaną wydane.

### Pozycja w Reasoning Loop:
```
Użytkownik
    │
    │  fixy run ./issue.md -targets src/api.py src/utils.py
    ▼
┌───────────────────────────────────────────────────┐
│                   src/cli.py                       │
│                                                    │
│  1. parse_task_markdown("./issue.md")              │
│     ├── MarkdownParser                             │ ← TEN KOMPONENT
│     └── → TaskRequest                              │
│                                                    │
│  2. minimize_context("src/api.py")                 │
│     ├── ASTContextMinimizer                        │ ← TEN KOMPONENT
│     └── → MinimizedContext                          │
│                                                    │
│  3. OrchestratorInput(                             │
│       task=TaskRequest,                             │
│       minimized_contexts=[MinimizedContext, ...],    │
│       target_files=[...],                           │
│       project_root=cwd,                             │
│     )                                               │
│                                                    │
│  4. OrchestratorService.run(input, cli_callback)   │
└───────────────────────────────────────────────────┘
```

### Kluczowe cechy projektowe:
- **Zero interakcji LLM** — oba moduły są czysto deterministyczne.
- **Fail-fast parsing** — brak wymaganej sekcji Markdown → natychmiastowy błąd, zero zużytych tokenów.
- **Drastyczna redukcja kontekstu** — plik 3000 linii → ~300 linii sygnatur + opcjonalne expansion zones.
- **Bezpieczna analiza AST** — `ast.parse()` bez `eval()`, bez RCE.
- **MVP: Python-only AST** — minimalizacja AST tylko dla `.py`; inne języki → fallback do raw text.

---

## 2. Definicje Schematów (Modele Pydantic)

### 2.1 Istniejące modele — wykorzystywane bez modyfikacji

| Model | Rola |
|---|---|
| `TaskRequest` | Wynik parsera Markdown: `problem_definition` (str), `expected_results` (str), `proposed_solution` (Optional[str]). |
| `MinimizedContext` | Wynik minimalizacji AST: `file_path` (str), `original_lines` (int), `minimized_content` (str). |

### 2.2 Kontrakt Parsowania Markdown

**Metoda publiczna**: `def parse_task_markdown(file_path: str) → TaskRequest`

**Regex dopasowujące sekcje** (case-insensitive, multiline):
```python
SECTION_PATTERNS = {
    "problem_definition": r"^## Definicja problemu\s*\(\*\)\s*$",
    "expected_results":   r"^## Oczekiwany rezultat\s*\(\*\)\s*$",
    "proposed_solution":  r"^## Proponowane rozwiązanie\s*$",
}
```

**Logika ekstrakcji**:
1. Treść między nagłówkiem `## X` a następnym `## Y` (lub EOF) to zawartość sekcji.
2. Komentarze HTML (`<!-- ... -->`) są usuwane z wynikowego tekstu.
3. Leading/trailing whitespace jest stripped.

**Reguły walidacji**:
| Sekcja | Wymagana | Brak / pusta → |
|---|---|---|
| `## Definicja problemu (*)` | ✅ Tak | `ValueError("Brak wymaganej sekcji: Definicja problemu")` |
| `## Oczekiwany rezultat (*)` | ✅ Tak | `ValueError("Brak wymaganej sekcji: Oczekiwany rezultat")` |
| `## Proponowane rozwiązanie` | ❌ Nie | `proposed_solution = None` |

Sekcja traktowana jako **pusta** jeśli po usunięciu komentarzy HTML i whitespace zostaje pusty string.

---

## 3. Logika Agenta i Przepływ Danych

### 3.1 Klasa `MarkdownParser`

Plik: `src/services/parser.py`

```python
import re
from pathlib import Path
from typing import Optional, Dict

from src.models import TaskRequest


# Wzorce regex dla sekcji Markdown
SECTION_PATTERNS: Dict[str, str] = {
    "problem_definition": r"^##\s+Definicja problemu\s*\(\*\)\s*$",
    "expected_results":   r"^##\s+Oczekiwany rezultat\s*\(\*\)\s*$",
    "proposed_solution":  r"^##\s+Proponowane rozwiązanie\s*$",
}

# Wzorzec komentarzy HTML do usunięcia
HTML_COMMENT_PATTERN = re.compile(r"<!--.*?-->", re.DOTALL)

# Wzorzec dowolnego nagłówka ## (separator sekcji)
NEXT_SECTION_PATTERN = re.compile(r"^##\s+", re.MULTILINE)


class MarkdownParser:
    """
    Deterministyczny parser plików Markdown ze zgłoszeniami fixy.
    Wyciąga sekcje z formatu zdefiniowanego w task-template.md.
    """

    @staticmethod
    def parse(file_path: str) -> TaskRequest:
        """
        Parsuje plik Markdown i zwraca TaskRequest.

        Args:
            file_path: Ścieżka do pliku .md.

        Returns:
            TaskRequest z wyciągniętymi sekcjami.

        Raises:
            ValueError: Brak wymaganej sekcji lub plik nie istnieje.
            FileNotFoundError: Plik nie istnieje.
        """
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Plik '{file_path}' nie istnieje.")

        raw_content = path.read_text(encoding="utf-8")
        sections = MarkdownParser._extract_sections(raw_content)

        return MarkdownParser._validate_and_build(sections)

    @staticmethod
    def _extract_sections(content: str) -> Dict[str, Optional[str]]:
        """
        Wyciąga treści sekcji na podstawie nagłówków.
        Treść sekcji = tekst między ##-nagłówkiem a następnym ##-nagłówkiem (lub EOF).
        Komentarze HTML są usuwane.
        """
        result: Dict[str, Optional[str]] = {
            "problem_definition": None,
            "expected_results": None,
            "proposed_solution": None,
        }

        for field_name, pattern in SECTION_PATTERNS.items():
            match = re.search(pattern, content, re.MULTILINE | re.IGNORECASE)
            if match is None:
                continue

            # Pobierz tekst po nagłówku aż do następnego ## lub EOF
            start_pos = match.end()
            rest = content[start_pos:]

            # Znajdź następny nagłówek ##
            next_section = NEXT_SECTION_PATTERN.search(rest)
            if next_section:
                section_text = rest[:next_section.start()]
            else:
                section_text = rest

            # Wyczyść komentarze HTML i whitespace
            cleaned = HTML_COMMENT_PATTERN.sub("", section_text).strip()

            if cleaned:
                result[field_name] = cleaned

        return result

    @staticmethod
    def _validate_and_build(sections: Dict[str, Optional[str]]) -> TaskRequest:
        """Waliduje wymagane sekcje i buduje TaskRequest."""
        if sections["problem_definition"] is None:
            raise ValueError(
                "Brak wymaganej sekcji: Definicja problemu (*).\n"
                "Plik musi zawierać nagłówek '## Definicja problemu (*)'."
            )

        if sections["expected_results"] is None:
            raise ValueError(
                "Brak wymaganej sekcji: Oczekiwany rezultat (*).\n"
                "Plik musi zawierać nagłówek '## Oczekiwany rezultat (*)'."
            )

        return TaskRequest(
            problem_definition=sections["problem_definition"],
            expected_results=sections["expected_results"],
            proposed_solution=sections["proposed_solution"],
        )


# Publiczna funkcja top-level (convenience wrapper)
def parse_task_markdown(file_path: str) -> TaskRequest:
    """Top-level wrapper: parsuje plik Markdown do TaskRequest."""
    return MarkdownParser.parse(file_path)
```

### 3.2 Klasa `ASTContextMinimizer`

Plik: `src/services/ast_minimizer.py`

```python
import ast
from pathlib import Path
from typing import Optional, Set

from src.models import MinimizedContext


# Limit linii dla fallback (raw text)
_RAW_TEXT_FALLBACK_LINES = 500

# Rozszerzenia obsługiwane przez AST (MVP: tylko Python)
_AST_SUPPORTED_EXTENSIONS = {".py"}


class ASTContextMinimizer:
    """
    Redukuje pliki źródłowe do sygnatur (klasy, funkcje, importy).
    MVP: Obsługa AST tylko dla Pythona (.py).
    Inne języki: fallback do surowego tekstu obciętego do N linii.
    """

    @staticmethod
    def minimize(
        file_path: str,
        *,
        expand_symbols: Optional[Set[str]] = None,
    ) -> MinimizedContext:
        """
        Minimalizuje kontekst pliku źródłowego.

        Args:
            file_path: Ścieżka do pliku źródłowego.
            expand_symbols: Opcjonalny zbiór nazw symboli (funkcji/klas)
                            do pełnego rozwinięcia (expansion zones).
                            Np. {"calculate_total", "UserService"}.

        Returns:
            MinimizedContext z okrojonym kodem.

        Raises:
            FileNotFoundError: Plik nie istnieje.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Plik '{file_path}' nie istnieje.")

        raw_content = path.read_text(encoding="utf-8")
        original_lines = raw_content.count("\n") + 1

        ext = path.suffix.lower()

        if ext in _AST_SUPPORTED_EXTENSIONS:
            minimized = ASTContextMinimizer._minimize_python(
                raw_content,
                expand_symbols=expand_symbols or set(),
            )
        else:
            # Fallback dla nieobsługiwanych języków (TS, Go, etc.)
            minimized = ASTContextMinimizer._fallback_raw_text(raw_content)

        return MinimizedContext(
            file_path=file_path,
            original_lines=original_lines,
            minimized_content=minimized,
        )

    @staticmethod
    def _minimize_python(
        source: str,
        expand_symbols: Set[str],
    ) -> str:
        """
        Używa ast.parse() + ast.NodeVisitor do redukcji kodu Python.
        Zachowuje: sygnatury klas/funkcji, dekoratory, importy, stałe.
        Obcina: ciała funkcji/metod (zastępuje '...'), docstringi (poza expansion zones).
        """
        try:
            tree = ast.parse(source)
        except SyntaxError:
            # Fallback przy błędzie składni
            return ASTContextMinimizer._fallback_raw_text(source)

        visitor = _MinimizingVisitor(
            source_lines=source.splitlines(),
            expand_symbols=expand_symbols,
        )
        visitor.visit(tree)

        return visitor.get_result()

    @staticmethod
    def _fallback_raw_text(source: str) -> str:
        """
        Fallback: zwróć surowy tekst obcięty do _RAW_TEXT_FALLBACK_LINES linii.
        Używany gdy AST nie jest obsługiwane (TS/Go) lub gdy ast.parse() rzuci SyntaxError.
        """
        lines = source.splitlines()
        if len(lines) <= _RAW_TEXT_FALLBACK_LINES:
            return source

        truncated = lines[:_RAW_TEXT_FALLBACK_LINES]
        truncated.append(
            f"\n# ... (obcięto {len(lines) - _RAW_TEXT_FALLBACK_LINES} "
            f"z {len(lines)} linii) ..."
        )
        return "\n".join(truncated)
```

### 3.3 Tabela obsługi węzłów AST

`_MinimizingVisitor` — klasa `ast.NodeVisitor` implementująca strategię redukcji:

| Węzeł AST | Strategia | Przykład wyjścia |
|---|---|---|
| `ast.Import` | **Zachowaj w całości** | `import os` |
| `ast.ImportFrom` | **Zachowaj w całości** | `from typing import List` |
| `ast.ClassDef` | **Sygnatura + dekoratory**, ciało → rekurencja na metody | `class UserService:` |
| `ast.FunctionDef` | **Sygnatura + dekoratory + zwracany typ**, ciało → `...` | `def calc(x: int) -> float: ...` |
| `ast.AsyncFunctionDef` | Jak `FunctionDef` z `async` | `async def fetch(url: str) -> Response: ...` |
| `ast.Assign` (moduł) | **Zachowaj** jeśli na poziomie modułu (stałe) | `MAX_RETRIES = 3` |
| `ast.AnnAssign` (moduł) | **Zachowaj** jeśli na poziomie modułu | `config: LLMConfig = Field(...)` |
| `ast.Expr` (docstring) | **Usuń** (oszczędność tokenów) | *(usunięty)* |
| **Expansion zone** | **Zachowaj pełne ciało** funkcji/klasy z `expand_symbols` | Pełny kod funkcji |

```python
class _MinimizingVisitor(ast.NodeVisitor):
    """
    AST visitor redukujący drzewo Python do sygnatur.
    Expansion zones: symbole z expand_symbols zachowują pełne ciała.
    """

    def __init__(
        self,
        source_lines: list[str],
        expand_symbols: Set[str],
    ) -> None:
        self._source_lines = source_lines
        self._expand_symbols = expand_symbols
        self._output_lines: list[str] = []
        self._indent_level = 0

    def get_result(self) -> str:
        return "\n".join(self._output_lines)

    def _get_source_segment(self, node: ast.AST) -> str:
        """Pobiera oryginalne linie źródłowe dla węzła."""
        return ast.get_source_segment(
            "\n".join(self._source_lines), node
        ) or ""

    def _get_indent(self) -> str:
        return "    " * self._indent_level

    def visit_Import(self, node: ast.Import) -> None:
        self._output_lines.append(self._get_source_segment(node))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self._output_lines.append(self._get_source_segment(node))

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        indent = self._get_indent()

        # Expansion zone — zachowaj pełne ciało
        if node.name in self._expand_symbols:
            self._output_lines.append(self._get_source_segment(node))
            return

        # Dekoratory
        for decorator in node.decorator_list:
            self._output_lines.append(
                f"{indent}@{self._get_source_segment(decorator)}"
            )

        # Sygnatura klasy
        bases = ", ".join(
            self._get_source_segment(b) for b in node.bases
        )
        class_line = f"{indent}class {node.name}"
        if bases:
            class_line += f"({bases})"
        class_line += ":"
        self._output_lines.append(class_line)

        # Rekurencja na metody (z podwyższonym indentowaniem)
        self._indent_level += 1
        for child in node.body:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.visit(child)
            elif isinstance(child, (ast.Assign, ast.AnnAssign)):
                self._output_lines.append(
                    f"{self._get_indent()}{self._get_source_segment(child)}"
                )
        self._indent_level -= 1

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node, is_async=False)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node, is_async=True)

    def _visit_function(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        is_async: bool,
    ) -> None:
        indent = self._get_indent()

        # Expansion zone — zachowaj pełne ciało
        if node.name in self._expand_symbols:
            self._output_lines.append(self._get_source_segment(node))
            return

        # Dekoratory
        for decorator in node.decorator_list:
            self._output_lines.append(
                f"{indent}@{self._get_source_segment(decorator)}"
            )

        # Sygnatura
        prefix = "async def" if is_async else "def"
        args = self._get_source_segment(node.args) if node.args else ""
        returns = (
            f" -> {self._get_source_segment(node.returns)}"
            if node.returns else ""
        )

        self._output_lines.append(
            f"{indent}{prefix} {node.name}({args}){returns}: ..."
        )

    def visit_Assign(self, node: ast.Assign) -> None:
        """Zachowaj przypisania na poziomie modułu (stałe globalne)."""
        if self._indent_level == 0:
            self._output_lines.append(self._get_source_segment(node))

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        """Zachowaj typowane przypisania na poziomie modułu."""
        if self._indent_level == 0:
            self._output_lines.append(self._get_source_segment(node))

    def generic_visit(self, node: ast.AST) -> None:
        """Domyślnie — rekurencja na dzieci (ast.Module, etc.)."""
        for child in ast.iter_child_nodes(node):
            self.visit(child)


# Publiczna funkcja top-level (convenience wrapper)
def minimize_context(file_path: str, expand_symbols: Optional[Set[str]] = None) -> MinimizedContext:
    """Top-level wrapper: redukuje plik źródłowy do kontekstu AST."""
    return ASTContextMinimizer.minimize(file_path, expand_symbols=expand_symbols)
```

### 3.4 Logika Expansion Zones

**Expansion zones** pozwalają Orkiestratorowi na selektywne rozwinięcie wybranych symboli (funkcji/klas) do pełnego kodu. Mechanizm:

1. Orkiestrator analizuje `FileAction.description` i identyfikuje nazwy symboli do edycji.
2. Przy budowie `CoderAgentInput.current_file_content` (patrz `coder-agent-plan.md §4.3`) Orkiestrator wywołuje:
   ```python
   ctx = ASTContextMinimizer.minimize(
       file_path="src/api.py",
       expand_symbols={"calculate_total", "UserService"},
   )
   ```
3. Visitor zachowuje pełne ciała dla symboli z `expand_symbols`, a resztę redukuje do sygnatur.

**Przykład wejścia** (plik 500 linii):
```python
import os
from typing import List

class UserService:
    def __init__(self, db: Database) -> None: ...  # 20 linii
    def get_user(self, id: int) -> User: ...       # 15 linii
    def calculate_total(self, items: List[Item]) -> float:
        # ... 30 linii logiki ...
        total = sum(item.price * item.quantity for item in items)
        return total * 1.23  # z VAT

class AdminService:
    def __init__(self, user_service: UserService) -> None: ...
    def ban_user(self, user_id: int) -> None: ...
```

**Wynik minimalizacji** z `expand_symbols={"calculate_total"}` (~30 linii zamiast 500):
```python
import os
from typing import List

class UserService:
    def __init__(self, db: Database) -> None: ...
    def get_user(self, id: int) -> User: ...
    def calculate_total(self, items: List[Item]) -> float:
        # ... 30 linii logiki — ZACHOWANE w całości ...
        total = sum(item.price * item.quantity for item in items)
        return total * 1.23  # z VAT

class AdminService:
    def __init__(self, user_service: UserService) -> None: ...
    def ban_user(self, user_id: int) -> None: ...
```

### 3.5 Fallback na SyntaxError i ograniczenie MVP

| Scenariusz | Zachowanie |
|---|---|
| Plik `.py`, poprawna składnia | AST minimalizacja → sygnatury + expansion zones |
| Plik `.py`, `SyntaxError` | Fallback: surowy tekst obcięty do 500 linii |
| Plik `.ts` / `.tsx` / `.js` | Fallback: surowy tekst obcięty do 500 linii |
| Plik `.go` | Fallback: surowy tekst obcięty do 500 linii |
| Plik inny (`.json`, `.yaml`) | Fallback: surowy tekst obcięty do 500 linii |
| Plik mały (< 500 linii) | Surowy tekst zwrócony w całości (bez obcinania) |

> **Ograniczenie MVP**: AST minimalizacja działa TYLKO dla plików Python (`.py`).
> Dla TypeScript i Go system wraca do surowego tekstu obciętego do 500 linii.
> Rozszerzenie na `tree-sitter` dla TS/Go jest planowane post-MVP.

---

## 4. Zarządzanie Promptami i Kontekstem

### 4.1 Brak promptów LLM — moduły są bezpromptowe

Parser i Minimizer nie budują żadnych `system_message` ani `user_message`. Orkiestrator konsumuje ich wyniki i buduje kontekst LLM:

```python
# W Orkiestratorze (orchestrator_prompts.py):
def build_orchestrator_system_message(
    minimized_contexts: List[MinimizedContext],
) -> str:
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

### 4.2 Strategia redukcji kontekstu (podsumowanie)

```
Użytkownik podaje: -targets src/api.py (3000 linii)
                                ↓
ASTContextMinimizer.minimize("src/api.py")
                                ↓
MinimizedContext:
  file_path = "src/api.py"
  original_lines = 3000
  minimized_content = "import...\nclass X:\n  def foo(): ...\n  def bar(): ..."
                     (~300 linii, 90% redukcja)
                                ↓
Orkiestrator buduje system_message z sygnaturami
                                ↓
Orkiestrator identyfikuje FileAction: "Napraw calculate_total w UserService"
                                ↓
Orkiestrator wywołuje PONOWNIE minimizer z expand_symbols={"calculate_total"}
                                ↓
CoderAgentInput.current_file_content = hybrydowy kontekst
  (~350 linii: sygnatury + pełne ciało calculate_total)
```

---

## 5. Względy Bezpieczeństwa i Izolacji

### 5.1 Brak RCE — analiza statyczna

```
┌─────────────────────────────────────────────────────┐
│ ASTContextMinimizer                                  │
│                                                      │
│  ast.parse(source)    ← TYLKO statyczna analiza       │
│  ast.NodeVisitor      ← TYLKO traversal drzewa        │
│  ast.get_source_segment ← TYLKO odczyt tekstu         │
│                                                      │
│  ✅ ZERO: eval(), exec(), compile("exec"),           │
│           subprocess, importlib, __import__            │
│  ✅ ZERO: połączeń sieciowych                         │
│  ✅ ZERO: zapisu na dysk                              │
└─────────────────────────────────────────────────────┘
```

### 5.2 Ochrona przed Path Traversal

Parser i Minimizer operują na ścieżkach podanych z CLI. Walidacja ścieżki leży w warstwie CLI (przed wywołaniem) i w `path_validator.py`:

```python
# CLI waliduje ścieżki PRZED wywołaniem parsera/minimizera:
for target in args.targets:
    validate_file_path(target, project_root)  # SecurityError jeśli path traversal
    ctx = minimize_context(target)
```

### 5.3 Izolacja od kluczy API

Parser i Minimizer **nie mają** dostępu do kluczy API. Nie importują `os.environ`, nie czytają `.env.agent`. Działają jako czyste transformatory tekstu.

---

## 6. Obsługa Błędów i Fail-Safe

### 6.1 Hierarchia błędów

```
MarkdownParser.parse()
    │
    ├── FileNotFoundError (plik nie istnieje)
    │       → CLI: "Błąd: Plik 'X' nie istnieje." + exit(1)
    │
    ├── ValueError (brak wymaganej sekcji)
    │       → CLI: "Brak wymaganej sekcji: Definicja problemu (*)." + exit(1)
    │       → ZERO zużytych tokenów LLM
    │
    └── ValueError (sekcja pusta)
            → CLI: "Brak wymaganej sekcji: ..." + exit(1)

ASTContextMinimizer.minimize()
    │
    ├── FileNotFoundError (plik nie istnieje)
    │       → CLI: "Ostrzeżenie: Minimalizacja 'X' nie powiodła się. Pomijam."
    │       → Kontynuacja bez tego kontekstu
    │
    ├── SyntaxError (ast.parse() failed)
    │       → Fallback: surowy tekst obcięty do 500 linii
    │       → Trace (ostrzeżenie): "AST parse failed for X, using raw text fallback"
    │
    ├── Nieobsługiwane rozszerzenie (.ts, .go, etc.)
    │       → Fallback: surowy tekst obcięty do 500 linii
    │       → Bez ostrzeżenia (oczekiwane zachowanie MVP)
    │
    └── UnicodeDecodeError (binarny plik)
            → CLI: "Ostrzeżenie: Plik 'X' nie jest tekstowy. Pomijam."
```

### 6.2 Zasada: zero tokenów LLM na błędach parsera

Parser Markdown waliduje wejście **przed** jakimkolwiek wywołaniem API. Jeśli plik jest niepoprawny, system nie rusza pętli rozumowania i nie wydaje tokenów:

```
[Plik MD niepoprawny] → ValueError → CLI error → exit(1)
                                    (ZERO kosztów API)

[Plik MD poprawny] → TaskRequest → Orkiestrator → LLM
                                   (dopiero tutaj koszty)
```

---

## 7. Etapy Wdrożenia

### Krok 1: Implementacja `MarkdownParser` (`src/services/parser.py`)

**Plik**: `src/services/parser.py`

Klasa `MarkdownParser` z metodami:
1. `parse(file_path) -> TaskRequest` — publiczny entry point.
2. `_extract_sections(content) -> Dict[str, Optional[str]]` — regex extraction.
3. `_validate_and_build(sections) -> TaskRequest` — walidacja + budowa.
4. Top-level function `parse_task_markdown(file_path)` — convenience wrapper.

**Sprawdzenie**:
- Test: poprawny plik MD z 3 sekcjami → `TaskRequest` z wypełnionymi polami.
- Test: poprawny plik MD bez "Proponowane rozwiązanie" → `proposed_solution=None`.
- Test: brak "Definicja problemu (*)" → `ValueError`.
- Test: brak "Oczekiwany rezultat (*)" → `ValueError`.
- Test: pusta sekcja (tylko komentarze HTML) → traktowana jako brak → `ValueError`.
- Test: komentarze HTML usunięte z treści sekcji.
- Test: whitespace stripped z treści sekcji.

---

### Krok 2: Implementacja `ASTContextMinimizer` (`src/services/ast_minimizer.py`)

**Plik**: `src/services/ast_minimizer.py`

Klasa `ASTContextMinimizer` z metodami:
1. `minimize(file_path, expand_symbols) -> MinimizedContext` — publiczny entry point.
2. `_minimize_python(source, expand_symbols) -> str` — AST-based reduction.
3. `_fallback_raw_text(source) -> str` — surowy tekst fallback.

**Sprawdzenie**:
- Test: plik `.py` z klasami i funkcjami → sygnatury + `...` zamiast ciał.
- Test: plik `.py` z `expand_symbols={"foo"}` → pełne ciało `foo`, reszta skrócona.
- Test: plik `.py` < 500 linii, SyntaxError → surowy tekst w całości (< limit).
- Test: plik `.py` > 500 linii, SyntaxError → surowy tekst obcięty do 500 linii.
- Test: plik `.ts` → fallback surowy tekst.
- Test: plik `.go` → fallback surowy tekst.

---

### Krok 3: Implementacja `_MinimizingVisitor` (wewnętrzny visitor AST)

**Plik**: `src/services/ast_minimizer.py` (klasa wewnętrzna)

Klasa `_MinimizingVisitor(ast.NodeVisitor)`:
1. `visit_Import` — zachowaj w całości.
2. `visit_ImportFrom` — zachowaj w całości.
3. `visit_ClassDef` — sygnatura + dekoratory + rekurencja na metody.
4. `visit_FunctionDef` / `visit_AsyncFunctionDef` — sygnatura + `...`.
5. `visit_Assign` / `visit_AnnAssign` — zachowaj na poziomie modułu.
6. Expansion zones: sprawdzenie `node.name in expand_symbols`.

**Sprawdzenie** (tabela AST node handling):
- Test: `import os` → zachowany.
- Test: `from typing import List` → zachowany.
- Test: `class Foo(Bar):` → sygnatura z bazą.
- Test: `def calc(x: int) -> float:` → sygnatura + `...`.
- Test: `async def fetch(url: str) -> Response:` → sygnatura + `...`.
- Test: `MAX_RETRIES = 3` (moduł) → zachowany.
- Test: lokalna zmienna w funkcji → NOT zachowana (ciało obcięte).
- Test: expansion zone → pełne ciało zachowane.
- Test: dekoratory (`@staticmethod`) → zachowane.

---

### Krok 4: Wpięcie w CLI (`src/cli.py`)

**Plik**: `src/cli.py` (modyfikacja)

Integracja parsera i minimizera w sekwencji CLI:
1. `parse_task_markdown(args.task_file)` → `TaskRequest`.
2. `for target in args.targets: minimize_context(target)` → `List[MinimizedContext]`.
3. Montaż `OrchestratorInput(task, minimized_contexts, ...)`.

> Taka integracja jest już opisana w `cli-plan.md §3.1` (linie 247-265).

---

### Krok 5: Testy jednostkowe i integracyjne

**Pliki**: `tests/test_parser.py`, `tests/test_ast_minimizer.py`

#### Testy Parsera (`test_parser.py`):
1. **Test poprawny plik MD**: Wszystkie 3 sekcje → `TaskRequest` poprawnie wypełniony.
2. **Test brak sekcji opcjonalnej**: Brak "Proponowane rozwiązanie" → `proposed_solution=None`.
3. **Test brak sekcji wymaganej (problem)**: → `ValueError` z czytelnym komunikatem.
4. **Test brak sekcji wymaganej (rezultat)**: → `ValueError` z czytelnym komunikatem.
5. **Test pusta sekcja wymagana**: Sekcja z samymi komentarzami HTML → `ValueError`.
6. **Test usunięcie komentarzy HTML**: `<!-- komentarz -->` usunięty z treści.
7. **Test whitespace stripping**: Leading/trailing whitespace obcięty.
8. **Test plik nieistniejący**: → `FileNotFoundError`.
9. **Test case-insensitive matching**: `## definicja Problemu (*)` → dopasowany.
10. **Test task-template.md**: Parsowanie referencyjnego szablonu z repozytorium → puste sekcje → `ValueError`.

#### Testy AST Minimizer (`test_ast_minimizer.py`):
1. **Test minimalizacja poprawnego pliku .py**: Klasy → sygnatury, ciała → `...`.
2. **Test zachowanie importów**: `import`, `from ... import` → zachowane.
3. **Test expansion zones**: `expand_symbols={"foo"}` → pełne ciało `foo`.
4. **Test wiele expansion zones**: `expand_symbols={"foo", "Bar"}` → oba rozwinięte.
5. **Test SyntaxError fallback (mały plik)**: Plik < 500 linii → surowy tekst w całości.
6. **Test SyntaxError fallback (duży plik)**: Plik > 500 linii → obcięty do 500.
7. **Test plik .ts**: → fallback surowy tekst.
8. **Test plik .go**: → fallback surowy tekst.
9. **Test plik .json**: → fallback surowy tekst.
10. **Test dekoratory**: `@staticmethod`, `@property` → zachowane w sygnaturze.
11. **Test async functions**: `async def` → sygnatura z `async`.
12. **Test stałe modułowe**: `MAX = 3` → zachowane na top-level.
13. **Test zagnieżdżone klasy**: Klasa wewnątrz klasy → sygnatura zagnieżdżona.
14. **Test original_lines poprawny**: `MinimizedContext.original_lines` == faktyczna liczba linii pliku.
15. **Test pusty plik .py**: Plik bez treści → `MinimizedContext` z pustym `minimized_content`.

---

## Podsumowanie Pliku Projektu

```
src/
├── models.py                          # TaskRequest, MinimizedContext (istniejące)
├── services/
│   ├── __init__.py
│   ├── parser.py                      # MarkdownParser (NEW)
│   │   ├── MarkdownParser.parse()
│   │   ├── MarkdownParser._extract_sections()
│   │   ├── MarkdownParser._validate_and_build()
│   │   └── parse_task_markdown()       # convenience wrapper
│   └── ast_minimizer.py               # ASTContextMinimizer (NEW)
│       ├── ASTContextMinimizer.minimize()
│       ├── ASTContextMinimizer._minimize_python()
│       ├── ASTContextMinimizer._fallback_raw_text()
│       ├── _MinimizingVisitor         # wewnętrzny ast.NodeVisitor
│       └── minimize_context()          # convenience wrapper
tests/
├── test_parser.py                     # Unit tests parsera (NEW)
├── test_ast_minimizer.py              # Unit tests minimizera (NEW)
```
