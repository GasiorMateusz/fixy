import pytest
import asyncio
from pathlib import Path

from src.models import ExecutionConfig
from src.services.execution import OfflineExecutionManager
from src.exceptions import SecurityError

@pytest.fixture
def oem_config():
    return ExecutionConfig(
        subprocess_timeout_seconds=2.0,
        env_file_path=".env.agent.test",
        allowed_formatters=["black", "prettier"]
    )

@pytest.fixture
def oem(oem_config, tmp_path):
    # Create a dummy .env.agent.test in tmp_path
    env_file = tmp_path / ".env.agent.test"
    env_file.write_text("TEST_VAR=123\nOPENROUTER_API_KEY=secret_key\n", encoding="utf-8")
    
    # Add path and oem to root as tmp_path
    return OfflineExecutionManager(config=oem_config, project_root=str(tmp_path))

@pytest.mark.asyncio
async def test_subprocess_sanitized_env(oem):
    # env does not contain OPENROUTER_API_KEY
    env = await oem._load_sandbox_env()
    assert "TEST_VAR" in env
    assert env["TEST_VAR"] == "123"
    assert "OPENROUTER_API_KEY" not in env

@pytest.mark.asyncio
async def test_subprocess_timeout(oem):
    # sleep command that triggers timeout_triggered=True
    result = await oem._run_subprocess(["python", "-c", "import time; time.sleep(10)"], timeout=0.1)
    assert result.timeout_triggered is True
    assert result.exit_code == 1

@pytest.mark.asyncio
async def test_subprocess_shell_false_protection(oem):
    # Calling without shell does not interpret semicolon as command separator
    result = await oem._run_subprocess(["python", "-c", "print('hello; world')"])
    assert result.exit_code == 0
    assert result.stdout.strip() == "hello; world"

@pytest.mark.asyncio
async def test_formatter_detection(oem):
    # .py -> Black command
    cmd = oem._detect_formatter_cmd("test.py")
    assert cmd == ["black", "--quiet", "test.py"]
    
    # .ts -> Prettier command
    cmd = oem._detect_formatter_cmd("test.ts")
    assert cmd == ["prettier", "--write", "test.ts"]

    # .go -> None
    cmd = oem._detect_formatter_cmd("test.go")
    assert cmd is None

@pytest.mark.asyncio
async def test_formatter_whitelist(oem_config, tmp_path):
    oem_config.allowed_formatters = []
    oem_no_formatters = OfflineExecutionManager(config=oem_config, project_root=str(tmp_path))
    cmd = oem_no_formatters._detect_formatter_cmd("test.py")
    assert cmd is None

@pytest.mark.asyncio
async def test_write_and_format_no_formatter(oem, tmp_path):
    # file written, content unchanged
    result = await oem.write_and_format("test.go", "package main")
    assert result.formatted_content == "package main"
    assert "No formatter configured" in result.formatter_result.stdout

@pytest.mark.asyncio
async def test_delete_file_path_traversal(oem):
    # Path traversal (Attempt to escape outside root directory)
    with pytest.raises(SecurityError):
        await oem.delete_file("../../etc/passwd")

@pytest.mark.asyncio
async def test_run_tests_default_command(oem):
    # test_command is mapped properly and executed gracefully
    result = await oem.run_tests(["python", "-c", "print('tests pass')"])
    assert result.exit_code == 0
    assert result.stdout.strip() == "tests pass"
