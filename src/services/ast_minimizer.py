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


def minimize_context(file_path: str, expand_symbols: Optional[Set[str]] = None) -> MinimizedContext:
    """Top-level wrapper: redukuje plik źródłowy do kontekstu AST."""
    return ASTContextMinimizer.minimize(file_path, expand_symbols=expand_symbols)
