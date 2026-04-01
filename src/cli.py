import argparse
import asyncio
import sys
from pathlib import Path

from dotenv import load_dotenv
import rich.console

from src.models import (
    LLMConfig, ExecutionConfig, OrchestratorConfig, OrchestratorInput,
)
from src.services.openrouter_service import OpenRouterLLMService
from src.services.parser import parse_task_markdown
from src.services.ast_minimizer import minimize_context
from src.services.execution import OfflineExecutionManager
from src.services.git_ops import GitManager
from src.agents.coder import CodingAgentService
from src.agents.gatekeeper import GatekeeperService
from src.agents.orchestrator import OrchestratorService
from src.cli_callback import RichCLICallback
from src.exceptions import (
    FixyError, BudgetExhaustedError, SecurityError, GitDirtyWorkingTreeError,
)


def build_argument_parser() -> argparse.ArgumentParser:
    """Buduje parser argumentów CLI."""
    parser = argparse.ArgumentParser(
        prog="fixy",
        description="AI-powered bug fixer with human-in-the-loop.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run",
        help="Uruchom fixy z plikiem zgłoszenia Markdown.",
    )
    run_parser.add_argument(
        "task_file",
        type=str,
        help="Ścieżka do pliku .md ze zgłoszeniem zadania.",
    )
    run_parser.add_argument(
        "-targets",
        nargs="+",
        default=[],
        metavar="FILE",
        help="Lista plików docelowych do analizy kontekstowej (opcjonalne).",
    )
    run_parser.add_argument(
        "--yes",
        action="store_true",
        default=False,
        help="Auto-approve wszystkich HITL (z ostrzeżeniem o ryzyku).",
    )

    return parser


async def async_main(args: argparse.Namespace) -> int:
    """
    Główna funkcja asynchroniczna CLI.
    Montuje zależności (DI), parsuje wejście, uruchamia Orkiestratora.
    Zwraca exit code (0 = sukces, 1 = błąd).
    """
    console = rich.console.Console(stderr=True)

    # --- 1. Walidacja wejścia ---
    task_file = Path(args.task_file)
    if not task_file.exists() or not task_file.is_file():
        console.print(f"[red]Błąd:[/] Plik '{args.task_file}' nie istnieje.")
        return 1

    project_root = str(Path.cwd().resolve())

    # --- 2. Ładowanie .env.agent ---
    env_path = Path(project_root) / ".env.agent"
    if not env_path.exists():
        console.print(
            f"[red]Błąd:[/] Plik '{env_path}' nie istnieje. "
            "Utwórz go z kluczem OPENROUTER_API_KEY."
        )
        return 1
    # Nie importujemy os.environ autorytatywnie gdzie popadnie - dotenv robi to na starcie
    load_dotenv(dotenv_path=str(env_path), override=False)

    # --- 3. Parsowanie Markdown → TaskRequest ---
    try:
        task_request = parse_task_markdown(str(task_file))
    except ValueError as e:
        console.print(f"[red]Błąd parsowania pliku Markdown:[/] {e}")
        return 1

    # --- 4. AST Minimalizacja kontekstu ---
    minimized_contexts = []
    for target in args.targets:
        target_path = Path(target)
        if target_path.exists() and target_path.is_file():
            try:
                ctx = minimize_context(str(target_path))
                minimized_contexts.append(ctx)
            except Exception as e:
                console.print(
                    f"[yellow]Ostrzeżenie:[/] Minimalizacja '{target}' "
                    f"nie powiodła się: {e}. Pomijam."
                )

    # --- 5. Montaż OrchestratorInput ---
    import uuid
    orchestrator_input = OrchestratorInput(
        task=task_request,
        minimized_contexts=minimized_contexts,
        target_files=args.targets,
        project_root=project_root,
        task_id=uuid.uuid4().hex[:8],
    )

    # --- 6. Dependency Injection ---
    llm_config = LLMConfig()
    exec_config = ExecutionConfig()
    orch_config = OrchestratorConfig()

    llm_service = OpenRouterLLMService(config=llm_config)
    oem = OfflineExecutionManager(config=exec_config, project_root=project_root)
    git_manager = GitManager(project_root=project_root, oem=oem)
    coder_service = CodingAgentService(llm_service=llm_service)
    gatekeeper_service = GatekeeperService(llm_service=llm_service)

    orchestrator = OrchestratorService(
        llm_service=llm_service,
        coder_service=coder_service,
        gatekeeper_service=gatekeeper_service,
        oem=oem,
        git_manager=git_manager,
        llm_config=llm_config,
        exec_config=exec_config,
        orchestrator_config=orch_config,
    )

    # --- 7. CLI Callback ---
    cli_callback = RichCLICallback(
        console=console,
        auto_approve=args.yes,
    )

    # --- 8. Uruchomienie Orkiestratora ---
    trace = await orchestrator.run(orchestrator_input, cli_callback)

    # --- 9. Finalne podsumowanie ---
    await cli_callback.display_trace(trace)

    if trace.final_status.value == "SUCCESS":
        return 0
    return 1


def main() -> None:
    """Entry point CLI — synchroniczny wrapper nad async_main."""
    parser = build_argument_parser()
    args = parser.parse_args()

    if args.command == "run":
        try:
            exit_code = asyncio.run(async_main(args))
        except KeyboardInterrupt:
            rich.console.Console(stderr=True).print(
                "\n[yellow]Przerwano przez użytkownika (Ctrl+C).[/]"
            )
            exit_code = 130
        except FixyError as e:
            rich.console.Console(stderr=True).print(
                f"[red]Błąd fixy:[/] {e}"
            )
            exit_code = 1
        except Exception as e:
            rich.console.Console(stderr=True).print(
                f"[red]Nieoczekiwany błąd:[/] {type(e).__name__}: {e}"
            )
            exit_code = 1

        sys.exit(exit_code)


if __name__ == "__main__":
    main()
