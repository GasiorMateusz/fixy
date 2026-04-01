import pytest
from src.services.parser import MarkdownParser, parse_task_markdown

def test_parse_valid_markdown(tmp_path):
    content = """
## Problem definition (*)
This is a problem.

<!-- some html test -->
## Expected result (*)  
We expect improvement.

## Proposed solution
This is a solution.
"""
    file = tmp_path / "task.md"
    file.write_text(content, encoding="utf-8")
    
    task = parse_task_markdown(str(file))
    assert task.problem_definition == "This is a problem."
    assert task.expected_results == "We expect improvement."
    assert task.proposed_solution == "This is a solution."

def test_parse_missing_optional_section(tmp_path):
    content = """
## Problem definition (*)
Problem.
## Expected result (*)
Result.
"""
    file = tmp_path / "task.md"
    file.write_text(content, encoding="utf-8")
    
    task = parse_task_markdown(str(file))
    assert task.problem_definition == "Problem."
    assert task.expected_results == "Result."
    assert task.proposed_solution is None

def test_parse_missing_required_section(tmp_path):
    content = """
## Expected result (*)
Result.
"""
    file = tmp_path / "task.md"
    file.write_text(content, encoding="utf-8")
    
    with pytest.raises(ValueError, match="Problem definition"):
        parse_task_markdown(str(file))

def test_parse_empty_required_section(tmp_path):
    content = """
## Problem definition (*)
<!-- just a comment -->
## Expected result (*)
Result.
"""
    file = tmp_path / "task.md"
    file.write_text(content, encoding="utf-8")
    
    with pytest.raises(ValueError, match="Problem definition"):
         parse_task_markdown(str(file))

def test_file_not_found():
    with pytest.raises(FileNotFoundError):
        parse_task_markdown("doesnotexist.md")
