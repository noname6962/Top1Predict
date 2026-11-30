# Dashboard TOP1 Karting

Dashboard Streamlit pokazuje ranking, porównanie par gokartów, podsumowania sesji oraz panel administratora do uruchamiania i kończenia nagrywania. Przeznaczony jest do współpracy z projektami `top1-collector` i `top1-model`. Dane pojawiają się w interfejsie po opublikowaniu przez kolektor do Supabase.

## Uruchomienie lokalne

W katalogu dashboardu, przy użyciu Pythona 3.12:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Bez konfiguracji bazy aplikacja pokazuje komunikat o braku połączenia. Nie udaje danych ani udanego startu. Testy:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Supabase i logowanie

W docelowym projekcie należy najpierw przygotować i sprawdzić migrację `top1-collector/supabase/schema.sql`, a następnie `dashboard_schema.sql`. Migracje nie zostały wykonane ani przetestowane na rzeczywistym projekcie PostgreSQL/Supabase. Mapowanie `installation_owners` i tożsamość kolektora muszą być skonfigurowane przed wysłaniem poleceń.

Uwierzytelnianie administratora odbywa się przez Streamlit OIDC. Serwer przy każdym poleceniu sprawdza zalogowaną parę `iss` i `sub` z listą uprawnionych. Nie podawaj sekretów w repozytorium. Lokalnie konfiguracja znajduje się w `.streamlit/secrets.toml`, a w Streamlit Community Cloud w ustawieniach Secrets. Ten plik jest objęty `.gitignore`.

```toml
[auth]
redirect_uri = "http://localhost:8501/oauth2callback"
cookie_secret = "WYGENERUJ_DLUGI_LOSOWY_SEKRET"
client_id = "CLIENT_ID_OIDC"
client_secret = "CLIENT_SECRET_OIDC"
server_metadata_url = "https://DOSTAWCA/.well-known/openid-configuration"

[dashboard]
supabase_url = "https://PROJEKT.supabase.co"
supabase_service_key = "SEKRET_TYLKO_PO_STRONIE_SERWERA"
installation_id = "TOP1-LOKALNY"
admin_issuer = "ISSUER_Z_ZAUFANEGO_DOSTAWCY_OIDC"
admin_subjects = ["STALY_SUB_ADMINISTRATORA"]
```

Adres przekierowania musi odpowiadać adresowi aplikacji i konfiguracji dostawcy OIDC. Szczegóły opisuje [dokumentacja uwierzytelniania Streamlit](https://docs.streamlit.io/develop/concepts/connections/authentication).

Aktualna wersja używa **serwerowego klucza service role**, który omija polityki RLS i ma szeroki dostęp do projektu Supabase. Sekret musi pozostać wyłącznie na serwerze, a ten wariant wymaga weryfikacji konfiguracji przed wdrożeniem. Repozytorium ogranicza pola zwracane do interfejsu oraz sprawdza administratora na serwerze. Funkcja zapisu SQL może być wywoływana tylko przez rolę `service_role`; nie traktuje `iss` i `sub` otrzymanych od dowolnego klienta jako dowodu tożsamości.

## Obsługa zawodów

Po zalogowaniu administrator podaje nazwę, konfigurację i kierunek lub oznacza je jako nieustalone. Polecenie trafia do kolejki, a panel pokazuje oczekiwanie. Status nagrywania pojawia się po potwierdzeniu i aktualizacji stanu z kolektora. Jeśli minie czas polecenia bez potwierdzenia, stan wymaga uzgodnienia z kolektorem i panel nadal blokuje następny start.

Aktualna wersja kolektora zapisuje te ustawienia w SQLite oraz dołącza je do nowych podsumowań sesji. Po zmianie wersji kolektora schemat lokalnej bazy jest automatycznie aktualizowany z wersji 1 do 2.

## Przekazanie prognozy do dashboardu

Aktualny proces `top1-integration/pipeline.py` przelicza prognozy automatycznie i umieszcza je w kolejce kolektora. Szczegóły tożsamości kierowców i automatycznego uruchamiania opisuje główna instrukcja `10-instrukcja-wdrozenia.md`. Poniższe polecenie pozostaje dostępne jako ręczna metoda publikacji.

Po wygenerowaniu pliku prognozy przez `top1-model` dodaj go do lokalnej kolejki synchronizacji kolektora:

```powershell
.\.venv\Scripts\python.exe publish_prediction.py --db C:\dane\top1.sqlite --prediction C:\dane\prognoza.json
```

Wskazana baza musi istnieć i co najmniej raz uruchomić serwis kolektora, aby zawierała kolejkę synchronizacji. Program nie nadpisuje istniejącej prognozy pod tym samym identyfikatorem. Kolektor wysyła ją po skonfigurowaniu i odzyskaniu połączenia Supabase. Automatyczne generowanie wymaga procesu `top1-integration/pipeline.py` i potwierdzonych tożsamości kierowców.

## Obecne ograniczenia

- Rzeczywiste połączenie z Supabase, RLS, OIDC i działanie dwóch jednoczesnych administratorów wymagają testu w projekcie docelowym. Lokalnie sprawdzono logikę klienta, a nie wykonano migracji w PostgreSQL.
- Panel umożliwia audytowaną korektę konfiguracji, kierunku i rodzaju sesji. Korekta granic czasowych sesji nie jest jeszcze dostępna.
- Widok działa lokalnie i przeszedł testy Streamlit oraz testy logiki. Nie przeprowadzono wizualnego odbioru na rzeczywistym telefonie.
- Model pozostaje eksperymentalny, a pełna historia Adama nie jest używana. Ranking pojawi się po zebraniu odpowiedniej liczby przejazdów i opublikowaniu prognozy.
- Kolektor potrafi odświeżać sesję Supabase; test rzeczywistych sesji i ponownego uwierzytelnienia w projekcie docelowym pozostaje do wykonania.
