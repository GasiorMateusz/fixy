# Implementation Plan: Environment Tools — Markdown Parser and Context Minimizer (AST)

<analysis>

## Preliminary Analysis

### 1. Role in the Reasoning Loop
The Markdown Parser and AST Context Minimizer are **initial tools** of the "fixy" system — deterministic modules executed at the very beginning of the reasoning loop, **before** any LLM invocation. They are not AI agents.

- **Markdown Parser (`MarkdownParser`)**: Parses the user's submission file (e.g., `task.md`) into a structured `TaskRequest` object. It uses regular expressions to match headers `## Definicja problemu (*)`, `## Oczekiwany rezultat (*)`, `## Proponowane rozwiązanie`. It validates the presence of required sections and cleans HTML comments.
- **AST Context Minimizer (`ASTContextMinimizer`)**: Parses Python source files via the `ast` module and reduces their tree to signatures (classes, functions, decorators, imports) with truncated bodies (`pass` / `...`). It supports **expansion zones** — allowing the Orchestrator to demand the expansion of a selected function/class to its full code.

Both modules live at the `src/services/` level and are consumed by the CLI (DI) before injecting results into `OrchestratorInput`.

### 2. Pydantic Schemas
Existing models cover the needs:
- `TaskRequest` — Markdown parser result (problem_definition, expected_results, proposed_solution).
- `MinimizedContext` — AST minimization result (file_path, original_lines, minimized_content).

There is no need to create new Pydantic models. Both outputs are already defined in `src/models.py`.

### 3. LLM Interaction — NONE
The Parser and AST Minimizer **do not** invoke `OpenRouterLLMService`. They are purely deterministic text transformers. Their results go to the Orchestrator, which builds `system_message` and `user_message` for the LLM based on them.

### 4. Security and isolation
- **No RCE**: `ast.parse()` performs exclusively static AST tree analysis — it does not execute code (no `eval()`, `exec()`, `compile()` with "exec" mode).
- **Path Traversal Guard**: The parser validates whether the file path lies within `project_root` (CWD).
- **No network connections**: Zero HTTP calls. The modules operate exclusively on the local file system.
- **Safe file reading**: Limiting input file size (e.g., max 50,000 lines) protects against memory exhaustion attacks.

### 5. Error Handling
- **Markdown Parser**: Missing required section → `ValueError` → CLI requests file correction (we don't waste LLM tokens).
- **AST Minimizer**: `SyntaxError` → fallback to raw text truncated to 500 lines.
- **MVP limitation**: AST minimization ONLY for Python files (`.py`). TypeScript (`.ts`), Go (`.go`) and other files → fallback to raw text truncated to 500 lines.

### 6. Human-in-the-loop
The Parser and Minimizer do not contact the user. HITL only occurs when:
- The parser detects missing required sections → the CLI (not the parser!) displays an error and asks for correction.
- AST minimization fails → the CLI displays a warning, but continues with the fallback.

</analysis>

---

## 1. Feature Overview

The **Markdown Parser** and **AST Context Minimizer** are deterministic initial tools executed at the start of the reasoning loop before any API budget is spent.

### Position in the Reasoning Loop:
```
User
    │
    │  fixy run ./issue.md -targets src/api.py src/utils.py
    ▼
┌───────────────────────────────────────────────────┐
│                   src/cli.py                       │
│                                                    │
│  1. parse_task_markdown("./issue.md")              │
│     ├── MarkdownParser                             │ ← THIS COMPONENT
│     └── → TaskRequest                              │
│                                                    │
│  2. minimize_context("src/api.py")                 │
│     ├── ASTContextMinimizer                        │ ← THIS COMPONENT
│     └── → MinimizedContext                         │
│                                                    │
│  3. OrchestratorInput(                             │
│       task=TaskRequest,                            │
│       minimized_contexts=[MinimizedContext, ...],  │
│       target_files=[...],                          │
│       project_root=cwd,                            │
│     )                                              │
│                                                    │
│  4. OrchestratorService.run(input, cli_callback)   │
└───────────────────────────────────────────────────┘
```

### Key Design Features:
- **Zero LLM interaction** — both modules are purely deterministic.
- **Fail-fast parsing** — missing required Markdown section → immediate error, zero tokens wasted.
- **Drastic context reduction** — a 3000-line file → ~300 lines of signatures + optional expansion zones.
- **Safe AST analysis** — `ast.parse()` without `eval()`, no RCE.
- **MVP: Python-only AST** — AST minimization only for `.py`; other languages → raw text fallback.

---

## 2. Schema Definitions (Pydantic Models)

### 2.1 Existing models — used without modifications

| Model | Role |
|---|---|
| `TaskRequest` | Markdown parser result: `problem_definition` (str), `expected_results` (str), `proposed_solution` (Optional[str]). |
| `MinimizedContext` | AST minimization result: `file_path` (str), `original_lines` (int), `minimized_content` (str). |

### 2.2 Markdown Parsing Contract

**Public method**: `def parse_task_markdown(file_path: str) → TaskRequest`

**Section matching regex** (case-insensitive, multiline):
```python
SECTION_PATTERNS = {
    "problem_definition": r"^## Definicja problemu\s*\(\*\)\s*$",
    "expected_results":   r"^## Oczekiwany rezultat\s*\(\*\)\s*$",
    "proposed_solution":  r"^## Proponowane rozwiązanie\s*$",
}
```

**Extraction Logic**:
1. The content between the `## X` header and the next `## Y` header (or EOF) is the section body.
2. HTML comments (`<!-- ... -->`) are stripped from the resulting text.
3. Leading/trailing whitespace is stripped.

**Validation Rules**:
| Section | Required | Missing / Empty → |
|---|---|---|
| `## Definicja problemu (*)` | ✅ Yes | `ValueError("Missing required section: Definicja problemu")` |
| `## Oczekiwany rezultat (*)` | ✅ Yes | `ValueError("Missing required section: Oczekiwany rezultat")` |
| `## Proponowane rozwiązanie` | ❌ No | `proposed_solution = None` |

A section is considered **empty** if, after stripping HTML comments and formatting out whitespace, an empty string remains.

---

## 3. Agent Logic and Data Flow

### 3.1 `MarkdownParser` class

File: `src/services/parser.py`

```python
import re
from pathlib import Path
from typing import Optional, Dict

from src.models import TaskRequest


# Regex patterns for Markdown sections
SECTION_PATTERNS: Dict[str, str] = {
    "problem_definition": r"^##\s+Definicja problemu\s*\(\*\)\s*$",
    "expected_results":   r"^##\s+Oczekiwany rezultat\s*\(\*\)\s*$",
    "proposed_solution":  r"^##\s+Proponowane rozwiązanie\s*$",
}

# HTML comment pattern to scrub
HTML_COMMENT_PATTERN = re.compile(r"<!--.*?-->", re.DOTALL)

# Any ## header pattern (section separator)
NEXT_SECTION_PATTERN = re.compile(r"^##\s+", re.MULTILINE)


class MarkdownParser:
    """
    Deterministic parser for formatting fixy issue Markdown files.
    Extracts sections defined in the task-template.md format.
    """

    @staticmethod
    def parse(file_path: str) -> TaskRequest:
        """
        Parses a Markdown file and returns a TaskRequest.

        Args:
            file_path: Path to the .md file.

        Returns:
            TaskRequest with extracted sections.

        Raises:
            ValueError: Missing required section or file formatting.
            FileNotFoundError: File does not exist.
        """
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"File '{file_path}' does not exist.")

        raw_content = path.read_text(encoding="utf-8")
        sections = MarkdownParser._extract_sections(raw_content)

        return MarkdownParser._validate_and_build(sections)

    @staticmethod
    def _extract_sections(content: str) -> Dict[str, Optional[str]]:
        """
        Extracts section contents based on headers.
        Section content = text between a ##-header and the next ##-header (or EOF).
        HTML comments are removed.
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

            # Get text after the header until the next ## or EOF
            start_pos = match.end()
            rest = content[start_pos:]

            # Find the next ## header
            next_section = NEXT_SECTION_PATTERN.search(rest)
            if next_section:
                section_text = rest[:next_section.start()]
            else:
                section_text = rest

            # Strip HTML comments and whitespace
            cleaned = HTML_COMMENT_PATTERN.sub("", section_text).strip()

            if cleaned:
                result[field_name] = cleaned

        return result

    @staticmethod
    def _validate_and_build(sections: Dict[str, Optional[str]]) -> TaskRequest:
        """Validates required sections and builds TaskRequest."""
        if sections["problem_definition"] is None:
            raise ValueError(
                "Missing required section: Definicja problemu (*).\n"
                "The file must contain the '## Definicja problemu (*)' header."
            )

        if sections["expected_results"] is None:
            raise ValueError(
                "Missing required section: Oczekiwany rezultat (*).\n"
                "The file must contain the '## Oczekiwany rezultat (*)' header."
            )

        return TaskRequest(
            problem_definition=sections["problem_definition"],
            expected_results=sections["expected_results"],
            proposed_solution=sections["proposed_solution"],
        )


# Public top-level function (convenience wrapper)
def parse_task_markdown(file_path: str) -> TaskRequest:
    """Top-level wrapper: parses a Markdown file into TaskRequest."""
    return MarkdownParser.parse(file_path)
```

### 3.2 `ASTContextMinimizer` class

File: `src/services/ast_minimizer.py`

```python
import ast
from pathlib import Path
from typing import Optional, Set

from src.models import MinimizedContext


# Line limit for formatting the fallback (raw text)
_RAW_TEXT_FALLBACK_LINES = 500

# Extensions supported by AST (MVP: Python only)
_AST_SUPPORTED_EXTENSIONS = {".py"}


class ASTContextMinimizer:
    """
    Reduces source files to formatting signatures (classes, functions, imports).
    MVP: AST support only for Python (.py).
    Other languages: formatting fallback to raw text truncated to N lines.
    """

    @staticmethod
    def minimize(
        file_path: str,
        *,
        expand_symbols: Optional[Set[str]] = None,
    ) -> MinimizedContext:
        """
        Minimizes source file context.

        Args:
            file_path: Source file formatting path.
            expand_symbols: Optional set of symbol names (functions/classes)
                            for full expansion (expansion zones).
                            E.g., {"calculate_total", "UserService"}.

        Returns:
            MinimizedContext with truncated code.

        Raises:
            FileNotFoundError: File does not exist.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File '{file_path}' does not exist.")

        raw_content = path.read_text(encoding="utf-8")
        original_lines = raw_content.count("\n") + 1

        ext = path.suffix.lower()

        if ext in _AST_SUPPORTED_EXTENSIONS:
            minimized = ASTContextMinimizer._minimize_python(
                raw_content,
                expand_symbols=expand_symbols or set(),
            )
        else:
            # Fallback for unsupported languages (TS, Go, etc.)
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
        Uses ast.parse() + ast.NodeVisitor for Python code reduction.
        Retains: class/function formatting signatures, decorators, imports, constants.
        Truncates: function/method formatting bodies (replaces with '...'), docstrings (outside expansion zones).
        """
        try:
            tree = ast.parse(source)
        except SyntaxError:
            # Fallback on syntax error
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
        Fallback: return formatting raw text truncated to _RAW_TEXT_FALLBACK_LINES lines.
        Used when AST is unsupported (TS/Go) or ast.parse() throws SyntaxError.
        """
        lines = source.splitlines()
        if len(lines) <= _RAW_TEXT_FALLBACK_LINES:
            return source

        truncated = lines[:_RAW_TEXT_FALLBACK_LINES]
        truncated.append(
            f"\n# ... (truncated {len(lines) - _RAW_TEXT_FALLBACK_LINES} "
            f"out of {len(lines)} lines) ..."
        )
        return "\n".join(truncated)
```

### 3.3 AST Node Handling Table

`_MinimizingVisitor` — an `ast.NodeVisitor` class implementing the reduction strategy:

| AST Node | Strategy | Output Example |
|---|---|---|
| `ast.Import` | **Preserve fully** | `import os` |
| `ast.ImportFrom` | **Preserve fully** | `from typing import List` |
| `ast.ClassDef` | **Signature + decorators**, body → method recursion | `class UserService:` |
| `ast.FunctionDef` | **Signature + decorators + return type**, body → `...` | `def calc(x: int) -> float: ...` |
| `ast.AsyncFunctionDef` | Like `FunctionDef` with `async` | `async def fetch(url: str) -> Response: ...` |
| `ast.Assign` (module) | **Preserve** if at module level (constants) | `MAX_RETRIES = 3` |
| `ast.AnnAssign` (module) | **Preserve** if at module level | `config: LLMConfig = Field(...)` |
| `ast.Expr` (docstring) | **Remove** (token savings) | *(removed)* |
| **Expansion zone** | **Preserve full body** of function/class from `expand_symbols` | Full function code |

```python
class _MinimizingVisitor(ast.NodeVisitor):
    """
    AST visitor reducing Python tree to signatures.
    Expansion zones: symbols from expand_symbols preserve full bodies.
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
        """Retrieves original source lines for the node."""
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

        # Expansion zone — preserve full body
        if node.name in self._expand_symbols:
            self._output_lines.append(self._get_source_segment(node))
            return

        # Decorators
        for decorator in node.decorator_list:
            self._output_lines.append(
                f"{indent}@{self._get_source_segment(decorator)}"
            )

        # Class signature
        bases = ", ".join(
            self._get_source_segment(b) for b in node.bases
        )
        class_line = f"{indent}class {node.name}"
        if bases:
            class_line += f"({bases})"
        class_line += ":"
        self._output_lines.append(class_line)

        # Method recursion (with increased formatting indent)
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

        # Expansion zone — preserve full body
        if node.name in self._expand_symbols:
            self._output_lines.append(self._get_source_segment(node))
            return

        # Decorators
        for decorator in node.decorator_list:
            self._output_lines.append(
                f"{indent}@{self._get_source_segment(decorator)}"
            )

        # Signature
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
        """Preserve module-level formatting assignments (global constants)."""
        if self._indent_level == 0:
            self._output_lines.append(self._get_source_segment(node))

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        """Preserve typed module-level formatting assignments."""
        if self._indent_level == 0:
            self._output_lines.append(self._get_source_segment(node))

    def generic_visit(self, node: ast.AST) -> None:
        """Default — recurse into children (ast.Module, etc.)."""
        for child in ast.iter_child_nodes(node):
            self.visit(child)


# Public top-level function (convenience wrapper)
def minimize_context(file_path: str, expand_symbols: Optional[Set[str]] = None) -> MinimizedContext:
    """Top-level wrapper: reduces formatting source file to AST context."""
    return ASTContextMinimizer.minimize(file_path, expand_symbols=expand_symbols)
```

### 3.4 Expansion Zones Logic

**Expansion zones** allow the Orchestrator to selectively expand chosen formatting symbols (functions/classes) to their full code. Mechanism:

1. The Orchestrator analyzes `FileAction.description` and identifies symbol names to edit.
2. When building `CoderAgentInput.current_file_content` (see `coder-agent-plan.md §4.3`), the Orchestrator invokes:
   ```python
   ctx = ASTContextMinimizer.minimize(
       file_path="src/api.py",
       expand_symbols={"calculate_total", "UserService"},
   )
   ```
3. The Visitor preserves full bodies for symbols from `expand_symbols`, returning formatting signatures for the rest.

**Example Input** (500-line file):
```python
import os
from typing import List

class UserService:
    def __init__(self, db: Database) -> None: ...  # 20 formatting lines
    def get_user(self, id: int) -> User: ...       # 15 formatting lines
    def calculate_total(self, items: List[Item]) -> float:
        # ... 30 lines of business logic ...
        total = sum(item.price * item.quantity for item in items)
        return total * 1.23  # with VAT

class AdminService:
    def __init__(self, user_service: UserService) -> None: ...
    def ban_user(self, user_id: int) -> None: ...
```

**Minimization result** with `expand_symbols={"calculate_total"}` (~30 lines instead of 500):
```python
import os
from typing import List

class UserService:
    def __init__(self, db: Database) -> None: ...
    def get_user(self, id: int) -> User: ...
    def calculate_total(self, items: List[Item]) -> float:
        # ... 30 lines of business logic — KEPT intact ...
        total = sum(item.price * item.quantity for item in items)
        return total * 1.23  # with VAT

class AdminService:
    def __init__(self, user_service: UserService) -> None: ...
    def ban_user(self, user_id: int) -> None: ...
```

### 3.5 SyntaxError fallback and MVP limitation

| Scenario | Behavior |
|---|---|
| `.py` file, correct syntax | AST minimization → signatures + expansion zones |
| `.py` file, `SyntaxError` | Fallback: raw text truncated to 500 lines |
| `.ts` / `.tsx` / `.js` file | Fallback: raw text truncated to 500 lines |
| `.go` file | Fallback: raw text truncated to 500 lines |
| Other file (`.json`, `.yaml`) | Fallback: raw text truncated to 500 lines |
| Small file (< 500 lines) | Entire raw text returned (no truncation) |

> **MVP limitation**: AST minimization works ONLY for Python files (`.py`).
> For TypeScript and Go, the system falls back to raw text truncated to 500 lines.
> Expansion to `tree-sitter` for TS/Go is planned post-MVP.

---

## 4. Prompt and Context Management

### 4.1 Lack of LLM Prompts — modules are promptless

The Parser and Minimizer do not build any `system_message` or `user_message`. The Orchestrator consumes their results to build the LLM context:

```python
# In the Orchestrator (orchestrator_prompts.py):
def build_orchestrator_system_message(
    minimized_contexts: List[MinimizedContext],
) -> str:
    parts = [ORCHESTRATOR_SYSTEM_PROMPT]
    if minimized_contexts:
        parts.append("\n## PROJECT FILES CONTEXT (AST — reduced):\n")
        for ctx in minimized_contexts:
            parts.append(
                f"### File: `{ctx.file_path}` "
                f"(original: {ctx.original_lines} lines)\n"
                f"```\n{ctx.minimized_content}\n```\n"
            )
    return "\n".join(parts)
```

### 4.2 Context Reduction Strategy (Summary)

```
User specifies: -targets src/api.py (3000 lines)
                                ↓
ASTContextMinimizer.minimize("src/api.py")
                                ↓
MinimizedContext:
  file_path = "src/api.py"
  original_lines = 3000
  minimized_content = "import...\nclass X:\n  def foo(): ...\n  def bar(): ..."
                     (~300 lines, 90% reduction)
                                ↓
Orchestrator builds system_message with signatures
                                ↓
Orchestrator identifies FileAction: "Fix calculate_total in UserService"
                                ↓
Orchestrator invokes minimizer AGAIN with expand_symbols={"calculate_total"}
                                ↓
CoderAgentInput.current_file_content = hybrid context
  (~350 lines: signatures + full calculate_total body)
```

---

## 5. Security and Isolation Considerations

### 5.1 No RCE — static analysis

```
┌─────────────────────────────────────────────────────┐
│ ASTContextMinimizer                                 │
│                                                     │
│  ast.parse(source)    ← STRICTLY static analysis    │
│  ast.NodeVisitor      ← STRICTLY tree traversal     │
│  ast.get_source_segment ← STRICTLY text reading     │
│                                                     │
│  ✅ ZERO: eval(), exec(), compile("exec"),          │
│           subprocess, importlib, __import__         │
│  ✅ ZERO: network connections                       │
│  ✅ ZERO: disk writing                              │
└─────────────────────────────────────────────────────┘
```

### 5.2 Protection against Path Traversal

The Parser and Minimizer operate on paths provided by the CLI. Path validation occurs in the CLI layer (before invocation) and in `path_validator.py`:

```python
# The CLI validates paths BEFORE invoking the parser/minimizer:
for target in args.targets:
    validate_file_path(target, project_root)  # SecurityError on path traversal
    ctx = minimize_context(target)
```

### 5.3 API Keys Isolation

The Parser and Minimizer **do not have** access to API keys. They do not import `os.environ` or read `.env.agent`. They function as pure text transformers.

---

## 6. Error Handling and Fail-Safe

### 6.1 Error Hierarchy

```
MarkdownParser.parse()
    │
    ├── FileNotFoundError (file does not exist)
    │       → CLI: "Error: File 'X' does not exist." + exit(1)
    │
    ├── ValueError (missing required section)
    │       → CLI: "Missing required section: Definicja problemu (*)." + exit(1)
    │       → ZERO LLM tokens spent
    │
    └── ValueError (section is empty)
            → CLI: "Missing required section: ..." + exit(1)

ASTContextMinimizer.minimize()
    │
    ├── FileNotFoundError (file does not exist)
    │       → CLI: "Warning: Minimization of 'X' failed. Skipping."
    │       → Continues without this context
    │
    ├── SyntaxError (ast.parse() failed)
    │       → Fallback: raw text truncated to 500 lines
    │       → Trace (warning): "AST parse failed for X, using raw text fallback"
    │
    ├── Unsupported extension (.ts, .go, etc.)
    │       → Fallback: raw text truncated to 500 lines
    │       → No warning (expected MVP behavior)
    │
    └── UnicodeDecodeError (binary file)
            → CLI: "Warning: File 'X' is not text. Skipping."
```

### 6.2 Principle: Zero LLM tokens on parser errors

The Markdown Parser validates the input **prior** to any API invocation. If the file is invalid, the system doesn't launch the reasoning loop and does not spend tokens:

```
[Invalid MD file] → ValueError → CLI error → exit(1)
                                    (ZERO API costs)

[Valid MD file] → TaskRequest → Orchestrator → LLM
                                   (costs incur here)
```

---

## 7. Implementation Steps

### Step 1: `MarkdownParser` Implementation (`src/services/parser.py`)

**File**: `src/services/parser.py`

`MarkdownParser` class with methods:
1. `parse(file_path) -> TaskRequest` — public entry point.
2. `_extract_sections(content) -> Dict[str, Optional[str]]` — regex extraction.
3. `_validate_and_build(sections) -> TaskRequest` — validation + building.
4. Top-level function `parse_task_markdown(file_path)` — convenience wrapper.

**Check**:
- Test: valid MD file with 3 sections → `TaskRequest` with populated fields.
- Test: valid MD file without "Proponowane rozwiązanie" → `proposed_solution=None`.
- Test: missing "Definicja problemu (*)" → `ValueError`.
- Test: missing "Oczekiwany rezultat (*)" → `ValueError`.
- Test: empty section (only HTML comments) → treated as missing → `ValueError`.
- Test: HTML comments stripped from section bodies.
- Test: whitespace stripped from section bodies.

---

### Step 2: `ASTContextMinimizer` Implementation (`src/services/ast_minimizer.py`)

**File**: `src/services/ast_minimizer.py`

`ASTContextMinimizer` class with methods:
1. `minimize(file_path, expand_symbols) -> MinimizedContext` — public entry point.
2. `_minimize_python(source, expand_symbols) -> str` — AST-based reduction.
3. `_fallback_raw_text(source) -> str` — raw text fallback.

**Check**:
- Test: `.py` file with classes and functions → signatures + `...` instead of bodies.
- Test: `.py` file with `expand_symbols={"foo"}` → full `foo` body, remainder truncated.
- Test: `.py` file < 500 lines, SyntaxError → entire raw text (< limit).
- Test: `.py` file > 500 lines, SyntaxError → raw text truncated to 500 lines.
- Test: `.ts` file → raw text fallback.
- Test: `.go` file → raw text fallback.

---

### Step 3: `_MinimizingVisitor` Implementation (internal AST visitor)

**File**: `src/services/ast_minimizer.py` (internal class)

`_MinimizingVisitor(ast.NodeVisitor)` class:
1. `visit_Import` — preserve fully.
2. `visit_ImportFrom` — preserve fully.
3. `visit_ClassDef` — signature + decorators + method recursion.
4. `visit_FunctionDef` / `visit_AsyncFunctionDef` — signature + `...`.
5. `visit_Assign` / `visit_AnnAssign` — preserve at module level.
6. Expansion zones: `node.name in expand_symbols` check.

**Check** (AST node handling table):
- Test: `import os` → preserved.
- Test: `from typing import List` → preserved.
- Test: `class Foo(Bar):` → signature with base.
- Test: `def calc(x: int) -> float:` → signature + `...`.
- Test: `async def fetch(url: str) -> Response:` → signature + `...`.
- Test: `MAX_RETRIES = 3` (module) → preserved.
- Test: local variable in function → NOT preserved (body truncated).
- Test: expansion zone → full body preserved.
- Test: decorators (`@staticmethod`) → preserved.

---

### Step 4: CLI Hookup (`src/cli.py`)

**File**: `src/cli.py` (modification)

Parser and minimizer integration in the CLI sequence:
1. `parse_task_markdown(args.task_file)` → `TaskRequest`.
2. `for target in args.targets: minimize_context(target)` → `List[MinimizedContext]`.
3. Assemble `OrchestratorInput(task, minimized_contexts, ...)`.

> Such integration is already outlined in `cli-plan.md §3.1` (lines 247-265).

---

### Step 5: Unit and Integration Tests

**Files**: `tests/test_parser.py`, `tests/test_ast_minimizer.py`

#### Parser Tests (`test_parser.py`):
1. **Valid MD file test**: All 3 sections → `TaskRequest` accurately populated.
2. **Missing optional section test**: Missing "Proponowane rozwiązanie" → `proposed_solution=None`.
3. **Missing required section test (problem)**: → `ValueError` with clear message.
4. **Missing required section test (result)**: → `ValueError` with clear message.
5. **Empty required section test**: Section containing only HTML comments → `ValueError`.
6. **HTML comment removal test**: `<!-- comment -->` pulled from content.
7. **Whitespace stripping test**: Leading/trailing whitespace clipped.
8. **Non-existent file test**: → `FileNotFoundError`.
9. **Case-insensitive matching test**: `## definicja Problemu (*)` → matched.
10. **task-template.md test**: Parsing the reference repo template → empty sections → `ValueError`.

#### AST Minimizer Tests (`test_ast_minimizer.py`):
1. **Valid .py file minimization test**: Classes → signatures, bodies → `...`.
2. **Import preservation test**: `import`, `from ... import` → preserved.
3. **Expansion zones test**: `expand_symbols={"foo"}` → full `foo` body.
4. **Multiple expansion zones test**: `expand_symbols={"foo", "Bar"}` → both expanded.
5. **SyntaxError fallback test (small file)**: File < 500 lines → whole raw text.
6. **SyntaxError fallback test (large file)**: File > 500 lines → truncated to 500.
7. **.ts file test**: → raw text fallback.
8. **.go file test**: → raw text fallback.
9. **.json file test**: → raw text fallback.
10. **Decorators test**: `@staticmethod`, `@property` → preserved in signature.
11. **Async functions test**: `async def` → signature holding `async`.
12. **Module constants test**: `MAX = 3` → held at top-level.
13. **Nested classes test**: Class inside class → nested signature.
14. **Accurate original_lines test**: `MinimizedContext.original_lines` == actual file line count.
15. **Empty .py file test**: Textless file → `MinimizedContext` with empty `minimized_content`.

---

## Project File Summary

```
src/
├── models.py                          # TaskRequest, MinimizedContext (existing)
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
│       ├── _MinimizingVisitor         # internal ast.NodeVisitor
│       └── minimize_context()          # convenience wrapper
tests/
├── test_parser.py                     # Parser unit tests (NEW)
├── test_ast_minimizer.py              # Minimizer unit tests (NEW)
```

