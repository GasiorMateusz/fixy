class FixyError(Exception):
    """Bazowa klasa wyjątków dla aplikacji fixy."""
    pass

class GitDirtyWorkingTreeError(FixyError):
    """Zgłaszany, gdy repozytorium gita ma niezatwierdzone zmiany (np. odrzuca uruchomienie Okiestratora)."""
    pass

class BudgetExhaustedError(FixyError):
    """Zgłaszany, gdy skończą się ponowienia prób w fail-safe budżecie pętli AI."""
    pass

class SecurityError(FixyError):
    """Zgłaszany z uwagi na naruszenie bezpieczeństwa (np. path traversal, ucieczka ze środowiska, niedozwolone komendy)."""
    pass

class ParseError(FixyError, ValueError):
    """Zgłaszany w przypadku walidacji pliku md - złamane sekcje Markdown."""
    pass
