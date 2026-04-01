from typing import Optional, TYPE_CHECKING

from src.models import CommandExecutionResult, GitBranchConfig
from src.exceptions import GitDirtyWorkingTreeError

if TYPE_CHECKING:
    from src.services.execution import OfflineExecutionManager


class GitManager:
    """
    Hermetyczny menedżer operacji Git.
    Operuje wyłącznie przez subprocess (git CLI), nigdy przez shell=True.
    Blokuje merge/push. Tworzy dedykowane branche fixy/task-XXX.
    """

    def __init__(
        self,
        project_root: str,
        oem: "OfflineExecutionManager",
    ) -> None:
        self._project_root = project_root
        self._oem = oem  # instancja OEM dla współdzielonego sandboksa
        self._run = self._oem._run_subprocess

    async def check_dirty_tree(self) -> None:
        """
        Sprawdza czystość drzewa roboczego (git status --porcelain).
        Rzuca GitDirtyWorkingTreeError jeśli repozytorium jest brudne.
        """
        result = await self._run(
            ["git", "status", "--porcelain"],
            cwd=self._project_root,
        )

        if result.stdout.strip():
            raise GitDirtyWorkingTreeError(
                "Repozytorium zawiera niezacommitowane zmiany.\n"
                "Wykonaj 'git stash' lub 'git commit' przed uruchomieniem fixy."
            )

    async def get_current_branch(self) -> str:
        """Zwraca nazwę bieżącej gałęzi (git rev-parse --abbrev-ref HEAD)."""
        result = await self._run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=self._project_root,
        )
        return result.stdout.strip()

    async def create_branch(self, task_id: str) -> GitBranchConfig:
        """
        Tworzy nowy branch fixy/task-<id> na bazie aktualnej gałęzi.
        Przechodzi na nowy branch (git checkout -b).
        """
        base_branch = await self.get_current_branch()
        branch_name = f"fixy/task-{task_id}"

        await self._run(
            ["git", "checkout", "-b", branch_name],
            cwd=self._project_root,
        )

        return GitBranchConfig(
            branch_name=branch_name,
            base_branch=base_branch,
            untracked_files=[],
        )

    async def get_diff(
        self,
        base_branch: Optional[str] = None,
    ) -> str:
        """
        Generuje diff zmian. Jeśli podano base_branch, porównuje z nim.
        W przeciwnym razie porównuje z HEAD (staged + unstaged).
        """
        if base_branch:
            cmd = ["git", "diff", f"{base_branch}..HEAD"]
        else:
            cmd = ["git", "diff", "HEAD"]

        result = await self._run(cmd, cwd=self._project_root)
        return result.stdout

    async def commit_changes(self, message: str) -> CommandExecutionResult:
        """
        Commituje wszystkie zmiany na bieżącym branchu.
        1. git add -A
        2. git commit -m <message>
        """
        await self._run(["git", "add", "-A"], cwd=self._project_root)

        return await self._run(
            ["git", "commit", "-m", message],
            cwd=self._project_root,
        )
