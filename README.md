# fixy

> Autonomiczny asystent AI do rozwiązywania prostych zadań programistycznych i naprawy drobnych błędów — z pełną weryfikowalnością i kontrolą człowieka.

**fixy** to narzędzie CLI oparte na agentach AI z pętlą rozumowania (Reasoning Loop), które przyjmuje ustrukturyzowane zgłoszenie problemu w pliku Markdown, autonomicznie planuje i implementuje naprawę, a następnie prezentuje przetestowany, sformatowany kod na dedykowanym branchu Git — do zatwierdzenia przez człowieka.

---

## Spis treści

- [Kluczowe cechy](#kluczowe-cechy)
- [Architektura](#architektura)
- [Pętla rozumowania](#pętla-rozumowania-reasoning-loop)
- [Stos technologiczny](#stos-technologiczny)
- [Struktura projektu](#struktura-projektu)
- [Instalacja](#instalacja)
- [Konfiguracja](#konfiguracja)
- [Użycie](#użycie)
- [Format zgłoszenia zadania](#format-zgłoszenia-zadania)
- [Model bezpieczeństwa](#model-bezpieczeństwa)
- [Budżet i Fail-Safe](#budżet-i-fail-safe)
- [Modele danych (Pydantic)](#modele-danych-pydantic)
- [Planowane wsparcie platform](#planowane-wsparcie-platform)

---

## Kluczowe cechy

| Cecha | Opis |
|---|---|
| **Human-in-the-Loop** | Trójfazowa weryfikacja: klaryfikacja → zatwierdzenie planu → zatwierdzenie commitu. System **nigdy** nie modyfikuje kodu bez zgody użytkownika. |
| **Minimalizacja halucynacji** | Drastyczne ograniczanie kontekstu przez analizę AST. LLM widzi tylko sygnatury + strefę edycji, nie cały projekt. |
| **Izolacja środowiskowa** | Testy i kompilacja w hermetycznym sandboxie (`env = {}`). Klucze API nigdy nie trafiają do generowanego kodu. |
| **Strict Schema** | Wszystkie odpowiedzi LLM wymuszone przez Pydantic (strict mode) — eliminacja halucynacji formatowych. |
| **Automatyczne formatowanie** | Kod przechodzi przez Black (Python) / Prettier (TS/JS) przed każdą walidacją. |
| **Izolacja Git** | Zmiany na dedykowanym branchu `fixy/task-XXX`. Zakaz automatycznego merge/push. |
| **Budżet Fail-Safe** | Twardy limit iteracji zapobiegający nieskończonym pętlom i chroniący budżet API. |
| **Execution Trace Log** | Pełna ścieżka audytu każdej decyzji — od zgłoszenia po commit. |

---

## Architektura

```
┌─────────────────────────────────────────────────────────────────┐
│                          CLI (fixy)                              │
│  fixy run ./issue.md -targets src/main.py                       │
└──────────────────────────┬──────────────────────────────────────┘
                           │
              ┌────────────▼────────────┐
              │   Parser Markdown       │  → TaskRequest
              │   AST Context Minimizer │  → MinimizedContext[]
              └────────────┬────────────┘
                           │
              ┌────────────▼────────────────────────────┐
              │         ORKIESTRATOR                     │
              │  (Centralny węzeł decyzyjny)            │
              │                                         │
              │  • Planowanie (LLM → OrchestratorEval)  │
              │  • Tryb Klaryfikacji (HITL)              │
              │  • Zatwierdzenie Planu (HITL: Y/N)      │
              │  • Delegacja do sub-agentów              │
              │  • Zarządzanie budżetem                  │
              └────────┬───────────────────────┬────────┘
                       │                       │
          ┌────────────▼───────┐    ┌──────────▼──────────┐
          │    Coder Agent     │    │   Git Manager        │
          │  (generuje kod)    │    │  (branch, diff,      │
          └────────┬───────────┘    │   commit)            │
                   │                └─────────────────────┘
          ┌────────▼───────────┐
          │  OEM (Offline      │
          │  Execution Manager)│
          │  • Zapis na dysk   │
          │  • Black/Prettier  │
          │  • Testy (sandbox) │
          └────────┬───────────┘
                   │
          ┌────────▼───────────┐
          │  Gatekeeper Agent  │
          │  (walidacja kodu)  │
          │  • Faza 1: testy   │
          │  • Faza 2: LLM     │
          └────────────────────┘
```

---

## Pętla rozumowania (Reasoning Loop)

System operuje w hierarchicznej pętli `Orkiestrator → Coder → OEM → Gatekeeper`:

```
1. WEJŚCIE         Użytkownik tworzy plik Markdown z opisem problemu
                   └─▶ Parser → TaskRequest + MinimizedContext[]
                   
2. PLANOWANIE      Orkiestrator analizuje zgłoszenie (LLM)
                   └─▶ OrchestratorEvaluation (is_actionable? execution_plan?)
                   
3. KLARYFIKACJA    Jeśli brak precyzji → pytanie do użytkownika
   (opcjonalne)    └─▶ max 3 rundy, potem Fail-Safe

4. ZATWIERDZENIE   Plan prezentowany w CLI → użytkownik: Y/N
   PLANU (HITL)    └─▶ N = abort, Y = kontynuacja

5. WYKONANIE       Per FileAction (sekwencyjnie):
                   ┌─▶ Coder Agent generuje kod (CodingAgentResult)
                   │   OEM zapisuje + formatuje (Black/Prettier)
                   │   OEM uruchamia testy (sandbox, env={})
                   │   Gatekeeper waliduje (deterministycznie + LLM)
                   │   
                   │   is_approved=True  → następny plik
                   └── is_approved=False → retry z feedbackiem
                       (max task_budget_retries iteracji)

6. FINALIZACJA     Git: commit na branch fixy/task-XXX
                   CLI: diff prezentowany użytkownikowi → Y/N
                   Zapis ExecutionTraceLog na dysk
```

---

## Stos technologiczny

| Komponent | Technologia |
|---|---|
| Język | Python 3.14+ (strict typing) |
| Framework agentowy | Pydantic AI |
| Modele LLM | Gemini (via OpenRouter jako API proxy) |
| Walidacja danych | Pydantic v2 (BaseModel, strict schemas) |
| Formatowanie kodu | Black (Python), Prettier (TS/JS/inne) |
| Zarządzanie zależnościami | `uv` |
| Środowisko | python-dotenv (`.env.agent`) |

---

## Struktura projektu

```
fixy/
├── .ai/
│   ├── agent/
│   │   └── rules.md                    # Reguły architektoniczne i kodowe
│   └── planning/
│       ├── prd.md                       # Dokument Wymagań Produktu
│       ├── parser-plan.md               # Plan: Parser Markdown + AST Minimizer
│       ├── git-offline-manager-plan.md  # Plan: Git Manager + OEM
│       ├── coder-agent-plan.md          # Plan: Sub-agent Kodujący
│       ├── gatekeeper-agent-plan.md     # Plan: Sub-agent Bramkarz
│       └── orchestrator-agent-plan.md   # Plan: Orkiestrator (główny agent)
├── src/
│   ├── models.py                        # Modele Pydantic (DTOs, schematy)
│   ├── exceptions.py                    # Wyjątki biznesowe (planowany)
│   ├── agents/
│   │   ├── orchestrator.py              # OrchestratorService (planowany)
│   │   ├── coder.py                     # CodingAgentService (planowany)
│   │   ├── gatekeeper.py                # GatekeeperService (planowany)
│   │   ├── cli_protocol.py              # CLICallbackProtocol (planowany)
│   │   └── prompts/
│   │       ├── orchestrator_prompts.py  # Prompt systemowy Orkiestratora
│   │       ├── coder_prompts.py         # Prompt systemowy Codera
│   │       └── gatekeeper_prompts.py    # Prompt systemowy Bramkarza
│   ├── services/
│   │   ├── openrouter_service.py        # OpenRouterLLMService (planowany)
│   │   ├── execution.py                 # OfflineExecutionManager (planowany)
│   │   └── git_ops.py                   # GitManager (planowany)
│   └── utils/
│       ├── path_validator.py            # Walidacja ścieżek (path traversal guard)
│       └── plan_validator.py            # Walidacja bezpieczeństwa planu
├── tests/
│   ├── test_coder_agent.py
│   ├── test_gatekeeper_agent.py
│   └── test_orchestrator.py
├── main.py                              # Punkt wejścia
├── task-template.md                     # Szablon zgłoszenia zadania
├── .env.agent                           # Konfiguracja środowiskowa (nie w repo)
└── pyproject.toml
```

---

## Instalacja

### Wymagania

- Python ≥ 3.14
- `uv` (menedżer pakietów)
- Git
- Klucz API OpenRouter (z dostępem do modeli Gemini)

### Kroki

```bash
# Sklonuj repozytorium
git clone <repo-url>
cd fixy

# Zainstaluj zależności
uv sync

# Skonfiguruj klucz API
cp .env.agent.example .env.agent
# Edytuj .env.agent i dodaj OPENROUTER_API_KEY=...
```

---

## Konfiguracja

Cała konfiguracja środowiskowa ładowana jest z pliku **`.env.agent`** (nigdy z globalnych zmiennych systemowych):

```env
OPENROUTER_API_KEY=sk-or-...
```

Konfiguracja parametrów LLM i wykonawczych odbywa się przez modele Pydantic:

| Model | Parametr | Domyślnie | Opis |
|---|---|---|---|
| `LLMConfig` | `default_model` | `google/gemini-2.5-pro` | Bazowy model LLM |
| `LLMConfig` | `temperature` | `0.2` | Niska temperatura = mniej halucynacji |
| `LLMConfig` | `max_tokens` | `4096` | Limit tokenów odpowiedzi |
| `LLMConfig` | `task_budget_retries` | `3` | Max iteracji Coder→Gatekeeper per plik |
| `ExecutionConfig` | `subprocess_timeout_seconds` | `20.0` | Kill-switch dla subprocess |
| `ExecutionConfig` | `http_max_retries` | `3` | Retry sieciowe (niezależne od budżetu) |
| `OrchestratorConfig` | `planning_model` | `google/gemini-2.5-pro` | Model do planowania |
| `OrchestratorConfig` | `gatekeeper_model` | `google/gemini-2.0-flash` | Tańszy model do review |
| `OrchestratorConfig` | `max_clarification_rounds` | `3` | Limit rund klaryfikacyjnych |

---

## Użycie

```bash
# Podstawowe wywołanie z plikiem zgłoszenia
fixy run ./issue.md

# Z jawnym wskazaniem plików docelowych
fixy run ./issue.md -targets src/services/api.py src/models.py
```

### Przepływ interakcji

```
$ fixy run ./issue.md -targets src/utils/math.py

📋 Parsowanie zgłoszenia... OK
🔍 Minimalizacja kontekstu AST... 1 plik (320 → 45 linii)

🤖 Orkiestrator analizuje problem...
✅ Plan gotowy:
  1. [MODIFY] src/utils/math.py
     └── Dodaj obsługę podatku VAT w funkcji calculate_total()

Zaakceptować plan? (Y/N): Y

⚙️  Coder Agent: generowanie kodu (próba 1/3)...
🎨 Formatowanie: black src/utils/math.py... OK
🧪 Testy: pytest tests/test_math.py... OK (exit_code=0)
🔒 Gatekeeper: Faza 1 (deterministyczna)... PASS
🔒 Gatekeeper: Faza 2 (LLM review)... APPROVED ✅

📝 Git: commit na branch fixy/task-001
── diff ──────────────────────────────
  def calculate_total(items):
-     return sum(item.price for item in items)
+     subtotal = sum(item.price for item in items)
+     return subtotal * 1.23  # VAT 23%
──────────────────────────────────────

Zatwierdzić commit? (Y/N): Y

✅ Zadanie zakończone! Branch: fixy/task-001
📊 Execution Trace Log zapisany: execution-trace-20260331-221500.json
```

---

## Format zgłoszenia zadania

Zgłoszenia muszą być plikami Markdown zgodnym z szablonem [`task-template.md`](task-template.md):

```markdown
# Zgłoszenie zadania — fixy

## Definicja problemu (*)

<!-- WYMAGANE: Opisz precyzyjnie zaobserwowany defekt. -->
<!-- Uwzględnij: co się dzieje, gdzie (ścieżki plików), kiedy (warunki reprodukcji). -->

Funkcja `calculate_total()` w `src/utils/math.py` nie uwzględnia podatku VAT.
Zwraca sumę netto zamiast brutto.

## Proponowane rozwiązanie

<!-- OPCJONALNE: Twoja sugestia co do kierunku naprawy. -->

Dodać mnożnik `* 1.23` (23% VAT) do wyniku funkcji.

## Oczekiwany rezultat (*)

<!-- WYMAGANE: Oczekiwany stan po naprawie. -->

- Funkcja `calculate_total()` zwraca kwotę z VAT
- Test `test_calculate_total` w `tests/test_math.py` przechodzi
```

| Sekcja | Wymagana | Mapowanie |
|---|---|---|
| `## Definicja problemu (*)` | ✅ Tak | → `TaskRequest.problem_definition` |
| `## Proponowane rozwiązanie` | ❌ Nie | → `TaskRequest.proposed_solution` |
| `## Oczekiwany rezultat (*)` | ✅ Tak | → `TaskRequest.expected_results` |

---

## Model bezpieczeństwa

### Izolacja kluczy API

```
┌──────────────────────────────────────────────────┐
│ Orkiestrator (Python runtime)                    │
│  ├── OpenRouterLLMService                        │
│  │    └── OPENROUTER_API_KEY (z .env.agent)      │ ← Klucz TYLKO tutaj
│  ├── CodingAgentService (brak dostępu)           │
│  ├── GatekeeperService  (brak dostępu)           │
│  └── OEM                                         │
│       └── env = {} (czysty sandbox)              │ ← Brak kluczy
└──────────────────────────────────────────────────┘
```

### Zabezpieczenia

| Zabezpieczenie | Opis |
|---|---|
| **Offline sandbox** | Testy uruchamiane z `env = {}` — brak dostępu do zmiennych systemowych |
| **Path traversal guard** | Walidacja ścieżek plików (`Path.resolve()`) — obrona przed `../../etc/passwd` |
| **Blacklista ścieżek** | Zakaz modyfikacji `.env`, `.env.agent`, `.git/`, `node_modules/` |
| **Shell injection guard** | Wszystkie subprocess z `shell=False` — brak wstrzykiwania komend |
| **Prompt injection defense** | Strict schema (Pydantic AI) ogranicza wyjście LLM do zdefiniowanych pól |
| **Anty-env-leak prompt** | Prompt Codera zabrania generowania kodu odczytującego `os.environ` |
| **Dirty Working Tree Guard** | Git Manager odmawia startu z niezacommitowanymi zmianami |
| **Zakaz merge/push** | Agent nie może mergować do `main` ani pushować do remote |

---

## Budżet i Fail-Safe

System implementuje **ścisłą separację budżetów**, chroniącą przed nieskończonymi pętlami i nadmiernym zużyciem tokenów API:

```
┌───────────────────────────────────────────────────────┐
│ task_budget_retries = 3  (per FileAction)              │
│ Pętla biznesowa Coder→Gatekeeper.                     │
│                                                       │
│ Konsumowane WYŁĄCZNIE przez:                          │
│ • GatekeeperReview.is_approved == False                │
│ • pydantic.ValidationError (halucynacja formatu)      │
│ • ValueError (niezgodność ścieżki pliku)              │
│                                                       │
│ NIE konsumowane przez:                                │
│ • HTTP timeouts / 429 (→ http_max_retries)            │
│ • OEM subprocess timeouts (→ kill-switch 20s)         │
├───────────────────────────────────────────────────────┤
│ max_clarification_rounds = 3  (Orkiestrator)          │
│ Limit rund klaryfikacyjnych z użytkownikiem.           │
├───────────────────────────────────────────────────────┤
│ http_max_retries = 3  (OpenRouterLLMService)          │
│ Retry sieciowe — niezależne od budżetu biznesowego.   │
├───────────────────────────────────────────────────────┤
│ subprocess_timeout = 20s  (OEM)                       │
│ Kill-switch per subprocess — niezależny.               │
└───────────────────────────────────────────────────────┘
```

**Strategia retry przy `ValidationError`**: Każdy `ValidationError` (zarówno z Codera jak i Bramkarza) konsumuje jedną iterację `task_budget_retries` i restartuje **pełny** cykl Coder→OEM→Gatekeeper.

Po wyczerpaniu budżetu:
- Status: `FAIL_SAFE_TRIGGERED`
- Branch zostaje **zachowany** (nie kasowany) do ręcznego wglądu
- `ExecutionTraceLog` zapisywany na dysk z pełną historią

---

## Modele danych (Pydantic)

Wszystkie modele zdefiniowane w [`src/models.py`](src/models.py):

### Konfiguracja

| Model | Opis |
|---|---|
| `LLMConfig` | Parametry modelu LLM: model, temperatura, tokeny, budżet retry |
| `ExecutionConfig` | Parametry OEM: timeout subprocess, ścieżka `.env.agent`, formattery |

### Wejście / Wyjście

| Model | Producent | Konsument |
|---|---|---|
| `TaskRequest` | Parser Markdown | Orkiestrator, Coder, Gatekeeper |
| `MinimizedContext` | AST Context Minimizer | Orkiestrator → Coder |
| `OrchestratorEvaluation` | Orkiestrator (LLM) | CLI (prezentacja planu) |
| `FileAction` / `ActionType` | Orkiestrator | Coder, Gatekeeper |
| `CodingAgentResult` | Coder Agent (LLM) | OEM, Gatekeeper |
| `GatekeeperReview` | Gatekeeper Agent | Orkiestrator (decyzja retry/approve) |
| `CommandExecutionResult` | OEM (subprocess) | Gatekeeper (walidacja deterministyczna) |
| `WriteAndFormatResult` | OEM (write_and_format) | Orkiestrator → Gatekeeper |

### Audyt

| Model | Opis |
|---|---|
| `ExecutionTraceLog` | Pełny trace przebiegu zadania (retry, status, zdarzenia) |
| `ExecutionTraceLogStatus` | Enum: PENDING → EXECUTING → SUCCESS / FAIL_SAFE_TRIGGERED |

---

## Planowane wsparcie platform

MVP wspiera repozytoria bazujące na:

| Język | Formatter | Status |
|---|---|---|
| Python | Black | ✅ MVP |
| TypeScript / JavaScript | Prettier | ✅ MVP |
| Go | (planowany) | ✅ MVP |

---

## Licencja

*Do ustalenia*

---

## Status projektu

🚧 **W fazie planowania** — architektura i modele danych zdefiniowane, implementacja w toku.
