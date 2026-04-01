class FixyError(Exception):
    """
    Bazowy wyjątek dla wszystkich błędów rzucanych przez system fixy.
    Dziedziczą z niego specyficzne błędy, aby ułatwić globalne zarządzanie błędami w CLI.
    """
    pass


class BudgetExhaustedError(FixyError):
    """
    Rzucany, gdy wyczerpie się budżet ponownych prób dla danego zadania (np. task_budget_retries).
    Oznacza, że system po wielokrotnych próbach zaaplikowania poprawek przez Codera
    i odrzuceniach przez Gatekeepera, uznaje, że nie jest w stanie wygenerować pożądanego kodu.
    """
    def __init__(self, message: str = "Wyczerpano budżet ponownych prób. System nie mógł znaleźć poprawnego rozwiązania."):
        super().__init__(message)


class SecurityError(FixyError):
    """
    Rzucany w przypadku wykrycia potencjalnego zagrożenia bezpieczeństwa.
    Przykłady obejmują próby obejścia sandboxing'u (np. path traversal poza project_root),
    niebezpieczne wywołania basha (wykrycie injection lub prób ucieczki) lub operacje
    na plikach konfiguracyjnych/zabezpieczonych, do których system nie ma dostępu.
    """
    def __init__(self, message: str = "Wykryto naruszenie bezpieczeństwa lub próbę obejścia sandboxa."):
        super().__init__(message)


class GitDirtyWorkingTreeError(FixyError):
    """
    Rzucany, gdy zainicjowanie nowego zadania w systemie fixy następuje
    przy brudnym (niezakomitowanym lub z niesklasyfikowanymi zmianami) środowisku Git.
    Wymusza na deweloperze commit lub `git stash` bieżącej pracy przed stworzeniem brancha agentskiego.
    """
    def __init__(self, message: str = "Drzewo robocze(Git) jest modyfikowane. Przed uruchomieniem Fixy zacommituj swoje dotychczasowe zmiany lub odłóż je za pomocą git stash."):
        super().__init__(message)
