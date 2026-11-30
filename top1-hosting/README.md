# Uruchamianie kolektora i kopie SQLite w Windows

Ten katalog uzupełnia projekt `top1-collector`. Zawiera narzędzie do spójnej kopii bazy, skrypt uruchamiający kolektor oraz narzędzie do zarządzania jego zadaniem w Harmonogramie zadań. Przygotowanie plików nie utworzyło zadania ani kont w usługach chmurowych.

## Przygotowanie katalogów

Rozpakuj `top1-collector` i `top1-hosting` w wybranym miejscu na komputerze. Postępuj zgodnie z instrukcją instalacji Pythona i zależności w `top1-collector/README.md`. W poniższych przykładach użyj własnych ścieżek bezwzględnych. Utwórz katalog na bazę i log poza repozytorium oraz katalog kopii na osobnym nośniku. Dane i nazwy kierowców w SQLite powinny pozostać prywatne.

Zmienne poniżej są przykładem do wprowadzenia we własnej sesji PowerShell. Zastąp je istniejącymi ścieżkami:

```powershell
$CollectorDir = 'C:\Karting\top1-collector'
$HostingDir = 'C:\Karting\top1-hosting'
$PythonExe = 'C:\Karting\top1-collector\.venv\Scripts\python.exe'
$Database = 'C:\Karting-dane\top1.sqlite'
$Log = 'C:\Karting-dane\collector.log'
```

## Ręczne uruchomienie

Skrypt uruchamia kolektor z właściwego katalogu i dopisuje jego komunikaty do pliku logu:

```powershell
& "$HostingDir\run-collector.ps1" -PythonPath $PythonExe `
  -CollectorDirectory $CollectorDir -DatabasePath $Database -LogPath $Log
```

Pozostaw okno uruchomione. Polecenia startu, stopu i statusu z instrukcji kolektora muszą wskazywać tę samą ścieżkę `$Database`. Zatrzymanie procesu serwisu nie oznacza zakończenia zawodów. Po ponownym uruchomieniu odtwarzany jest zapisany stan zawodów.

## Harmonogram zadań

Poniższy podgląd sprawdza parametry i pokazuje operację. Nie tworzy zadania:

```powershell
& "$HostingDir\manage-task.ps1" -Action Register -WhatIf `
  -PythonPath $PythonExe -CollectorDirectory $CollectorDir `
  -DatabasePath $Database -LogPath $Log
```

Usuń `-WhatIf`, aby utworzyć zadanie dla aktualnie zalogowanego użytkownika. Skrypt nie nadpisuje zadania o tej samej nazwie. Domyślna nazwa to `TOP1-Kolektor`, a opcjonalny parametr `-TaskName` pozwala wybrać inną nazwę.

```powershell
& "$HostingDir\manage-task.ps1" -Action Status
```

Zadanie uruchamia się po zalogowaniu użytkownika i dopuszcza jedną instancję. Po błędzie Harmonogram podejmuje maksymalnie trzy ponowne próby w odstępach minutowych. Zezwala na pracę na baterii. Podczas zawodów komputer musi pozostać włączony, zalogowany, połączony z siecią i nieusypiany. Ustawienia zasilania nie są zmieniane przez skrypt.

Aby usunąć zadanie z Harmonogramu, użyj `-Action Unregister`. Można najpierw dodać `-WhatIf`. Usunięcie zadania nie usuwa SQLite ani plików projektu. Nazwę zadania należy sprawdzić przed usunięciem.

Zadanie używa programu PowerShell, z którego uruchomiono rejestrację. Lokalna polityka wykonywania skryptów musi pozwalać uruchomić obie dostarczone lokalne instrukcje `.ps1`. Uprawnienia użytkownika do Harmonogramu, folderu bazy i logu mogą się różnić między komputerami. Log jest dopisywany, dlatego trzeba monitorować jego rozmiar.

## Bezpieczna kopia i weryfikacja

Kopia używa SQLite Online Backup API, więc uwzględnia zatwierdzone dane znajdujące się w WAL podczas pracy kolektora. Powstaje nowy plik w istniejącym katalogu i uruchamiane jest `PRAGMA integrity_check`. Narzędzie nie zastępuje istniejącego pliku. Wybierz unikalną nazwę kopii:

```powershell
& $PythonExe "$HostingDir\backup_sqlite.py" `
  --source $Database --output 'E:\Kopie-karting\top1-2026-11-30.sqlite'
```

Do odtworzenia próbnego otwórz kopię w osobnym katalogu i porównaj sesje, przejazdy oraz okrążenia ze źródłem. Przed ewentualnym użyciem kopii jako bazy roboczej zatrzymaj kolektor, zachowaj dotychczasową bazę wraz z plikami `-wal` i `-shm` oraz zweryfikuj ścieżkę. Samo sprawdzenie integralności nie porównuje zawartości z oryginałem i nie potwierdza, że kopia znajduje się na innym nośniku.

## Codzienna kopia przez Harmonogram

`run-backup.ps1` nadaje każdej kopii nazwę zawierającą lokalną datę, godzinę oraz losowy identyfikator. Dopisuje wynik do wskazanego logu. Katalog kopii i katalog logu muszą istnieć, a baza musi istnieć w chwili wykonywania zadania.

Najpierw sprawdź podgląd rejestracji, który nie tworzy zadania:

```powershell
$BackupDirectory = 'E:\Kopie-karting'
$BackupLog = 'C:\Karting-dane\backup.log'
& "$HostingDir\manage-backup-task.ps1" -Action Register -At '03:00' -WhatIf `
  -PythonPath $PythonExe -DatabasePath $Database `
  -BackupDirectory $BackupDirectory -LogPath $BackupLog
```

Usuń `-WhatIf`, aby utworzyć zadanie `TOP1-Kopia`. Opcjonalny `-TaskName` wybiera inną nazwę. Skrypt nie nadpisuje istniejącego zadania. Sprawdzanie i usuwanie zadania działają przez `-Action Status` i `-Action Unregister`, a usunięcie można najpierw podejrzeć z `-WhatIf`.

Zadanie działa w trybie **Interactive**, który wymaga zalogowanego użytkownika. Włączony komputer bez zalogowanej sesji nie wykona kopii. Jeśli zaplanowany termin minie podczas uśpienia lub wyłączenia, ustawienie `StartWhenAvailable` pozwala Harmonogramowi uruchomić zaległe zadanie, gdy będzie to możliwe. Sprawdź później czas ostatniego wykonania, kod wyniku i log. Żaden skrypt nie usuwa starszych kopii, dlatego miejsce na nośniku należy kontrolować.

## Integracja chmury

Przygotowana migracja Supabase i migracja dashboardu tworzą kanał poleceń. Wymagają uruchomienia i weryfikacji RLS w projekcie testowym. Dashboard korzysta z klucza serwerowego omijającego RLS i osobnej autoryzacji administratora OIDC.

Kolektor pobiera ustawienia Supabase ze zmiennych środowiskowych, a opcjonalny parametr `CredentialPath` pozwala wczytać hasło z pliku DPAPI konta Windows. Token jest odświeżany automatycznie. `manage-pipeline-task.ps1` tworzy osobne zadanie modelu. Dokładną konfigurację obu zadań opisuje główna instrukcja `10-instrukcja-wdrozenia.md`. Test rzeczywistego konta i przekazywania ustawień do zadań pozostaje konieczny.

## Weryfikacja

```powershell
& $PythonExe -m unittest discover -s "$HostingDir\tests" -v
```

Na danych tymczasowych sprawdzono kopię zatwierdzonych wierszy przy aktywnym WAL, ochronę istniejącej kopii, brak źródła oraz obsługę uszkodzonego pliku. Przetestowano uruchamianie przykładowego modułu z katalogu zawierającego spacje, komunikaty stderr i kody wyjścia 0 oraz 7 w Windows PowerShell 5.1 i PowerShell 7. Każdy runner kopii wykonano dwukrotnie w obu wersjach PowerShell, sprawdzając unikalne nazwy i zawartość kopii. Podgląd `Register -WhatIf` obu zadań został sprawdzony na Windows. Utworzenie rzeczywistego zadania, wznowienie po restarcie, chmura, polityki RLS i test pełnej ścieżki z telefonu wymagają weryfikacji w docelowym środowisku.
