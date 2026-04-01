import pytest
from src.services.parser import MarkdownParser, parse_task_markdown

def test_parse_valid_markdown(tmp_path):
    content = """
## Definicja problemu (*)
To jest problem.

<!-- jakiś test html -->
## Oczekiwany rezultat (*)  
Oczekujemy poprawy.

## Proponowane rozwiązanie
To jest rozwiązanie.
"""
    file = tmp_path / "task.md"
    file.write_text(content, encoding="utf-8")
    
    task = parse_task_markdown(str(file))
    assert task.problem_definition == "To jest problem."
    assert task.expected_results == "Oczekujemy poprawy."
    assert task.proposed_solution == "To jest rozwiązanie."

def test_parse_missing_optional_section(tmp_path):
    content = """
## Definicja problemu (*)
Problem.
## Oczekiwany rezultat (*)
Rezultat.
"""
    file = tmp_path / "task.md"
    file.write_text(content, encoding="utf-8")
    
    task = parse_task_markdown(str(file))
    assert task.problem_definition == "Problem."
    assert task.expected_results == "Rezultat."
    assert task.proposed_solution is None

def test_parse_missing_required_section(tmp_path):
    content = """
## Oczekiwany rezultat (*)
Rezultat.
"""
    file = tmp_path / "task.md"
    file.write_text(content, encoding="utf-8")
    
    with pytest.raises(ValueError, match="Brak wymaganej sekcji: Definicja problemu"):
        parse_task_markdown(str(file))

def test_parse_empty_required_section(tmp_path):
    content = """
## Definicja problemu (*)
<!-- tylko komentarz -->
## Oczekiwany rezultat (*)
Rezultat.
"""
    file = tmp_path / "task.md"
    file.write_text(content, encoding="utf-8")
    
    with pytest.raises(ValueError, match="Brak wymaganej sekcji: Definicja problemu"):
         parse_task_markdown(str(file))

def test_file_not_found():
    with pytest.raises(FileNotFoundError):
        parse_task_markdown("nieistnieje.md")
