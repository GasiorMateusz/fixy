# Dokument wymagań produktu (PRD) - fixy

## 1. Przegląd produktu
Produkt "fixy" to system oparty na agentach AI wyposażony w pętlę rozumowania (Reasoning Loop), składający się z wyspecjalizowanych sub-agentów zoptymalizowanych do rozwiązywania prostych zadań programistycznych oraz naprawy drobnych błędów. Projekt wdrażany jest jako narzędzie CLI zbudowane w języku Python. Narzędzie priorytetyzuje możliwie najniższy stopień halucynacji dzięki ścisłemu ograniczaniu kontekstu udostępnianego modelom, środowisku działającemu w trybie offline i zintegrowanemu procesowi "Human-in-the-loop". Rozwiązanie minimalizuje zakres i czas pracy programisty - od zgłoszenia defektu plikiem Markdown do otrzymania bezpiecznie sformatowanego, przetestowanego (w izolacji) kodu umieszczonego na nowym branchu w repozytorium Git.

## 2. Problem użytkownika
Programiści często marnują cenny czas na ręczną lokalizację drobnych błędów, kompilowanie środowisk usterkowych i przygotowywanie do nich kontekstu, by w ogóle móc wspomóc się współczesnymi modelami AI. Głównymi bolączkami programistów w użyciu obecnych narzędzi są: brak ustrukturyzowanej formy wprowadzania domeny problemu, halucynacje modeli LLM tworzące niepowiązane, inwazyjne lub formatowo błędne zmiany w reszcie komponentów kodu, oraz konieczność samodzielnego manualnego testowania po ich akcjach. Użytkownicy potrzebują zaufanego, autonomicznego (ale w pełni weryfikowalnego) asystenta. Asystent ten powinien skutecznie rozwiązywać konkretne i drobne problemy w sposób bezzinwazyjny dla niepowiązanego kodu (praca na gałęziach Git i środowiskowy izolacjonizm) i wymagać od programisty interakcji jedynie jako osoby zatwierdzającej precyzyjny plan i gotowy rezultat na samej końcówce.

## 3. Wymagania funkcjonalne
- Rejestracja zgłoszeń: Zgłoszenia zadań (definicja problemu, proponowane rozwiązanie, i oczekiwane rezultaty) przyjmowane są jako ustrukturyzowane informacje sformatowane stricte przez pliki Markdown na wejściu aplikacji.
- Architektura CLI: Narzędzie obsługiwane z poziomu terminala, zbudowane wokół frameworku Python, zapewniające szybkie operacje i natywne możliwości dla nadpisywania promptów z wnętrza aplikacji.
- Orkiestracja zadań: Główny Agent (Orkiestrator) zarządza logiką planowania operacji po analizie wejścia i deleguje rozłożenie pracy na wyspecjalizowane sub-modele LLM, adaptując ich wybór pod skomplikowanie samego etapu pętli.
- Minimalizacja kontekstu: System drastycznie ogranicza wielkość kontekstu pobieraną z projektu (np. przy pomocy analiz i parsowania drzew AST), dla redukcji szumu i halucynacji modeli.
- Tryb Klaryfikacji: W razie braku możliwości zbudowania solidnego planu na podstawie pliku wejściowego, wykonana zostanie przerwa i rzutowanie żądania o doprecyzowanie dla użytkownika.
- Weryfikacja planu przed wykonaniem (Human-in-the-loop): Wymóg akceptacji kroków rozwiązywania od człowieka (decyzja Y/N) zanim środki API zaczną służyć do fizycznego wprowadzania kodu i jego wnikliwej procedury.
- Środowisko Offline: Gwarancja kompilowania oraz testowania nowego kodu używając dedykowanych dokumentacji repozytorium tylko i wyłącznie w separowanym, offline środowisku i załadowanego wyłącznie poprzez narzucony na to `.env.agent`. Brak możliwości wycieku na zewnątrz na etapie weryfikacji.
- Walidacja Bramkarza: Różny od kodującego sub-agent (Bramkarz) rygorystycznie przeprowadzający bezwzględny audyt z generowanym logiem poprawności testów.
- Audyt i Raportowanie decyzyjne: Tworzenie szczegółowego zapisu z operacji (Execution Trace Log), wypluwającego ślad całego procesowania deweloperskiego w systemie.
- Formatter Kodu: Wymuszenie pomiędzy zakresem asystenta kodującego sprzężenie gotowego pliku przez narzędzia dla języka w obrębie danego projektu na zewnątrz skryptu modelu (np. Prettier, Black), stabilizując to jak wyglądają edycje.
- Kontrola Wydatków Pętli: Funkcja Fail-safe, tzn. wdrożony, twardy "budżet zadania" określający maksymalną liczbę iteracyjnej pętli. Np: duża pula prób dla dopieszczania znaków i bardzo rygorystyczna, zminimalizowana ilość powrotów ze zrujnowania planowanych działań wymuszająca zatrzymanie operacji by oszczędzić użytkownikowi środki z API podpiętego LLMa.
- Zarządzanie Git: Przeprowadzanie modyfikacji, komitowania oraz generowanych na wyjściu poprawionych logów i różnic do zweryfikowania przez wyłącznie nowy branch narzędzia GIT, z permanentnym zablokowaniem systemu przed automatycznymi połączeniami do głównego ujęcia brancha z głównej gałęzi lokalnej lub głównej chmury. Modyfikacje wolno robić na istniejących strukturach projektowych lub po potwierdzeniu powoływać na zadane potrzeby nowy czysty plik projektowy.

## 4. Granice produktu
- Zakres Wspieranych Platform: MVP zapewnia funkcjonalne zintegrowanie na tylko dla repozytoriów bazujących o kod połączony technologii TypeScript, GO, lub język Python.
- Brak Metryk Automatyzacji i Benchmarków Skuteczności: Ustalone dokładne numeryczne targety, wartości wskaźnika procentowego przejść rygorystycznych oraz liczbowe progi oceniające bezawaryjność na środowisku są w oparciu o decyzyjną strategię pominięte twardo z obecnej iteracji tworzenia PRD.
- Brak autonomicznego merge'owania: Agent pod żadnym pozorem nie potrafi dokonywać wepchnięcia logów bez ręcznego review i zmergeowania kodu gotowego z główną strukturą gałęzi repozotoryjnej.
- Brak Long-Term Memory (Zasada Plugin-Ready): Koncepcja posiadania stałej bazy pamięciowej wektorowej systemu RAG dla repozytoriów została przygotowana, tak aby uwzględnić otwartość architektury przed aktualizacjami, ale sama implementacja, generowanie embeddingów itd jest ściśle wycięta fizycznie z obszaru roboczego aplikacji CLI tworzącej MVP.

## 5. Historyjki użytkowników

- **US-001**
  - **Tytuł:** Deklaratywne wprowadzanie założeń błędu (Zgłoszenie Wejściowe)
  - **Opis:** Jako deweloper chcę uzupełnić krótki plik `.md` o ustrukturyzowanej formie by zgłosić zadanie (problem, ścieżka naprawy, oczekiwany rezultat) uruchamiając go w CLI bez ręcznego wprowadzania poleceń odnośnie wytycznych, aby zaoszczędzić i skrócić czas konfiguracji środowiskowej.
  - **Kryteria akceptacji:** 
    - Narzędzie rozpoznaje i poprawnie czyta zawartość składni wprowadzanych w strukturach wejścia plików zgodnych jako format markdown.
    - Orkiestrator odbiera zapisaną składnie.

- **US-002**
  - **Tytuł:** Interaktyczna klaryfikacja na braku precyzji w wymaganiach wejściowych
  - **Opis:** Jako użytkownik żądam, by aplikacja nie przystąpiła w ciemno i w halucynacji do wykonywania pustej lub domyślej iteracji nad kodem i prosiła o szczegóły, jeżeli plik deweloperski zawiera niepoprawne lub niewystarczające zapisy.
  - **Kryteria akceptacji:**
    - Jeżeli dane z Markdown uniemożliwiają przygotowanie rzetelnego planu Orkiestratorowi, aplikacja pauzuje logikę działań agentów.
    - Konsola na ekranie oczekuje zwrotnego doprecyzowania wpisując precyzyjny monit wprost użytkownikowi do pętli do ustosunkowania i nadpisania luk braku danych planowych za nim przejdzie krok do API modeli.

- **US-003**
  - **Tytuł:** Akceptacja procesu na architekturze Human-in-The-Loop
  - **Opis:** Jako użytkownik po zaplanowaniu przez Orkiestratora wymagam opcji akceptacji, odrzucania pliku lub poddawania obiekcji zanim budżet zostanie wyeskalowany na agenty programistyczne, by na 100 procent zgadzać się i ocenić proponowane do edycji oraz do ewentualnego tworzenia nowe ścieżki plików projektowych.
  - **Kryteria akceptacji:**
    - Orkiestrator oddaje blok planów prosto do wglądy w terminalu CLI.
    - System z zawieszeniem asynchronicznym pozwala mi manualnie interaktywnie zdecydować co należy robić, kontynuować (Y) czy definitywnie zamykać system w odesłaniu zaniechania działań (N).

- **US-004**
  - **Tytuł:** Bezpieczne wykonywanie logiki i brak nadpisów środowiskowych (Offline)
  - **Opis:** Jako użytkownik nie wymagam integracji na repo i obawiam się o zepsute lokalne testy i zależności więc praca musi odbyć za hermetyczną powłoką, w odizolowanym i autonomicznym środowisku testowym wspierającym sprawdzanie poleceń po kompilatorach wyłowionych przez agentów z dokumentu offline.
  - **Kryteria akceptacji:**
    - Testy przechodzą przy użyciu własności środowiska tylko z dostosowanym plikiem konfiguracji pobranym offline z `.env.agent`.
    - Moduły działającego środowiska odpalające build / npm / test, nie mają bezpośredniego dostępu wycieków ani interakcji otoczenia serwerowego ponad swoje odgraniczenia.

- **US-005**
  - **Tytuł:** Izolowana praca kontrolera oraz estetyka logiki dla linterów
  - **Opis:** Jako programista chcę mieć zagwarantowane że w plikach zmiana została poprawnie skontrolowana przez Bramkarza pod nadzorem estetycznym po poprawkach sub-agenta po to, abym nie musiał czytać kodu zdezorganizowanego podczas oceny review.
  - **Kryteria akceptacji:**
    - W CLI uruchamia się bez błędów podłączony we fresh-loop Prettier i Black.
    - Brak odrzuceń wizualnie generowanego ułożenia pętlą dla agenta Bramkarza po poprawnie formatowanym narzuceniu na zapisie na fizycznych i testowych plikach po interakcji skryptu do agenta w kodzie.

- **US-006**
  - **Tytuł:** Przydział wirtualny pętli naprawiających koszty API (Retries Limitation)
  - **Opis:** Jako manager konta dewelopera przy zużyciu kredytów w modelu z API pragnę aby oprogramowanie dawało więcej limitu budżetowej na retry dla małych przejęzyczeń kodu, i odrzucało lub nie zżerało pętli tysiącami iteracji w failu uniemożliwiającym rozwiązanie z usterkami by chronić tokeny moich platform podczas awarii modeli kodujących.
  - **Kryteria akceptacji:**
    - Log pętli po ponowieniu nie weryfikuje nadzwyczaj limitowanych prób z błędami wyżej niż wpisane twardo przez dewelopera ilości (przypisanie max np 2 lub 3 globalne rearanżacje i restrykcje pod limit). 
    - Zatrzymanie asystowania operacji (Fail-Safe), błąd w terminalu oraz zakończenie z odrzuconym taskiem ratujące dalsze iteracje testów w pętli do LLMa po wykorzystaniu pełnej pojemności dla wskazanego budżetu zadania.

- **US-007**
  - **Tytuł:** Transparentny przegląd historii wyjściowej w Git i Log zamykający
  - **Opis:** Jako odbiorca końcowy muszę zobaczyć pełny zapis "ciągu myślowego" systemu i opcję diff zatwierdzenia na bezpieczną gałąź przed wyjściem na main i czystym i zręcznym podsumowaniem na finisz przed ewentualną modyfikacją.
  - **Kryteria akceptacji:**
    - Generuje plik wypluty podsumowujący operacyjno-decyzyjny (Execution Trace Log).
    - Zmiana wypisuje wizualizacje poleceń modyfikacji pod zatwierdzenie.
    - Po zatwierdzeniu kod ląduje stworzony z kompletnym statusem commita na samodzielnym branchu na podstawie zmian tylko i wyłącznie bez modyfikacji kodu nie uwzględnionego w zadaniach per zadanie z markdownu.

- **US-008**
  - **Tytuł:** Bezpieczne przechowywanie logowań autoryzacji do modeli LLM
  - **Opis:** Jako administrator dbający o zabezpieczenia wymagane do działania platformy lokalnej wymagam ścisłej weryfikacji tożsamości kluczy modelu przez agenta do API (np OPENAI_API_KEY) z poszanowaniem zabezpieczeń przed odczytem środowiskowych kluczy globalnych czy udostępnianiem poza bezpieczny zadeklarowany obszar uwierzytelnień, w sposób ukryty nie wpływający na generowany kod i udostępnione pule komend.
  - **Kryteria akceptacji:**
    - Agent odmawia wstrzymując autoryzację procesów planowania i nie startuje pętli modelu a jedynie wyrzuca wyjątek informacyjny w CLI wymuszający poprawne poświadczenia bez posiadania autorytetu dla logowania.
    - System zaczerpuje zmienne dostępowe ukryte w `.env.agent` i odmawia wejścia procesom kompilatora lub skryptom lokalnym czy testom z odizolowania testowanego kodu wglądu lub modyfikacji czy odczytu do globalnej przestrzeni kluczy dla tych zmiennych. System chroni je na rzecz działania zapytań tylko agentowych z modułu operacyjnego połączeń Pythona w Orkiestratorze.

## 6. Metryki sukcesu
- Poprawność z Wymogami Narzędzi Kontrolnych: Stałe dostarczanie na Branch w stu procentach formata z Black lub Prettier dla plików.
- Ślepe Zapobieganie Nieskończonym Awariom Pętli: Praca zabezpieczeń twardej struktury budżetu zadaniowego (Task Budget) z gwarancją niezawodności awaryjnego odcinania przed upływem kredytów (Fail-Safe), działającą za każdym uniemożliwionym scenariuszem awarii kompilacji i obron na modelu Bramkarza w testowaniu.
