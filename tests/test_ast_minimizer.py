import pytest
from src.services.ast_minimizer import ASTContextMinimizer, minimize_context

def test_minimize_python_valid(tmp_path):
    code = """import os
from typing import List

class MyClass:
    def __init__(self):
        self.x = 1
        
    def do_work(self) -> None:
        pass
        
def standalone() -> int:
    return 42
"""
    file = tmp_path / "test.py"
    file.write_text(code, encoding="utf-8")
    
    ctx = minimize_context(str(file))
    assert ctx.file_path == str(file)
    assert ctx.original_lines == 14
    
    mini = ctx.minimized_content
    assert "import os" in mini
    assert "from typing import List" in mini
    assert "class MyClass:" in mini
    assert "def __init__(self): ..." in mini
    assert "def do_work(self) -> None: ..." in mini
    assert "def standalone() -> int: ..." in mini
    assert "self.x = 1" not in mini

def test_minimize_python_expansion(tmp_path):
    code = """
def kept() -> int:
    x = 1
    return x

def minimized() -> int:
    x = 2
    return x
"""
    file = tmp_path / "test.py"
    file.write_text(code, encoding="utf-8")
    
    ctx = minimize_context(str(file), expand_symbols={"kept"})
    mini = ctx.minimized_content
    
    assert "def kept() -> int:\n    x = 1\n    return x" in mini
    assert "def minimized() -> int: ..." in mini

def test_minimize_syntax_error_fallback(tmp_path):
    code = "def oops():\\nniepoprawny kod python{"
    file = tmp_path / "test.py"
    file.write_text(code, encoding="utf-8")
    
    ctx = minimize_context(str(file))
    # Na fallbacku dostajemy po prostu tekst z powrotem.
    assert ctx.minimized_content == code

def test_minimize_non_python_fallback(tmp_path):
    code = "function jsCall() { return 1; }"
    file = tmp_path / "test.js"
    file.write_text(code, encoding="utf-8")
    
    ctx = minimize_context(str(file))
    assert ctx.minimized_content == code

def test_minimize_file_not_found():
    with pytest.raises(FileNotFoundError):
        minimize_context("nieistnieje.py")
