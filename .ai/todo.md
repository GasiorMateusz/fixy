

## Implementation order (reference)

```text
Phase 1: Foundations
  ├── src/models.py                    ✅ Done (added 9 missing models)
  ├── src/exceptions.py                ✅ Done (SecurityError, BudgetExhaustedError, etc.)
  └── src/services/openrouter_service.py  ✅ Plan ready

Phase 2: Surroundings tools
  ├── src/services/parser.py           ✅ Plan ready (added minimize_context wrapper)
  ├── src/services/ast_minimizer.py    ✅ Plan ready (added minimize_context wrapper)
  ├── src/services/execution.py        ✅ Plan ready
  └── src/services/git_ops.py          ✅ Plan ready (fixed DI)

Phase 3: Agents
  ├── src/agents/coder.py              ✅ Plan ready (added GatekeeperInput)
  ├── src/agents/gatekeeper.py         ✅ Plan ready
  └── src/agents/orchestrator.py       ✅ Plan ready (DELETE handling, task_id addition)

Phase 4: Interface
  ├── src/cli.py                       ✅ Plan ready (fixed DI)
  ├── src/cli_callback.py              ✅ Plan ready
  └── main.py                          ✅ Plan ready
```
