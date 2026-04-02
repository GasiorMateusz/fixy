from pathlib import Path
from src.exceptions import SecurityError

def validate_file_path(file_path: str, project_root: str) -> str:
    """
    Checks if the file path sits within the project directory.
    Protects against path traversal (e.g., ../../etc/passwd).
    """
    resolved = Path(project_root, file_path).resolve()
    project_resolved = Path(project_root).resolve()
    
    # Check if the resolved input path starts with the resolved project root directory
    if not str(resolved).startswith(str(project_resolved)):
        raise SecurityError(
            f"Path traversal detected: '{file_path}' resolves outside project root."
        )
    
    return str(resolved)
