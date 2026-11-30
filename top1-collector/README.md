# Kolektor TOP1 — wersja do prób

Program odbiera bieżący stan RaceFacer, przechowuje sesje i okrążenia w lokalnej bazie SQLite oraz odbiera polecenia administratora przez Supabase. Dashboard i automatyczny model są w osobnych folderach. Pełną instrukcję zawiera `10-instrukcja-wdrozenia.md`.

## Instalacja lokalna na Windows

Otwórz PowerShell w katalogu projektu i wykonaj:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Biblioteka `python-socketio` zapewnia aktualizacje live. Gdy nie jest dostępna, program korzysta z okresowego odczytu HTTP. Dłuższe przerwy między odczytami mogą prowadzić do luk, które są oznaczane w bazie.

## Próba lokalna

Otwórz dwa okna PowerShell w katalogu projektu. W pierwszym uruchom serwis:

```powershell
.\.venv\Scripts\python.exe -m top1_collector --db .\data\top1.sqlite run
```

W drugim rozpocznij zapis przed sesją, podając własny unikalny identyfikator zawodów:

```powershell
.\.venv\Scripts\python.exe -m top1_collector --db .\data\top1.sqlite start test-runda-01
.\.venv\Scripts\python.exe -m top1_collector --db .\data\top1.sqlite status
```

Po zakończeniu zawodów:

```powershell
.\.venv\Scripts\python.exe -m top1_collector --db .\data\top1.sqlite stop
```

Następnie zakończ serwis kombinacją Ctrl+C. Jeśli zakończysz serwis przed poleceniem `stop`, stan zapisu pozostanie w bazie i zostanie wznowiony po jego ponownym uruchomieniu. Zamknięcie pierwszego okna nie oznacza zakończenia zawodów. Utrzymuj komputer włączony i nieusypiany w czasie rejestracji.

Odczyt z bazy obejmuje tabele `events`, `sessions`, `runs`, `laps`, `observations` i `anomalies`. Czasy są przechowywane w milisekundach. `before_start` oznacza okrążenia sprzed pierwszej obserwacji, `missing` lukę, `observed` czas zapisany, a `kart_uncertain` czas o niepewnym przypisaniu do gokarta. Oryginalne komunikaty mogą zawierać nazwy kierowców, więc baza powinna pozostać prywatna.

## Testy

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Testy korzystają z tymczasowych baz oraz symulowanych komunikatów i usług. Wymagają osobnego sprawdzenia podczas rzeczywistych przejazdów.

## Połączenie z Supabase

Przygotowana migracja `supabase/schema.sql` definiuje tabele, odczyt poleceń i funkcje do ich potwierdzania oraz publikowania stanu. Nie została jeszcze uruchomiona na rzeczywistym PostgreSQL ani zweryfikowana na koncie Supabase. Nie tworzy kont, mapowania kolektora ani mechanizmu wysyłania poleceń z panelu administratora.

Zalecana konfiguracja to `TOP1_SUPABASE_URL`, `TOP1_SUPABASE_API_KEY`, `TOP1_INSTALLATION_ID`, `TOP1_AUTH_EMAIL` i `TOP1_AUTH_PASSWORD`. Kolektor loguje się na konto Supabase i odświeża token w pamięci. Opcjonalnie obsługiwany jest starszy statyczny `TOP1_COLLECTOR_TOKEN`. Sekrety przekazuj poza repozytorium; RLS i odświeżanie wymagają sprawdzenia na rzeczywistym koncie.

## Ograniczenia tej wersji

- HTTP i dołączenie do kanału Socket.IO TOP1 zostały sprawdzone na zakończonej sesji. Zapis dwóch kolejnych aktywnych sesji i porównanie wszystkich czasów ze źródłem pozostają do wykonania.
- Przy podejrzanym resecie licznika kolektor zachowuje komunikaty źródła i zgłasza anomalię. Nowa sekwencja z tym samym numerem przejazdu wymaga ręcznego rozstrzygnięcia lub przyszłego mechanizmu segmentów. Czasy nie mogą zostać automatycznie przypisane z pełną pewnością.
- Wykrywanie zmiany sesji korzysta z nazwy i identyfikatorów przejazdów, a granice bez potwierdzenia są oznaczane jako niepewne. Weryfikacja realnych komunikatów i mechanizm korekty tych granic pozostają do wdrożenia.
- Migracja Supabase, kanał poleceń administratora, automatyczne uruchamianie Windows i tworzenie kopii bazy wymagają sprawdzenia w środowisku docelowym. Przy konflikcie rewizji zachowaj bazę i kolejkę oraz uzgodnij ją z chmurą przed ręcznym usunięciem blokady.
