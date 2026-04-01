class FixyError(Exception):
    """Base exception class for the fixy application."""
    pass

class GitDirtyWorkingTreeError(FixyError):
    """Raised when the git repository has uncommitted changes (e.g. denies running the Orchestrator)."""
    pass

class BudgetExhaustedError(FixyError):
    """Raised when retries in the AI loop fail-safe budget are exhausted."""
    pass

class SecurityError(FixyError):
    """Raised due to a security violation (e.g. path traversal, environment escape, forbidden commands)."""
    pass

class ParseError(FixyError, ValueError):
    """Raised on md file validation failure - broken Markdown sections."""
    pass
