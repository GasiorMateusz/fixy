from typing import Optional, TYPE_CHECKING

from src.models import CommandExecutionResult, GitBranchConfig
from src.exceptions import GitDirtyWorkingTreeError

if TYPE_CHECKING:
    from src.services.execution import OfflineExecutionManager


class GitManager:
    """
    Hermetic Git operations manager.
    Operates exclusively via subprocess (git CLI), never via shell=True.
    Blocks merge/push. Creates dedicated fixy/task-XXX branches.
    """

    def __init__(
        self,
        project_root: str,
        oem: "OfflineExecutionManager",
    ) -> None:
        self._project_root = project_root
        self._oem = oem  # OEM instance for shared sandbox
        self._run = self._oem._run_subprocess

    async def check_dirty_tree(self) -> None:
        """
        Checks if the working tree is clean (git status --porcelain).
        Raises GitDirtyWorkingTreeError if the repository is dirty.
        """
        result = await self._run(
            ["git", "status", "--porcelain"],
            cwd=self._project_root,
        )

        if result.stdout.strip():
            raise GitDirtyWorkingTreeError(
                "Repository contains uncommitted changes.\n"
                "Run 'git stash' or 'git commit' before running fixy."
            )

    async def get_current_branch(self) -> str:
        """Returns the current branch name (git rev-parse --abbrev-ref HEAD)."""
        result = await self._run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=self._project_root,
        )
        return result.stdout.strip()

    async def create_branch(self, task_id: str) -> GitBranchConfig:
        """
        Creates a new branch fixy/task-<id> based on the current branch.
        Switches to the new branch (git checkout -b).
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
        Generates changes diff. If base_branch is provided, compares with it.
        Otherwise compares with HEAD (staged + unstaged).
        """
        if base_branch:
            cmd = ["git", "diff", f"{base_branch}..HEAD"]
        else:
            cmd = ["git", "diff", "HEAD"]

        result = await self._run(cmd, cwd=self._project_root)
        return result.stdout

    async def commit_changes(self, message: str) -> CommandExecutionResult:
        """
        Commits all changes on the current branch.
        1. git add -A
        2. git commit -m <message>
        """
        await self._run(["git", "add", "-A"], cwd=self._project_root)

        return await self._run(
            ["git", "commit", "-m", message],
            cwd=self._project_root,
        )
