import ast
from pathlib import Path
from typing import Optional, Set

from src.models import MinimizedContext


# Line limit for fallback (raw text)
_RAW_TEXT_FALLBACK_LINES = 500

# Extensions supported by AST (MVP: Python only)
_AST_SUPPORTED_EXTENSIONS = {".py"}


class ASTContextMinimizer:
    """
    Reduces source files to signatures (classes, functions, imports).
    MVP: AST support for Python only (.py).
    Other languages: fallback to raw text truncated to N lines.
    """

    @staticmethod
    def minimize(
        file_path: str,
        *,
        expand_symbols: Optional[Set[str]] = None,
    ) -> MinimizedContext:
        """
        Minimizes the context of a source file.

        Args:
            file_path: Path to the source file.
            expand_symbols: Optional set of symbol names (functions/classes)
                            to fully expand (expansion zones).
                            E.g. {"calculate_total", "UserService"}.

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
        Uses ast.parse() + ast.NodeVisitor to reduce Python code.
        Preserves: class/function signatures, decorators, imports, constants.
        Truncates: function/method bodies (replaces with '...'), docstrings (outside expansion zones).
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
        Fallback: return raw text truncated to _RAW_TEXT_FALLBACK_LINES lines.
        Used when AST is unsupported (TS/Go) or ast.parse() raises SyntaxError.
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


class _MinimizingVisitor(ast.NodeVisitor):
    """
    AST visitor that reduces a Python tree to signatures.
    Expansion zones: symbols in expand_symbols retain full bodies.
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
        """Gets original source lines for a node."""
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

        # Expansion zone — retain full body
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

        # Recursion on methods (with increased indentation)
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

        # Expansion zone — retain full body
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
        """Retain module-level assignments (global constants)."""
        if self._indent_level == 0:
            self._output_lines.append(self._get_source_segment(node))

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        """Retain typed assignments at the module level."""
        if self._indent_level == 0:
            self._output_lines.append(self._get_source_segment(node))

    def generic_visit(self, node: ast.AST) -> None:
        """Default — recursion on children (ast.Module, etc.)."""
        for child in ast.iter_child_nodes(node):
            self.visit(child)


def minimize_context(file_path: str, expand_symbols: Optional[Set[str]] = None) -> MinimizedContext:
    """Top-level wrapper: reduces source file to AST context."""
    return ASTContextMinimizer.minimize(file_path, expand_symbols=expand_symbols)
