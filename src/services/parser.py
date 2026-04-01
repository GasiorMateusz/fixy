import re
from pathlib import Path
from typing import Optional, Dict

from src.models import TaskRequest


# Regex patterns for Markdown sections
SECTION_PATTERNS: Dict[str, str] = {
    "problem_definition": r"^##\s+Problem definition\s*\(\*\)\s*$",
    "expected_results":   r"^##\s+Expected result\s*\(\*\)\s*$",
    "proposed_solution":  r"^##\s+Proposed solution\s*$",
}

# Pattern for HTML comments to remove
HTML_COMMENT_PATTERN = re.compile(r"<!--.*?-->", re.DOTALL)

# Pattern for any ## header (section separator)
NEXT_SECTION_PATTERN = re.compile(r"^##\s+", re.MULTILINE)


class MarkdownParser:
    """
    Deterministic Markdown file parser for fixy requests.
    Extracts sections from the format defined in task-template.md.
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
            ValueError: Missing required section or empty section.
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
        Section content = text between ## header and the next ## header (or EOF).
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

            # Get text after the header up to the next ## or EOF
            start_pos = match.end()
            rest = content[start_pos:]

            # Find the next ## header
            next_section = NEXT_SECTION_PATTERN.search(rest)
            if next_section:
                section_text = rest[:next_section.start()]
            else:
                section_text = rest

            # Clean HTML comments and whitespace
            cleaned = HTML_COMMENT_PATTERN.sub("", section_text).strip()

            if cleaned:
                result[field_name] = cleaned

        return result

    @staticmethod
    def _validate_and_build(sections: Dict[str, Optional[str]]) -> TaskRequest:
        """Validates required sections and builds TaskRequest."""
        if sections["problem_definition"] is None:
            raise ValueError(
                "Missing required section: Problem definition (*).\n"
                "The file must contain the header '## Problem definition (*)' with appropriate content."
            )

        if sections["expected_results"] is None:
            raise ValueError(
                "Missing required section: Expected result (*).\n"
                "The file must contain the header '## Expected result (*)' with appropriate content."
            )

        return TaskRequest(
            problem_definition=sections["problem_definition"],
            expected_results=sections["expected_results"],
            proposed_solution=sections["proposed_solution"],
        )


def parse_task_markdown(file_path: str) -> TaskRequest:
    """Top-level wrapper: parses Markdown file to TaskRequest."""
    return MarkdownParser.parse(file_path)
