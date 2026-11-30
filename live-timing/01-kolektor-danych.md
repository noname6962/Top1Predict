# Plan wdrożenia modułu pobierania danych

## Cel i zakres

Po zalogowaniu administrator wybiera „Rozpocznij zawody”. Kolektor na komputerze Windows potwierdza polecenie, zapisuje kolejne sesje TOP1 i przejazdy wszystkich widocznych kierowców oraz działa do polecenia zakończenia. Dane przechowuje lokalnie w SQLite. Panel działa w Streamlit Community Cloud, a polecenia i statusy są przekazywane przez Supabase.

Źródłem bieżącego stanu jest https://live.racefacer.com/ajax/live-data?slug=top1karting. Publiczny klient strony używa też Socket.IO na porcie 3123. Kształt komunikatów i zachowanie podczas żywej sesji trzeba potwierdzić w trakcie implementacji. Ten interfejs może się zmienić, dlatego należy wydzielić adapter źródła.

## Kontrakt wspólny

- Identyfikatory wewnętrzne zawodów, sesji i przejazdów są UUID. Identyfikatory źródła zapisujemy osobno wraz z nazwą źródła.
- Daty zapisujemy jako UTC, w interfejsie wyświetlamy Europe/Warsaw. Czasy okrążeń zapisujemy jako całkowite milisekundy. Nieobecna wartość jest `NULL`.
- Zawody zawierają `event_id`, planowaną nazwę, znacznik żądania startu, potwierdzenia startu i stopu, status i wersję rekordu.
- Sesja zawiera `session_id`, `event_id`, granice czasu, źródłowy identyfikator lub sygnaturę, etap, konfigurację, kierunek, źródło i poziom pewności oznaczenia oraz status kompletności.
- Przejazd zawiera `run_id`, `session_id`, identyfikator kierowcy, źródłowe identyfikatory przejazdu i gokarta, numer gokarta, klasę SR5 tylko wtedy, gdy klasa jest potwierdzona, i liczniki źródła.
- Okrążenie zawiera `run_id`, numer okrążenia, `duration_ms`, czas zaobserwowania, źródło oraz flagi jakości. Klucz unikalny to `(run_id, lap_number)`. Konflikt dwóch czasów dla tego samego klucza jest zapisywany do rozstrzygnięcia, a nie nadpisywany po cichu.
- Kierowcy mają lokalne ID, źródłowe ID gdy istnieje i niezweryfikowaną nazwę. Automatycznie nie łączymy ludzi tylko po imieniu i nazwisku. Administrator może potwierdzić alias, z zachowaniem historii zmiany.
- Oryginalne komunikaty przechowujemy lokalnie wraz z czasem odebrania i typem źródła. Nagłówki uwierzytelniające i sekrety nie trafiają do logów ani chmury.

## Stany i polecenia

Polecenie zawiera `command_id`, `event_id`, typ `START` lub `STOP`, czas utworzenia, termin ważności, identyfikator administratora i status. `command_id` stanowi klucz idempotencji. Stan zawodów przechodzi przez `START_REQUESTED`, `RECORDING`, `STOP_REQUESTED`, `STOPPED`. Błąd łączności kolektora prezentujemy jako osobny stan połączenia, nie zamykamy przez to zawodów.

1. Administrator wysyła START, podając nazwę oraz znaną konfigurację i kierunek. Nieznane wartości pozostają nieznane i można je poprawić później. Istniejące aktywne zawody i powtórne kliknięcie nie tworzą drugiego aktywnego zapisu.
2. Kolektor pobiera polecenie, atomowo zapisuje je i stan zawodów lokalnie, a następnie potwierdza w chmurze. Przetwarza tylko aktualne polecenia przeznaczone dla tej instalacji. Niepotwierdzony start pozostaje widoczny w panelu.
3. Przy starcie pobiera migawkę. Zakończony, nadal wyświetlany przejazd oznacza jako stan zastany. Przy sesji już trwającej zapisuje stan liczników i początek obserwacji. Nie wymyśla poprzednich okrążeń ani nie opisuje ich jako zebranych.
4. Po STOP kolektor zapisuje ostatni znany stan, zamyka lub oznacza trwającą sesję jako uciętą, przekazuje potwierdzenie i kończy zapis. W razie chwilowego braku chmury działa ostatni potwierdzony stan. Polecenie może zostać dostarczone po odzyskaniu łączności, a panel pokazuje czas zgłoszenia i faktycznej realizacji.

## Obsługa transmisji i granic sesji

1. Sprawdzić w trakcie aktywnych zawodów rzeczywiste typy zdarzeń Socket.IO, sposób odtwarzania połączenia i zgodność licznika okrążeń z HTTP. Adapter odbiera aktualizacje i okresowo wykonuje odczyt kontrolny HTTP z umiarkowaną częstotliwością konfigurowaną w sekundach.
2. W pierwszej kolejności używać stabilnego ID sesji, jeśli rzeczywiście występuje. W przeciwnym razie wiązać dane na podstawie kombinacji stanu, zmiany zestawu ID przejazdów, grupowego resetu liczników i czasów. Nazwa `Session #...` sama może się powtórzyć w innym dniu.
3. Utrzymywać stan `provisional` do zebrania wystarczających sygnałów. Wyświetlać administratorowi niejednoznaczną granicę do korekty. Reset pojedynczego licznika, zmiana kierowcy lub brak wiadomości nie są samodzielnym dowodem nowej sesji.
4. Przy skoku licznika zapisać ostatnie dostępne okrążenie, a brakujące numery oznaczyć jako luki. Ponowny import pełniejszego źródła może uzupełnić lukę wraz z pochodzeniem danych. Aktualny stan nie pozwala odtworzyć wcześniejszego czasu, którego nie odebrano.
5. Stosować ponowne połączenie z narastającym opóźnieniem i limitem. Po reconnect pobrać migawkę i uzgodnić z lokalnym stanem. Aktualizacja komunikatu, zapisy okrążeń i znacznik postępu są jedną transakcją.

## Przechowywanie i usługi

Użyć SQLite w trybie WAL, transakcji i ograniczeń unikalności. Jeden proces odpowiada za zapisy. Import historii przekazuje dane przez ten sam serwis zapisu lub działa po zatrzymaniu kolektora. Przechowywać wersję schematu i migracje. Odczyt dla modelu korzysta z migawki po zatwierdzonej transakcji, a nie z częściowo zapisanego przejazdu.

Proponowane moduły: `source_adapter`, `session_tracker`, `collector`, `storage`, `commands`, `publisher`. Adapter zwraca typowane aktualizacje, tracker rozstrzyga stan, a pozostałe moduły nie znają struktury JSON RaceFacer.

## Kolejność implementacji

1. Opracować wersjonowany schemat SQLite, migracje i zapis oryginalnych komunikatów.
2. Zaimplementować adapter HTTP i odczyt Socket.IO po potwierdzeniu protokołu.
3. Zaimplementować rozpoznawanie sesji, luk i konfliktów oraz uruchamianie na zapisanych komunikatach.
4. Dodać kolejkę poleceń, potwierdzenia, heartbeat, restart i odzyskiwanie.
5. Połączyć z panelem i opublikować podsumowania dla modelu oraz UI.

## Odbiór

- Start, dwie sesje i stop zachowują chronologię i dane wszystkich widocznych kierowców. Wyniki uzgadniamy z rzeczywistą tablicą źródłową.
- Testujemy start w środku sesji, stare wyniki na ekranie, zmianę gokarta, restart, duplikaty, dwa szybkie kliknięcia, rozłączenie i skok licznika. Każda luka jest widoczna.
- Powtórne przetworzenie tych samych komunikatów daje identyczny stan bazy. Korekta granicy sesji pozostawia ślad i wywołuje aktualizację późniejszych obliczeń.
- Czas ostatniego potwierdzenia źródła, kompletność i ewentualne błędy są dostępne dla dashboardu.

## Zależności i sprawy do potwierdzenia

Trwałość identyfikatorów przejazdów, kształt zdarzeń Socket.IO, możliwość odzyskiwania szczegółowych okrążeń oraz dostęp do pełnej historii nie zostały potwierdzone. Ostateczny adapter i częstotliwość kontroli dobieramy na podstawie próby z rzeczywistej sesji. Szczegółowy plan przygotowania historycznego zbioru testowego powstanie w osobnym etapie.
