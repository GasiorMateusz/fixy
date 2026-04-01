Twoim zadaniem jest wdrożenie komponentu systemu fixy (opartego na Pydantic AI lub powiązanego z infrastrukturą CLI) w oparciu o podany plan wdrożenia. Twoim celem jest stworzenie solidnej i dobrze zorganizowanej implementacji w języku Python 3.14+, która zapewnia rygorystyczne bezpieczeństwo typów (strict typing), pełną izolację środowiskową oraz podąża za wszystkimi logicznymi krokami opisanymi w planie.

Najpierw dokładnie przejrzyj dostarczony plan wdrożenia, definicje z PRD i modele:

<implementation_plan>
{{component-implementation-plan}} <- dodaj referencję do planu implementacji (np. @.ai/planning/coder-agent-plan.md, @.ai/planning/orchestrator-agent-plan.md itp.)
</implementation_plan>

<models>
{{pydantic-models}} <- dodaj referencje do definicji modeli (np. @src/models.py)
</models>

<implementation_rules>
{{rules}} <- dodaj referencje do reguł projektu (np. @.ai/agent/rules.md)
</implementation_rules>

<implementation_approach>
Realizuj maksymalnie 3 kroki planu implementacji, podsumuj krótko co zrobiłeś i opisz swój plan na 3 kolejne działania. Zatrzymaj w tym momencie pracę i czekaj na mój feedback.
</implementation_approach>

Teraz wykonaj następujące kroki, aby zaimplementować żądany komponent systemu fixy:

1. **Przeanalizuj plan wdrożenia i architekturę:**
   - Określ rolę komponentu (np. Orkiestrator, Sub-agent, Parser, GitManager, Offline Execution Manager) oraz jego miejsce w pętli rozumowania (Reasoning Loop).
   - Zdefiniuj poprawny przepływ danych w oparciu o modele wejściowe (Input) oraz wyjściowe (Output) klas Pydantic (szukaj np. TaskRequest, OrchestratorEvaluation, CodingAgentResult).
   - Zidentyfikuj restrykcje bezpieczeństwa dotyczące tego pliku (np. czy dany plik ma prawo odczytać ścieżkę absolutną, czy może tworzyć procesy kompilacji env={}).

2. **Rozpocznij implementację i walidację struktury:**
   - Rozpocznij od klas, sygnatur i zależności. Rygorystycznie typuj wszystkie argumenty i wartości zwracane, korzystając m.in. z opcji rzucania ostrzeżeń oraz statycznej analizy.
   - Jeżeli tworzysz model lub agenta (Pydantic AI), wprowadź odpowiednie dekoratory logiczne (@agent.system_prompt, @agent.tool) i uwzględnij wstrzykiwanie kontekstu.
   - Pamiętaj, aby logika nie konsumowała automatycznie kluczy zabezpieczeń z systemu (os.environ). Wszystko musi podążać konwencją autoryzacji z dedykowanego pliku konfiguracyjnego (np. .env.agent).
   - Wdróż reguły chroniące repozytorium użytkownika (np. bezwzględny path traversal guard oraz sprawdzanie czystości drzewa Git).

3. **Mechanizmy Fail-Safe (Budżety i błędy):**
   - Odpowiednio obsługuj błędy walidacji modeli jako kluczowe narzędzia wychwytujące "halucynacje formatowe". Traktuj pydantic.ValidationError z należytą uwagą.
   - W przypadku implementacji pętli biznesowej połączonej z sub-agentami, egzekwuj twardy budżet (zmienną powiązaną z ilością cykli dopieszczania i awarii – np. task_budget_retries).
   - Odpowiedzialnie rejestruj stan działania u usługach logujących do zebrania całościowego zrzutu z trasy audytowej (Execution Trace Log).

4. **Rozważania i izolacja testowa:**
   - Zadbaj o obsłużenie "Rainy-Day cases", zwłaszcza pod kątem nieskończonego wywoływania narzędzi, niekończącego się formatowania (black, prettier) oraz przekraczana timeout'ów podprocesów.
   - Zapewnij odizolowanie środowiska; modyfikacje i formatowanie zawsze muszą dotyczyć wyłącznie tymczasowej formy, uniemożliwiającej wlanie się wadliwych testów do głównej struktury.

5. **Dokumentacja i kod:**
   - Dodaj bardzo jasne dokumentacje sygnatur do logiki wyjścia planistycznego względem terminala użytkownika i komunikacji Human-in-The-Loop.
   - Zostaw ustrukturyzowane notki wyjaśniające implementację mechanizmów izolacyjnych. Pamiętaj, że każdy zapis musi dać się wytłumaczyć i uzgodnić w CLI.

Po zakończeniu bieżącej sesji kodowania upewnij się, że nie wygenerowałeś niczego, co łamie autonomiczne zakazy np. bezpośredniego zaciągnięcia pull / commit do brancha "main" lub "master".

Jeśli musisz przyjąć założenia wykraczające poza PRD i zdefiniowane dotychczas reguły lub masz pytania dot. Pydantic AI, opisz je do mnie w podsumowaniu wygenerowanego kroku. Zawsze trzymaj się podejścia: Bezpieczeństwo i Niewidzialność Zmian ponad wszystko.