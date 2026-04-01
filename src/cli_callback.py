import asyncio
from typing import List

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.syntax import Syntax

from src.models import (
    FileAction, ExecutionTraceLog, ExecutionTraceLogStatus,
)


STATUS_COLORS = {
    ExecutionTraceLogStatus.PENDING:                    "dim",
    ExecutionTraceLogStatus.CLARIFICATION_NEEDED:       "yellow",
    ExecutionTraceLogStatus.PLAN_APPROVED:              "green",
    ExecutionTraceLogStatus.EXECUTING:                  "blue",
    ExecutionTraceLogStatus.GATEKEEPER_FAILED_RETRYING: "yellow",
    ExecutionTraceLogStatus.FAIL_SAFE_TRIGGERED:        "red",
    ExecutionTraceLogStatus.SUCCESS:                    "bold green",
}

AUTO_APPROVE_WARNING = (
    "[bold red]⚠  AUTO-APPROVE MODE (--yes) ACTIVE[/bold red]\n"
    "[red]All HITL approvals will be automatically accepted.\n"
    "NOT recommended for production repositories.[/red]"
)


class RichCLICallback:
    """
    Rich library implementation of CLICallbackProtocol.
    Renders plan, diff, trace, clarification, and approval in the terminal.
    """

    def __init__(self, console: Console, auto_approve: bool = False) -> None:
        self._console = console
        self._auto_approve = auto_approve

        if self._auto_approve:
            self._console.print(Panel(AUTO_APPROVE_WARNING, border_style="red"))

    async def display_plan(self, plan: List[FileAction]) -> None:
        """Renders the execution plan as a Rich Table with FileActions."""
        self._console.print()
        self._console.print("[bold]📋 Execution Plan[/bold]")

        table = Table(show_header=True, header_style="bold cyan")
        table.add_column("#", style="dim", width=4)
        table.add_column("Type", style="bold", width=8)
        table.add_column("File Path", style="green")
        table.add_column("Description of changes", style="white")

        action_styles = {
            "MODIFY": "[yellow]MODIFY[/yellow]",
            "CREATE": "[green]CREATE[/green]",
            "DELETE": "[red]DELETE[/red]",
        }

        for i, action in enumerate(plan, 1):
            styled_type = action_styles.get(
                action.action_type.value, action.action_type.value
            )
            table.add_row(
                str(i),
                styled_type,
                action.file_path,
                action.description,
            )

        self._console.print(table)
        self._console.print()

    async def ask_approval(self, prompt: str) -> bool:
        """
        Displays an approval prompt and expects Y/N.
        In --yes mode, automatically returns True with a warning.
        """
        if self._auto_approve:
            self._console.print(
                f"[dim]{prompt}[/dim] → [yellow]AUTO-APPROVED (--yes)[/yellow]"
            )
            return True

        response = await asyncio.to_thread(
            input, f"{prompt} (Y/n, Enter = Yes): "
        )
        return response.strip().lower() in ("", "y", "yes")

    async def ask_clarification(self, question: str) -> str:
        """
        Displays a clarification question and expects an answer.
        In --yes mode, returns an empty string (no additional information).
        """
        self._console.print()
        self._console.print(
            Panel(
                question,
                title="[bold yellow]❓ Clarification required[/bold yellow]",
                border_style="yellow",
            )
        )

        if self._auto_approve:
            self._console.print(
                "[dim]→ AUTO-SKIP (--yes): no additional information.[/dim]"
            )
            return ""

        response = await asyncio.to_thread(
            input, "Your answer: "
        )
        return response.strip()

    async def display_diff(self, diff: str) -> None:
        """Renders the diff of changes with syntax highlighting."""
        self._console.print()
        self._console.print("[bold]📝 Diff of changes:[/bold]")

        syntax = Syntax(
            diff,
            "diff",
            theme="monokai",
            line_numbers=True,
            word_wrap=True,
        )
        self._console.print(syntax)
        self._console.print()

    async def display_trace(self, trace: ExecutionTraceLog) -> None:
        """Renders the ExecutionTraceLog summary as Rich Panels + Table."""
        self._console.print()

        # --- Status panel ---
        status_color = STATUS_COLORS.get(trace.final_status, "white")
        self._console.print(
            Panel(
                f"[{status_color}]{trace.final_status.value}[/{status_color}]",
                title="[bold]📊 Final status[/bold]",
                # Extract main color component (e.g. from 'bold green' -> 'green')
                border_style=status_color.split()[-1],
            )
        )

        # --- Statistics ---
        stats_table = Table(show_header=False, box=None)
        stats_table.add_column("Key", style="dim")
        stats_table.add_column("Value", style="bold")
        stats_table.add_row("Retries used (globally)", str(trace.retries_used))
        stats_table.add_row(
            "Retries per file",
            ", ".join(
                f"{k}: {v}" for k, v in trace.retries_per_file.items()
            ) or "—",
        )
        stats_table.add_row(
            "Plan (files)",
            str(len(trace.plan)) if trace.plan else "—",
        )
        self._console.print(stats_table)

        # --- Event Log ---
        if trace.trace_events_log:
            self._console.print()
            self._console.print("[bold]📜 Execution Trace Log:[/bold]")
            for event in trace.trace_events_log:
                if event.startswith("[FAIL-SAFE]"):
                    self._console.print(f"  [red]{event}[/red]")
                elif event.startswith("[GATEKEEPER] REJECTED"):
                    self._console.print(f"  [yellow]{event}[/yellow]")
                elif event.startswith("[GATEKEEPER] APPROVED"):
                    self._console.print(f"  [green]{event}[/green]")
                elif event.startswith("[CODER]"):
                    self._console.print(f"  [cyan]{event}[/cyan]")
                elif event.startswith("[ORCHESTRATOR]"):
                    self._console.print(f"  [blue]{event}[/blue]")
                elif event.startswith("[OEM]"):
                    self._console.print(f"  [magenta]{event}[/magenta]")
                else:
                    self._console.print(f"  {event}")

        self._console.print()

    async def display_error(self, message: str) -> None:
        """Renders an error in a red Rich panel."""
        self._console.print(
            Panel(
                f"[red]{message}[/red]",
                title="[bold red]❌ Error[/bold red]",
                border_style="red",
            )
        )
