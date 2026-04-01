import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from src.cli import build_argument_parser, async_main


def test_argparse_run_with_task_file():
    """Poprawne parsowanie 'run ./issue.md'."""
    parser = build_argument_parser()
    args = parser.parse_args(["run", "./issue.md"])
    assert args.command == "run"
    assert args.task_file == "./issue.md"
    assert args.targets == []
    assert args.yes is False


def test_argparse_run_with_targets():
    """Poprawne parsowanie z -targets."""
    parser = build_argument_parser()
    args = parser.parse_args(["run", "./issue.md", "-targets", "a.py", "b.py"])
    assert args.targets == ["a.py", "b.py"]


def test_argparse_run_with_yes():
    """Poprawne parsowanie --yes."""
    parser = build_argument_parser()
    args = parser.parse_args(["run", "./issue.md", "--yes"])
    assert args.yes is True


def test_argparse_missing_command():
    """Brak subcommand → SystemExit."""
    parser = build_argument_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])
