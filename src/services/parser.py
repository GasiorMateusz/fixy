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
            ValueError: Brak wymaganej sekcji lub pusta sekcja.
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
                "Plik musi zawierać nagłówek '## Definicja problemu (*)' z odpowiednią treścią."
            )

        if sections["expected_results"] is None:
            raise ValueError(
                "Brak wymaganej sekcji: Oczekiwany rezultat (*).\n"
                "Plik musi zawierać nagłówek '## Oczekiwany rezultat (*)' z odpowiednią treścią."
            )

        return TaskRequest(
            problem_definition=sections["problem_definition"],
            expected_results=sections["expected_results"],
            proposed_solution=sections["proposed_solution"],
        )


def parse_task_markdown(file_path: str) -> TaskRequest:
    """Top-level wrapper: parsuje plik Markdown do TaskRequest."""
    return MarkdownParser.parse(file_path)
