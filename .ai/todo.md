

## Kolejność implementacji (referencyjna)

```
Faza 1: Fundamenty
  ├── src/models.py                    ✅ Gotowe (dodano 9 brakujących modeli)
  ├── src/exceptions.py                ✅ Gotowe (SecurityError, BudgetExhaustedError, itp.)
  └── src/services/openrouter_service.py  ✅ Plan gotowy

Faza 2: Narzędzia otoczenia
  ├── src/services/parser.py           ✅ Plan gotowy (dodano wrapper minimize_context)
  ├── src/services/ast_minimizer.py    ✅ Plan gotowy (dodano wrapper minimize_context)
  ├── src/services/execution.py        ✅ Plan gotowy
  └── src/services/git_ops.py          ✅ Plan gotowy (naprawiono DI)

Faza 3: Agenty
  ├── src/agents/coder.py              ✅ Plan gotowy (dodano GatekeeperInput)
  ├── src/agents/gatekeeper.py         ✅ Plan gotowy
  └── src/agents/orchestrator.py       ✅ Plan gotowy (obsługa DELETE, task_id)

Faza 4: Interfejs
  ├── src/cli.py                       ✅ Plan gotowy (naprawiono DI)
  ├── src/cli_callback.py              ✅ Plan gotowy
  └── main.py                          ✅ Plan gotowy
```
