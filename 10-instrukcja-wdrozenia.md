# TOP1 Karting — szczegółowa instrukcja wdrożenia próbnego

## Co otrzymujesz i co trzeba jeszcze sprawdzić

Kolektor i model działają na Twoim komputerze Windows. Kolektor pobiera bieżące dane RaceFacer i wysyła podsumowania do Supabase. Dashboard działa na Streamlit Community Cloud. Model pracuje w drugim procesie na komputerze i odkłada wyniki do kolejki kolektora. Dane historyczne Adama nie są używane.

Przed użyciem podczas ważnych zawodów wykonaj opisany poniżej odbiór na prawdziwych sesjach. **Migracje SQL, uprawnienia RLS, rzeczywisty OAuth oraz pełna ścieżka przez Supabase nie zostały wykonane w docelowych usługach.** Potrzebny jest osobny projekt testowy i weryfikacja wyników na torze. Model jest eksperymentalny, wymaga potwierdzonych tożsamości kierowców i odpowiedniej liczby przejazdów. Nawet po zebraniu danych może uczciwie pokazać brak wystarczających podstaw do rankingu.

Potrzebujesz: Windows z dostępem do internetu, Python 3.12, kont GitHub, Supabase i Streamlit Community Cloud oraz konta Google do logowania administratora. Darmowe plany mają limity i mogą usypiać nieużywane usługi; sprawdź aktualne warunki usług przed zawodami. Komputer musi być włączony, zalogowany i nie może przechodzić w stan uśpienia podczas zbierania danych. Wskazany UPS i zapasowy dostęp do internetu.

Dashboard korzysta z serwerowego sekretnego klucza Supabase, który omija RLS. Użyj **nowego, oddzielnego projektu Supabase**, bez innych danych. Sekret umieszczaj wyłącznie w Streamlit Secrets, a hasło kolektora wyłącznie w zaszyfrowanym pliku Windows. Nie wysyłaj ich w rozmowie ani nie zapisuj w GitHubie. Samo logowanie administratora chroni polecenia; dostęp do odczytu dashboardu zależy także od ustawień dostępu aplikacji Streamlit.

## 1. Pliki i Python na komputerze

Pliki projektu znajdują się już w `C:\Users\asad\Documents\Codex\2026-11-29\p\outputs`. Nie musisz ich przenosić ani rozpakowywać. Poniższe polecenia utworzą środowisko Python w `.venv` oraz folder danych `C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane`. Polecenia PowerShell wklejaj w całości, kolejno, po wykonaniu poprzednich kroków. Wartości kont usług wpiszesz w oknach lub po pytaniach; nie wysyłaj ich w rozmowie. Sekcje TOML i SQL wpisuje się w odpowiednich usługach, a nie w PowerShell.

### Instalacja Pythona 3.12

Najpierw sprawdź wersję w PowerShell:

```powershell
py -3.12 --version
```

Jeżeli pojawia się `Python 3.12 not found`, zainstaluj tę wersję poleceniem:

```powershell
winget install --id Python.Python.3.12 --exact --source winget
```

Zaakceptuj ewentualne warunki oraz komunikat systemu i poczekaj na koniec instalacji. Zamknij i otwórz PowerShell ponownie, a następnie ponów `py -3.12 --version`. Dalsze polecenia wykonuj dopiero, gdy wynik zaczyna się od `Python 3.12`. Pozostałych wersji Pythona nie trzeba usuwać. Jeśli `winget` jest niedostępny lub instalacja się nie powiedzie, pobierz instalator 64-bit wersji 3.12 z [oficjalnej strony Python dla Windows](https://www.python.org/downloads/windows/) i wykonaj instalację, a potem ponów sprawdzenie.

### Utworzenie środowiska

Po potwierdzeniu wersji uruchom w PowerShell:

```powershell
New-Item -ItemType Directory -Force C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane | Out-Null
py -3.12 -m venv C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe -m pip install -r C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-collector\requirements.txt
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe -m pip install -r C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-model\requirements.txt
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe -m pip install -r C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dashboard\requirements.txt
```

Jeżeli `py -3.12` nie działa, zainstaluj Python 3.12 z python.org i ponów polecenia. Pozostałe instrukcje zakładają dokładnie te ścieżki. Inna lokalizacja wymaga konsekwentnej zmiany wszystkich ścieżek.

## 2. Projekt Supabase i schemat

### 2.1. Utworzenie projektu

1. Otwórz [Supabase Dashboard](https://supabase.com/dashboard) i zaloguj się lub utwórz konto.
2. Na liście projektów kliknij **New project**. Jeśli pojawi się pytanie o organizację, wybierz istniejącą albo utwórz ją przyciskiem **New organization** i wybierz dostępny darmowy plan.
3. W formularzu wpisz nazwę, np. `top1-karting-test`, wygeneruj i bezpiecznie zapisz hasło bazy danych, a jako region wybierz lokalizację w Europie, np. Frankfurt, jeśli jest dostępna. Hasło bazy nie jest hasłem kolektora.
4. Kliknij **Create new project** i poczekaj, aż tworzenie się zakończy. Jeśli ekran pyta o dodatkowe ustawienia, pozostaw domyślne. Upewnij się, że jesteś w nowym projekcie testowym.

### 2.2. Adres i klucze projektu

1. W projekcie kliknij **Connect** u góry. Znajdź **Project URL**, skopiuj go do bezpiecznej notatki. Ma postać `https://...supabase.co`. Zamknij okno Connect.
2. W bocznym menu kliknij ikonę koła zębatego **Project Settings / Settings**, potem **API Keys**. Otwórz zakładkę **Publishable and secret API keys**, jeśli jest widoczna.
3. Przy **Publishable key** kliknij ikonę kopiowania. Klucz zaczyna się od `sb_publishable_`; zachowaj go do kroku 5. Nie myl go z Project URL.
4. Przy **Secret key** użyj opcji pokazania i skopiowania klucza `sb_secret_...`. Jeżeli kluczy jeszcze nie ma, użyj przycisku tworzenia nowych kluczy; nazwy i układ mogą się różnić. Zachowaj sekret w menedżerze haseł do kroku 4, gdzie wkleisz go wyłącznie do Streamlit **Secrets**. Nie wysyłaj go tutaj ani nie wklejaj do GitHuba.

### 2.3. Konto kolektora

1. W lewym menu wybierz **Authentication**, a następnie **Users**. Jeśli menu jest zwinięte, rozwiń je ikoną menu.
2. Kliknij **Add user** i wybierz opcję utworzenia nowego użytkownika, zwykle **Create new user**. Nie wybieraj samego zaproszenia, jeśli formularz nie pozwala ustawić hasła.
3. Wpisz adres e-mail oraz nowe, silne hasło konta kolektora. Zapisz je w menedżerze haseł — będą potrzebne w kroku 5. Jest to osobne konto aplikacji, a nie hasło logowania do Supabase ani hasło bazy.
4. Jeśli formularz oferuje **Auto Confirm User / Confirm email**, zaznacz tę opcję. Kliknij **Create user**. Jeśli takiej opcji nie ma, dopilnuj potwierdzenia adresu zgodnie z komunikatami Supabase; niepotwierdzone konto może nie móc się zalogować.
5. Na liście Users odszukaj utworzone konto. Skopiuj jego **User UID / User ID** ikoną kopiowania lub otwórz szczegóły użytkownika i skopiuj pole **ID**. To identyfikator w formacie UUID, np. `12345678-1234-1234-1234-123456789abc`; zachowaj go do podpunktu 2.5.

### 2.4. Wykonanie plików SQL

1. W Supabase w lewym menu kliknij **SQL Editor**, następnie **New query**. Pozostaw przeglądarkę otwartą.
2. Otwórz PowerShell i wklej poniższe polecenie. Kopiuje ono pierwszy skrypt do schowka; niczego jeszcze nie wykonuje w bazie:

```powershell
Get-Content -Raw 'C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-collector\supabase\schema.sql' | Set-Clipboard
```

3. Wróć do okna SQL Editor, kliknij w duże pole edytora i wklej zawartość klawiszami **Ctrl+V**. Kliknij **Run**. Poczekaj na komunikat powodzenia, np. `Success`. Przy błędzie zatrzymaj się i zachowaj treść błędu; nie kontynuuj kolejnych migracji.
4. W PowerShell skopiuj drugi skrypt:

```powershell
Get-Content -Raw 'C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dashboard\dashboard_schema.sql' | Set-Clipboard
```

5. W SQL Editor zaznacz całą poprzednią treść **Ctrl+A**, wklej nową **Ctrl+V** i kliknij **Run**. Poczekaj na komunikat powodzenia. Kolejność obu skryptów ma znaczenie.

### 2.5. Połączenie konta z instalacją

1. W PowerShell wklej poniższy blok. Po pytaniu wklej UUID skopiowany w punkcie 2.3 i naciśnij Enter. Blok sprawdzi format i skopiuje gotowe polecenie SQL do schowka. `top1-main` to identyfikator instalacji używany w dalszych krokach.

```powershell
$top1Uuid = [guid](Read-Host 'Wklej UUID użytkownika kolektora z Supabase')
"insert into public.installation_owners (installation_id, owner_uid) values ('top1-main', '$top1Uuid');" | Set-Clipboard
```

2. Wróć do **SQL Editor**, zaznacz poprzedni tekst **Ctrl+A**, wklej polecenie **Ctrl+V** i kliknij **Run**. Powinien pojawić się komunikat powodzenia. Jeśli UUID jest niepoprawny lub użytkownik nie istnieje, wróć do listy **Authentication → Users** i powtórz ten punkt z właściwym ID.
3. Opcjonalnie sprawdź mapowanie: usuń tekst w edytorze, wklej poniższy SQL i kliknij **Run**. W wynikach powinien pojawić się jeden wiersz `top1-main` i UUID użytkownika kolektora.

```sql
select installation_id, owner_uid from public.installation_owners where installation_id = 'top1-main';
```

W tym momencie powinieneś mieć zapisane: Project URL, publishable key, secret key, e-mail i hasło kolektora oraz jego UUID. Secret key i hasła pozostają prywatne.

Do produkcji nie przenoś projektu testowego bez sprawdzenia: zwykły zalogowany użytkownik inny niż kolektor nie może czytać cudzych poleceń ani wywoływać funkcji kolektora; rola anonimowa nie może zapisywać danych ani wysyłać poleceń. Odczyt i funkcje dashboardu działają wyłącznie po stronie serwera z jego kluczem. Sprawdzenie samych komunikatów „SQL succeeded” nie potwierdza RLS.

## 3. Google OAuth i ustalenie własnego identyfikatora

1. W Google Cloud Console utwórz projekt, skonfiguruj ekran zgody OAuth i w razie trybu testowego dodaj swoje konto Google do test users. Utwórz OAuth client typu **Web application**.
2. Na razie dodaj do *Authorized redirect URIs* dokładnie `http://localhost:8501/oauth2callback`. Po utworzeniu aplikacji w Streamlit dodasz drugi adres HTTPS.
3. Zanotuj `Client ID` i `Client secret`. Wygeneruj losowy sekret ciasteczka w PowerShell:

```powershell
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

4. W folderze `C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dashboard\.streamlit` utwórz **lokalnie**, np. w Notatniku, plik `secrets.toml` o poniższej treści. Zastąp wartości swoimi; pliku nie umieszczaj w repozytorium. Na tym etapie potrzebna jest tylko sekcja `auth`:

```toml
[auth]
redirect_uri = "http://localhost:8501/oauth2callback"
cookie_secret = "LOSOWY_DLUGI_SEKRET"
client_id = "GOOGLE_CLIENT_ID"
client_secret = "GOOGLE_CLIENT_SECRET"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

5. Uruchom pomocniczy ekran **tylko na własnym komputerze**:

```powershell
Set-Location C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dashboard
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe -m streamlit run show_identity.py --server.address localhost --server.port 8501
```

Otwórz `http://localhost:8501`, zaloguj się właściwym kontem Google i zanotuj wyświetlone wartości `Issuer` i `Subject`. Zatrzymaj ekran Ctrl+C. `show_identity.py` nie jest potrzebny w publicznej aplikacji. OIDC wymaga, aby `admin_issuer` i `admin_subjects` były zgodne dokładnie ze zweryfikowanymi wartościami, nie z adresem e-mail.

## 4. Repozytorium i Streamlit Community Cloud

1. Utwórz w GitHub prywatne repozytorium, np. `top1-dashboard`. Do jego katalogu głównego dodaj tylko pliki dashboardu: `app.py`, `ui.py`, `repository.py`, `requirements.txt` oraz katalog `.streamlit` zawierający wyłącznie `config.toml`. Nie dodawaj lokalnego `secrets.toml`, SQLite, logów, JSON-a tożsamości ani pliku z hasłem. `dashboard_schema.sql` możesz zachować lokalnie.
2. Wejdź do Streamlit Community Cloud, połącz GitHub, wybierz to repozytorium i gałąź, a jako plik aplikacji wpisz `app.py`. Wybierz Python 3.12, jeśli dostępny. Zanotuj faktyczny adres aplikacji, np. `https://NAZWA.streamlit.app`.
3. W Google OAuth dodaj drugi *Authorized redirect URI* dokładnie `https://NAZWA.streamlit.app/oauth2callback` z prawdziwą nazwą aplikacji. Zachowaj również lokalny URI do diagnostyki.
4. W ustawieniach aplikacji Streamlit wklej do **Secrets** poniższy TOML, zastępując wszystkie wartości. `admin_issuer` i `admin_subjects` przepisz z lokalnego ekranu; `supabase_service_key` to serwerowy `sb_secret_...` projektu Supabase. Użyj tego samego Client ID i sekretu OAuth co wyżej; `cookie_secret` powinien być długi i losowy.

```toml
[auth]
redirect_uri = "https://NAZWA.streamlit.app/oauth2callback"
cookie_secret = "LOSOWY_DLUGI_SEKRET"
client_id = "GOOGLE_CLIENT_ID"
client_secret = "GOOGLE_CLIENT_SECRET"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"

[dashboard]
supabase_url = "https://PROJEKT.supabase.co"
supabase_service_key = "sb_secret_TYLKO_NA_SERWERZE"
installation_id = "top1-main"
admin_issuer = "ISSUER_Z_LOKALNEGO_EKRANU"
admin_subjects = ["SUB_Z_LOKALNEGO_EKRANU"]
```

5. Uruchom aplikację. Skonfiguruj jej dostęp jako prywatny i dodaj dozwolonych widzów, jeśli Twój plan i ustawienia to umożliwiają. Zweryfikuj to w osobnej przeglądarce lub trybie prywatnym: osoba nieuprawniona nie powinna uzyskać dostępu. Jeśli nie możesz zagwarantować prywatności aplikacji, nie publikuj w niej danych, których nie chcesz udostępniać.
6. Zaloguj się w aplikacji kontem administratora. W `Administracja` powinny być dostępne polecenia. Sprawdź, że inne konto nie może ich wysyłać. Na tym etapie brak danych i brak połączenia kolektora są normalne.

## 5. Konfiguracja kolektora Windows

W PowerShell zalogowanym jako użytkownik, pod którym będzie działać zadanie, uruchom blok i w odpowiedzi na pytania wklej URL i klucz publishable:

```powershell
$top1Url = Read-Host 'Wklej Project URL Supabase'
$top1PublishableKey = Read-Host 'Wklej klucz publishable Supabase'
[Environment]::SetEnvironmentVariable('TOP1_SUPABASE_URL', $top1Url.Trim(), 'User')
[Environment]::SetEnvironmentVariable('TOP1_SUPABASE_API_KEY', $top1PublishableKey.Trim(), 'User')
[Environment]::SetEnvironmentVariable('TOP1_INSTALLATION_ID', 'top1-main', 'User')
```

Zapisz login i hasło użytkownika kolektora w zaszyfrowanym pliku Windows DPAPI. W oknie podaj e-mail i hasło użytkownika Supabase z kroku 2:

```powershell
Get-Credential | Export-Clixml -LiteralPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\collector-credential.xml
```

Plik można odszyfrować tylko na tym samym komputerze i koncie Windows. Ogranicz dostęp do katalogu `C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane` do tego użytkownika, a kopię poświadczeń przechowuj bezpiecznie. Po zmianie konta Windows wygeneruj plik ponownie. Hasło trafia do środowiska procesu kolektora, a nie do argumentów zadania; lokalny administrator systemu nadal może uzyskać dostęp do procesu.

Wyloguj się i zaloguj ponownie, aby nowe procesy odziedziczyły zmienne użytkownika. Następnie uruchom ręczną próbę:

```powershell
& C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-hosting\run-collector.ps1 `
  -PythonPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe `
  -CollectorDirectory C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-collector `
  -DatabasePath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\top1.sqlite `
  -LogPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\collector.log `
  -CredentialPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\collector-credential.xml
```

Zostaw proces otwarty na czas próby. W drugim oknie sprawdzaj `Get-Content C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\collector.log -Tail 50`. Dashboard powinien otrzymać status kolektora. Po sprawdzeniu zatrzymaj ręcznie uruchomiony proces Ctrl+C przed założeniem zadania automatycznego.

## 6. Uruchomienie modelu i potwierdzenie kierowców

Utwórz lokalny plik metadanych w `C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\metadata.json` zgodnie z `C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-integration\README.md`. Instrukcja wyjaśnia wypisanie przejazdów i ręczne przypisanie stałych identyfikatorów kierowców. Potwierdzaj tę samą osobę tym samym identyfikatorem; sama zbieżność nazwy wyświetlanej w RaceFacer nie jest dowodem tożsamości. Niepotwierdzone przejazdy pozostają poza modelem. Zachowuj daty, od których informacje były rzeczywiście znane.

Początkowy pusty plik możesz utworzyć i po pierwszych sesjach wyświetlić prywatnie ich identyfikatory tak:

```powershell
if (-not (Test-Path -LiteralPath 'C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\metadata.json')) { [IO.File]::WriteAllText('C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\metadata.json', '{"sessions": {}, "runs": {}, "lap_exclusions": {}}', [Text.UTF8Encoding]::new($false)) }
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-integration\inspect_runs.py --db C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\top1.sqlite
```

W administratorze oznacz każdą sesję jako trening, kwalifikacje albo wyścig oraz sprawdź konfigurację toru i kierunek. Sam wybór konfiguracji na początku zawodów nie ustala rodzaju każdej sesji. Dopiero zakończone sesje z kompletem wymaganych oznaczeń mogą zostać uwzględnione w modelu.

Próba pojedynczego przeliczenia:

```powershell
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-integration\pipeline.py `
  --db C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\top1.sqlite --metadata C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\metadata.json --once
```

Do pracy ciągłej w drugim oknie użyj `--interval 30` zamiast `--once`. Model nie pobiera sam numerów gokartów z historii Adama; używa świeżo zebranej lokalnej bazy. Po poprawieniu metadanych lub sesji proces ponownie sprawdza, czy potrzebna jest aktualizacja wyniku.

## 7. Automatyczne uruchamianie po zalogowaniu

Po udanej próbie ręcznej zatrzymaj oba procesy, aby nie uruchomić ich podwójnie. Zaloguj się jako ten sam użytkownik Windows, który zapisał poświadczenia, i wykonaj:

```powershell
& C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-hosting\manage-task.ps1 -Action Register `
  -PythonPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe `
  -CollectorDirectory C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-collector `
  -DatabasePath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\top1.sqlite -LogPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\collector.log `
  -CredentialPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\collector-credential.xml

& C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-hosting\manage-pipeline-task.ps1 -Action Register `
  -PythonPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe `
  -PipelinePath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-integration\pipeline.py `
  -DatabasePath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\top1.sqlite `
  -MetadataPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\metadata.json -LogPath C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\model.log

Start-ScheduledTask -TaskName TOP1-Kolektor
Start-ScheduledTask -TaskName TOP1-Model
```

Możesz najpierw dodać `-WhatIf` do każdego polecenia `Register`, aby obejrzeć plan bez tworzenia zadania. Do uruchomienia lokalnych skryptów może być potrzebne dostosowanie polityki PowerShell zgodnie z zasadami Twojego komputera. Oba zadania działają w trybie interaktywnym po zalogowaniu, z maksymalnie trzema próbami restartu po błędzie; nie gwarantują pracy przy wylogowaniu, uśpieniu ani wyłączeniu komputera. Sprawdź po restarcie i zalogowaniu:

```powershell
& C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-hosting\manage-task.ps1 -Action Status
& C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-hosting\manage-pipeline-task.ps1 -Action Status
Get-Content C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\collector.log -Tail 50
Get-Content C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\model.log -Tail 50
```

## 8. Kopia zapasowa

Wykonaj lokalną kopię za pomocą SQLite Online Backup API. Następnie skopiuj wynik na osobny nośnik. Każde wykonanie tworzy osobny plik:

```powershell
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-hosting\backup_sqlite.py `
  --source C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\top1.sqlite --output (Join-Path C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane ('kopia-' + [guid]::NewGuid().ToString() + '.sqlite'))
```

Nazwa nowej kopii nie może już istnieć. Skopiuj utworzony plik na osobny nośnik i sprawdź jego dostępność. Instrukcja automatycznej kopii i odtworzenia próbnego znajduje się w `top1-hosting/README.md`. Regularnie kopiuj także prywatny `metadata.json` i zachowuj historię zmian. Nigdy nie kopiuj pliku SQLite w trakcie pracy przez zwykłe przeciągnięcie z pominięciem WAL.

Przy przywracaniu starszej bazy zachowaj obecną bazę wraz z `-wal` i `-shm`, zatrzymaj procesy i najpierw uzgodnij stan z Supabase. System wykrywa konflikt rewizji i blokuje publikowanie zamiast nadpisywać nowszą chmurę starszym stanem. Nie usuwaj blokady ani nie podbijaj ręcznie numerów rewizji bez ustalenia, które dane są właściwe. Prosta podmiana pliku i ponowny start nie stanowią procedury bezpiecznego odtworzenia.

## 9. Odbiór przed zawodami i codzienna obsługa

1. W testowym projekcie sprawdź opisane w kroku 2 uprawnienia oraz logowanie właściwego i niewłaściwego administratora. Sprawdź także próbę wysłania poleceń przez konto bez uprawnień.
2. Uruchom oba zadania i otwórz dashboard na komputerze oraz telefonie. Sprawdź aktualność statusu, nazwy zadań i logi. Po wznowieniu aplikacji Streamlit może potrwać chwila, zanim będzie dostępna.
3. Przed rozpoczęciem jazd w `Administracja` rozpocznij zawody, wybierz tor i kierunek. Poczekaj na potwierdzenie kolektora. Polecenie oczekujące lub wygasłe nie jest potwierdzeniem rozpoczęcia zapisu.
4. Zarejestruj co najmniej dwie rzeczywiste, następujące po sobie sesje; po każdej porównaj w bazie wszystkie dostępne okrążenia, numery gokartów i kierowców z RaceFacer. Zbadaj granicę sesji, braki, niepewne przypisania i sposób zachowania po przerwaniu internetu. Instrukcja kolektora opisuje znaczenie oznaczeń jakości. Jeżeli numery gokartów nie są dostępne w transmisji live albo porównanie wykazuje istotne braki, nie traktuj systemu jako gotowego do zawodów.
5. Oznacz rodzaj każdej sesji, popraw błędne ustawienia z uzasadnieniem, potwierdź tożsamości i sprawdź w logu modelu przeliczenie. W rankingu sprawdź datę danych, konfigurację, kierunek, rodzaj sesji i poziom niepewności. Brak rankingu przy niewystarczających danych jest poprawnym zachowaniem.
6. Zakończ zapis z panelu i poczekaj na potwierdzenie. Sprawdź powrót po restarcie komputera, połączenia oraz aktualność kolejki. Zweryfikuj kopię i odtworzenie w odrębnym katalogu. Próba powinna obejmować sytuację odrzucenia nieaktualnej rewizji bez utraty danych.

## Gdzie szukać problemów

- Brak statusu: sprawdź zadanie, `collector.log`, dostęp do internetu, URL, publishable key, e-mail i hasło oraz mapowanie `installation_owners`. Nie publikuj zawartości sekretów.
- Błąd logowania Google: porównaj dokładny adres `/oauth2callback`, Client ID, domenę i konto na liście testowej Google. Ustawienia lokalne i chmurowe mają różne `redirect_uri`.
- Brak przycisków administratora: `iss` i `sub` w Secrets muszą być dokładnie zgodne z ekranem lokalnym; zrestartuj aplikację po zmianie sekretów.
- Brak prognozy: sprawdź oznaczenia sesji, ręczne potwierdzenia kierowców, `model.log` i aktualność statusu. Dane mogą być niewystarczające lub rozdzielone na różne konfiguracje i kierunki.
- Zatrzymana synchronizacja po odtworzeniu kopii: zachowaj pliki i postępuj jak w kroku 8; nie usuwaj bez analizy lokalnej kolejki ani blokady.

Dokumentacja usług: [logowanie Streamlit](https://docs.streamlit.io/develop/concepts/connections/authentication), [klucze Supabase](https://supabase.com/docs/guides/getting-started/api-keys), [Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud).
