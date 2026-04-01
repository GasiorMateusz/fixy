import asyncio
import os
import time
from pathlib import Path
from typing import Dict, List, Optional

from dotenv import dotenv_values

from src.models import (
    CommandExecutionResult,
    ExecutionConfig,
    WriteAndFormatResult,
)
from src.exceptions import SecurityError


# Mapowanie rozszerzeń plików na komendy formatterów
FORMATTER_MAP: Dict[str, List[str]] = {
    ".py": ["black", "--quiet", "--check"],
    ".ts": ["prettier", "--write"],
    ".tsx": ["prettier", "--write"],
    ".js": ["prettier", "--write"],
    ".jsx": ["prettier", "--write"],
}


class OfflineExecutionManager:
    """
    Hermetyczny menedżer egzekucji poleceń systemowych.
    Wszystkie subprocess uruchamiane z shell=False, env z .env.agent, twardy timeout.
    """

    def __init__(
        self,
        config: ExecutionConfig,
        project_root: str,
    ) -> None:
        self._config = config
        self._project_root = project_root
        self._sandbox_env: Optional[Dict[str, str]] = None

    async def _load_sandbox_env(self) -> Dict[str, str]:
        """
        Ładuje zmienne środowiskowe WYŁĄCZNIE z .env.agent.
        Nie dziedziczy os.environ (z wyjątkiem zmiennych minimalnych jak PATH, HOME).
        Dodaje to bezpieczeństwo przed wyciekiem kluczy API.
        """
        if self._sandbox_env is not None:
            return self._sandbox_env

        env_path = Path(self._project_root) / self._config.env_file_path
        agent_vars = dotenv_values(str(env_path)) if env_path.exists() else {}

        self._sandbox_env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", os.environ.get("USERPROFILE", "")),
            "LANG": os.environ.get("LANG", "en_US.UTF-8"),
        }

        # Ignorujemy wrażliwe klucze API - ochrona projektu
        for key, value in agent_vars.items():
            if key != "OPENROUTER_API_KEY" and value is not None:
                self._sandbox_env[key] = value

        return self._sandbox_env

    async def _run_subprocess(
        self,
        cmd: List[str],
        *,
        cwd: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> CommandExecutionResult:
        """
        Prywatny helper subprocess — rdzeń OEM.
        
        Gwarancje:
        - shell=False (zawsze)
        - env=sandbox_env (nigdy os.environ)
        - timeout z process.kill() chroniący przed deadlock w formatterach/testach.
        """
        sandbox_env = await self._load_sandbox_env()
        effective_timeout = timeout or self._config.subprocess_timeout_seconds
        effective_cwd = cwd or self._project_root

        start_time = time.monotonic()
        timeout_triggered = False

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=effective_cwd,
                env=sandbox_env,
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    process.communicate(),
                    timeout=effective_timeout,
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                timeout_triggered = True
                stdout_bytes = b""
                stderr_bytes = f"TIMEOUT: Process killed after {effective_timeout}s".encode()

        except FileNotFoundError as e:
            elapsed = time.monotonic() - start_time
            return CommandExecutionResult(
                exit_code=127,
                stdout="",
                stderr=f"Command not found: {cmd[0]} ({e})",
                execution_time_seconds=round(elapsed, 3),
                timeout_triggered=False,
            )
        except Exception as e:
            elapsed = time.monotonic() - start_time
            return CommandExecutionResult(
                exit_code=1,
                stdout="",
                stderr=f"Unexpected error executing {cmd[0]}: {str(e)}",
                execution_time_seconds=round(elapsed, 3),
                timeout_triggered=False,
            )

        elapsed = time.monotonic() - start_time

        return CommandExecutionResult(
            exit_code=process.returncode if process.returncode is not None and not timeout_triggered else 1,
            stdout=stdout_bytes.decode("utf-8", errors="replace") if stdout_bytes else "",
            stderr=stderr_bytes.decode("utf-8", errors="replace") if stderr_bytes else "",
            execution_time_seconds=round(elapsed, 3),
            timeout_triggered=timeout_triggered,
        )

    def _detect_formatter_cmd(self, file_path: str) -> Optional[List[str]]:
        """
        Detekcja formattera z użyciem ExecutionConfig.allowed_formatters.
        Zwraca listę argumentów komendy lub None.
        """
        ext = Path(file_path).suffix.lower()
        cmd_template = FORMATTER_MAP.get(ext)

        if cmd_template is None:
            return None

        formatter_name = cmd_template[0]
        if formatter_name not in self._config.allowed_formatters:
            return None

        # Formattowanie bezpośrednie in-place
        if formatter_name == "black":
            return ["black", "--quiet", file_path]
        elif formatter_name == "prettier":
            return ["prettier", "--write", file_path]

        return None

    async def write_and_format(
        self,
        file_path: str,
        content: str,
    ) -> WriteAndFormatResult:
        """
        Zapisuje treść i instaluje ją w projekcie pod podaną ścieżką obrobioną formatterem.
        """
        abs_path = (Path(self._project_root) / file_path).resolve()
        project_resolved = Path(self._project_root).resolve()

        if not str(abs_path).startswith(str(project_resolved)):
            raise SecurityError(
                f"Path traversal detected in write_and_format: '{file_path}' resolves outside project root."
            )

        # 1. Zapis pliku
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(content, encoding="utf-8")

        # 2. Detekcja i formatowanie
        formatter_cmd = self._detect_formatter_cmd(file_path)

        if formatter_cmd is not None:
            formatter_result = await self._run_subprocess(formatter_cmd)
            formatted_content = abs_path.read_text(encoding="utf-8")
        else:
            formatter_result = CommandExecutionResult(
                exit_code=0,
                stdout="No formatter configured for this file type.",
                stderr="",
                execution_time_seconds=0.0,
                timeout_triggered=False,
            )
            formatted_content = content

        return WriteAndFormatResult(
            formatted_content=formatted_content,
            formatter_result=formatter_result,
        )

    async def run_tests(
        self,
        test_command: Optional[List[str]] = None,
    ) -> CommandExecutionResult:
        """
        Uruchamia testy deterministyczne w obrębie sandobox'a dla Bramkarza.
        Domyslną komendą jest pytest dla powłoki Pythona.
        """
        cmd = test_command or ["python", "-m", "pytest", "--tb=short", "-q"]
        return await self._run_subprocess(cmd)

    async def delete_file(self, file_path: str) -> None:
        """
        Usuwa plik roboczy ze środowiska.
        Zapewnia walidacje SecurityPath Traversal, przeciwdziałając eskalacjom agenta.
        """
        abs_path = (Path(self._project_root) / file_path).resolve()
        project_resolved = Path(self._project_root).resolve()

        if not str(abs_path).startswith(str(project_resolved)):
            raise SecurityError(
                f"Path traversal detected in delete_file: '{file_path}' resolves outside project root."
            )

        if abs_path.exists() and abs_path.is_file():
            abs_path.unlink()
