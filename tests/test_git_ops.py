import pytest
from unittest.mock import AsyncMock, MagicMock

from src.exceptions import GitDirtyWorkingTreeError
from src.services.git_ops import GitManager
from src.services.execution import OfflineExecutionManager
from src.models import CommandExecutionResult

@pytest.fixture
def mock_oem():
    oem = MagicMock(spec=OfflineExecutionManager)
    oem._run_subprocess = AsyncMock()
    return oem

@pytest.fixture
def git_manager(mock_oem):
    return GitManager(project_root="/test/repo", oem=mock_oem)


@pytest.mark.asyncio
async def test_dirty_tree_clean(git_manager, mock_oem):
    # git status --porcelain returns an empty string
    mock_oem._run_subprocess.return_value = CommandExecutionResult(
        exit_code=0, stdout="", stderr="", execution_time_seconds=0.1, timeout_triggered=False
    )
    
    await git_manager.check_dirty_tree()
    
    mock_oem._run_subprocess.assert_called_once_with(["git", "status", "--porcelain"], cwd="/test/repo")

@pytest.mark.asyncio
async def test_dirty_tree_dirty(git_manager, mock_oem):
    # git status returns some modifications
    mock_oem._run_subprocess.return_value = CommandExecutionResult(
        exit_code=0, stdout=" M file.txt", stderr="", execution_time_seconds=0.1, timeout_triggered=False
    )
    
    with pytest.raises(GitDirtyWorkingTreeError):
        await git_manager.check_dirty_tree()

@pytest.mark.asyncio
async def test_create_branch(git_manager, mock_oem):
    # get_current_branch returns 'main'
    mock_oem._run_subprocess.side_effect = [
        CommandExecutionResult(exit_code=0, stdout="main\n", stderr="", execution_time_seconds=0.1, timeout_triggered=False),
        CommandExecutionResult(exit_code=0, stdout="", stderr="", execution_time_seconds=0.1, timeout_triggered=False)
    ]
    
    branch_config = await git_manager.create_branch("001")
    assert branch_config.branch_name == "fixy/task-001"
    assert branch_config.base_branch == "main"
    assert branch_config.untracked_files == []

@pytest.mark.asyncio
async def test_get_diff(git_manager, mock_oem):
    mock_oem._run_subprocess.return_value = CommandExecutionResult(
        exit_code=0, stdout="diff output", stderr="", execution_time_seconds=0.1, timeout_triggered=False
    )
    
    diff_output = await git_manager.get_diff("main")
    assert diff_output == "diff output"
    mock_oem._run_subprocess.assert_called_once_with(["git", "diff", "main..HEAD"], cwd="/test/repo")

@pytest.mark.asyncio
async def test_commit_changes(git_manager, mock_oem):
    # 1 return values for `git add -A`
    # 2 return value for `git commit -m`
    mock_oem._run_subprocess.side_effect = [
        CommandExecutionResult(exit_code=0, stdout="", stderr="", execution_time_seconds=0.1, timeout_triggered=False),
        CommandExecutionResult(exit_code=0, stdout="[fixy/task-001 1234567] commit msg", stderr="", execution_time_seconds=0.1, timeout_triggered=False)
    ]
    
    res = await git_manager.commit_changes("Fix bug")
    assert mock_oem._run_subprocess.call_count == 2
    mock_oem._run_subprocess.assert_called_with(["git", "commit", "-m", "Fix bug"], cwd="/test/repo")
