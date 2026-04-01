import pytest
from io import StringIO
from rich.console import Console
from unittest.mock import AsyncMock, patch

from src.cli_callback import RichCLICallback
from src.models import (
    FileAction, ActionType, ExecutionTraceLog, ExecutionTraceLogStatus,
    TaskRequest,
)


@pytest.fixture
def console() -> Console:
    """Console renderujący do StringIO (bez rzeczywistego terminala)."""
    return Console(file=StringIO(), force_terminal=True)


@pytest.fixture
def callback(console: Console) -> RichCLICallback:
    return RichCLICallback(console=console, auto_approve=False)


@pytest.fixture
def auto_callback(console: Console) -> RichCLICallback:
    return RichCLICallback(console=console, auto_approve=True)


# --- display_plan ---

@pytest.mark.asyncio
async def test_display_plan_renders_table(callback: RichCLICallback):
    """Plan wyświetla Rich Table z poprawnymi kolumnami."""
    plan = [
        FileAction(
            action_type=ActionType.MODIFY,
            file_path="src/main.py",
            description="Napraw import",
        ),
        FileAction(
            action_type=ActionType.CREATE,
            file_path="src/utils.py",
            description="Nowy moduł pomocniczy",
        ),
    ]
    await callback.display_plan(plan)
    output = callback._console.file.getvalue()
    assert "src/main.py" in output
    assert "src/utils.py" in output
    assert "MODIFY" in output
    assert "CREATE" in output


# --- ask_approval ---

@pytest.mark.asyncio
async def test_ask_approval_yes(callback: RichCLICallback):
    """Odpowiedź 'y' → True."""
    with patch("src.cli_callback.asyncio.to_thread", new_callable=AsyncMock) as mock_thread:
        mock_thread.return_value = "y"
        result = await callback.ask_approval("Zatwierdzić?")
    assert result is True


@pytest.mark.asyncio
async def test_ask_approval_empty_enter(callback: RichCLICallback):
    """Pusty Enter → True (domyślne Yes)."""
    with patch("src.cli_callback.asyncio.to_thread", new_callable=AsyncMock) as mock_thread:
        mock_thread.return_value = ""
        result = await callback.ask_approval("Zatwierdzić?")
    assert result is True


@pytest.mark.asyncio
async def test_ask_approval_no(callback: RichCLICallback):
    """Odpowiedź 'n' → False."""
    with patch("src.cli_callback.asyncio.to_thread", new_callable=AsyncMock) as mock_thread:
        mock_thread.return_value = "n"
        result = await callback.ask_approval("Zatwierdzić?")
    assert result is False


@pytest.mark.asyncio
async def test_ask_approval_auto_mode(auto_callback: RichCLICallback):
    """Tryb --yes → zawsze True bez pytania."""
    result = await auto_callback.ask_approval("Zatwierdzić?")
    assert result is True


# --- ask_clarification ---

@pytest.mark.asyncio
async def test_ask_clarification_returns_input(callback: RichCLICallback):
    """Zwraca odpowiedź użytkownika (stripped)."""
    with patch("src.cli_callback.asyncio.to_thread", new_callable=AsyncMock) as mock_thread:
        mock_thread.return_value = "  src/api.py  "
        result = await callback.ask_clarification("Podaj ścieżkę pliku")
    assert result == "src/api.py"


@pytest.mark.asyncio
async def test_ask_clarification_auto_mode(auto_callback: RichCLICallback):
    """Tryb --yes → pusty string."""
    result = await auto_callback.ask_clarification("Podaj ścieżkę")
    assert result == ""


# --- display_diff ---

@pytest.mark.asyncio
async def test_display_diff_renders_syntax(callback: RichCLICallback):
    """Diff renderuje się z syntax highlighting (nie rzuca wyjątku)."""
    diff = "--- a/src/main.py\n+++ b/src/main.py\n@@ -1,3 +1,3 @@\n-old\n+new\n same"
    await callback.display_diff(diff)
    output = callback._console.file.getvalue()
    assert "old" in output or "new" in output  # Rich renderuje z kolorami


# --- display_trace ---

@pytest.mark.asyncio
async def test_display_trace_renders_status(callback: RichCLICallback):
    """Trace wyświetla status i eventy."""
    trace = ExecutionTraceLog(
        original_task=TaskRequest(
            problem_definition="Bug w API",
            expected_results="Testy przechodzą",
        ),
        final_status=ExecutionTraceLogStatus.SUCCESS,
        retries_used=1,
        trace_events_log=[
            "[ORCHESTRATOR] Plan zatwierdzony.",
            "[CODER] Attempt 1/3 for src/api.py (MODIFY)",
            "[GATEKEEPER] APPROVED: OK",
        ],
    )
    await callback.display_trace(trace)
    output = callback._console.file.getvalue()
    assert "SUCCESS" in output


# --- display_error ---

@pytest.mark.asyncio
async def test_display_error_renders_panel(callback: RichCLICallback):
    """Błąd renderuje się w czerwonym panelu."""
    await callback.display_error("Coś poszło nie tak")
    output = callback._console.file.getvalue()
    assert "Coś poszło nie tak" in output
