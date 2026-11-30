# Plan hostingu i konfiguracji

## Architektura

Komputer Windows uruchamia kolektor RaceFacer, zapisuje SQLite, oblicza prognozy i wysyła podsumowania. Streamlit Community Cloud wyświetla aplikację oraz tworzy autoryzowane polecenia. Supabase Free przechowuje polecenia, potwierdzenia, statusy, korekty i opublikowane wyniki. SQLite pozostaje lokalnym źródłem szczegółowych danych i okrążeń.

```
Telefon → Streamlit → Supabase ← kolektor Windows ← RaceFacer
                         ↑             ↓
                    prognozy  ←  model i SQLite
```

Kanał Supabase jest potrzebny, aby lokalny proces odbierał zdalny przycisk START bez wystawiania portu na komputerze. Dostawcy i limity mogą się zmieniać. W chwili opracowania dokumentacji darmowa baza Supabase oferuje 500 MB, a projekt może zostać wstrzymany po tygodniu nieaktywności. Darmowy Streamlit może usnąć po 12 godzinach bez ruchu i nie gwarantuje trwałości lokalnych plików. Kolektor pracuje niezależnie od otwarcia dashboardu.

Źródła: https://supabase.com/pricing, https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app, https://docs.streamlit.io/develop/concepts/connections/connecting-to-data.

## 1. Kod i środowisko lokalne

1. Utworzyć prywatne repozytorium z kodem, migracjami, listą zależności i instrukcją uruchomienia. W repozytorium nie umieszczać SQLite, oryginalnych danych osobowych, tokenów ani plików konfiguracji zawierających sekrety.
2. Zainstalować wspieraną wersję Pythona wskazaną w projekcie i przygotować środowisko wirtualne. Zależności Pythona zapisać w pliku blokady lub innym powtarzalnym zestawieniu wersji zgodnym z lokalnym Windows i wdrożeniem Streamlit.
3. Przygotować katalog danych poza repozytorium oraz lokalny plik ustawień z endpointem, identyfikatorem kolektora, ścieżką SQLite i częstotliwościami. Sekrety przechowywać w lokalnym bezpiecznym magazynie użytkownika lub osobnym chronionym pliku poza repozytorium.
4. Uruchomić migracje i sprawdzić, że użytkownik systemowy procesu ma dostęp do bazy i lokalizacji logów. Wyświetlać stan usługi, ostatnią synchronizację i błędy.

## 2. Supabase

Przygotować projekt Free, wersjonowane migracje tabel `commands`, `collector_status`, `events`, `sessions`, `predictions`, `corrections` oraz kolejkę potwierdzeń publikacji. Dane tabel są podsumowaniami i nie wymagają pełnych nazw kierowców. Wspólny kontrakt rekordów określają plany kolektora i modelu.

- Określić odrębne role i najmniejsze potrzebne uprawnienia do odczytu i zapisu. Włączyć odpowiednie polityki RLS oraz przetestować dostęp anonimowy i uwierzytelniony do każdej tabeli. Serwisowe klucze o szerokim dostępie nie trafiają do przeglądarki.
- Logowanie OIDC identyfikuje administratora w Streamlit. Warstwa serwerowa każdorazowo sprawdza listę administratorów i wykonuje ograniczony zapis, używając serwerowego sekretu dostępu. Same dane z przeglądarki nie nadają uprawnień. Kolektor ma odrębny token z dostępem ograniczonym do swojej instalacji.
- Unikalny `command_id` zapewnia idempotencję. W bazie może istnieć najwyżej jedno aktywne polecenie startu dla instalacji. Aktywacja zawodów i potwierdzenie mają wersję lub inne zabezpieczenie przed jednoczesnymi zmianami.
- Publikacja obejmuje lokalną kolejkę zdarzeń. Jej elementy otrzymują stabilny identyfikator, są wysyłane ponownie po awarii i zapisywane po stronie chmury idempotentnie. Wersja rekordu nie może zostać cofnięta przez opóźniony komunikat.
- Przygotować procedurę wznowienia po wstrzymaniu projektu i sprawdzenie limitu pojemności. Darmowy plan nie obejmuje automatycznej kopii bazy, dlatego potrzebna jest zaplanowana kopia danych konfiguracji, korekt i podsumowań. Kopia SQLite jest podstawą odtworzenia okrążeń.

## 3. Streamlit Community Cloud

1. Połączyć konto Streamlit z prywatnym repozytorium GitHub i wskazać punkt startowy aplikacji oraz plik zależności. Utworzyć odpowiednie konto lub konfigurację dostawcy OIDC.
2. Dodać ustawienia połączenia i sekrety w ustawieniach aplikacji. Skonfigurować administratorów i odbiorców dashboardu. Jeśli wybrany jest prywatny dashboard, udzielić dostępu wybranym kontom.
3. Uruchomić migracje osobno i przetestować odczyt rankingu, logowanie, odmowę uprawnień i wysłanie polecenia. Weryfikować, czy dane po wdrożeniu odpowiadają zdefiniowanemu schematowi.
4. Odświeżać stan sesji przy otwartym dashboardzie, oznaczać czas danych. Aplikacja może wymagać wybudzenia po okresie nieaktywności, co nie wpływa na pracę kolektora.

## 4. Stała praca kolektora Windows

Utworzyć zadanie Harmonogramu zadań uruchamiane po starcie lub zalogowaniu wskazanego konta. Akcja uruchamia Pythona ze środowiska projektu i konfiguracją instalacji. Ustawić ponowną próbę po awarii, a przed wdrożeniem sprawdzić właściwy katalog roboczy i dostęp do sieci. Jeden identyfikator instalacji może mieć tylko jeden aktywny proces zapisujący.

Na czas zbierania wyników komputer pozostaje włączony i nie przechodzi w uśpienie. Stan potwierdzonego nagrywania jest zapisany w SQLite. Po restarcie proces go odczytuje, pobiera aktualny stan RaceFacer i zgłasza luki. Działanie można sprawdzić przez heartbeat w panelu oraz lokalne logi.

## 5. Kopie, awarie i odtwarzanie

- Tworzyć kopię SQLite za pomocą mechanizmu zapewniającego spójność aktywnej bazy, np. SQLite Online Backup API. Kopia surowego pliku przy aktywnym WAL wymaga prawidłowej obsługi plików towarzyszących. Przechowywać kopię poza dyskiem roboczym i okresowo sprawdzać odtworzenie.
- Utrata łączności z Supabase nie zatrzymuje już potwierdzonego nagrywania z RaceFacer. Status w panelu staje się nieaktualny, a lokalna kolejka przechowuje wyniki do wysłania. Polecenia wydane w trakcie awarii mogą zostać odebrane dopiero po jej zakończeniu i tylko przed terminem ważności.
- Utrata RaceFacer lub wyłączenie komputera oznacza możliwe braki w okrążeniach. Po odzyskaniu połączenia zapisujemy widoczny stan i oznaczamy luki. Nie zakładamy istnienia archiwum źródła.
- Przy awarii dopasowania zachować surowe przejazdy, oznaczyć ostatnią poprawną prognozę i przywrócić publikację po naprawie. Przy korekcie wyników opublikować nową wersję bez usuwania historii wcześniejszych prognoz.

## 6. Test odbiorczy wdrożenia

1. W prywatnym oknie przeglądarki sprawdzić dostęp widza oraz brak uprawnienia do poleceń. Zalogować administratora i uruchomić nagrywanie.
2. Zamknąć przeglądarkę, zebrać co najmniej dwie sesje i ponownie otworzyć aplikację. Sprawdzić liczby, stan i czas ostatniego okrążenia.
3. Na kontrolowanych danych przerwać Supabase, ponowić publikację, zrestartować proces i potwierdzić brak duplikatów. Sprawdzić wygasłe polecenie startu i przerwaną sesję.
4. Odtworzyć kopię SQLite w osobnej lokalizacji i porównać liczbę przejazdów oraz zapisanych okrążeń. Sprawdzić wybudzenie dashboardu i jego połączenie z aktualną wersją wyników.

Usługi zewnętrzne wymagają kont i konfiguracji użytkownika. Wdrożenie usług oraz import danych historycznych są osobnymi działaniami po przygotowaniu implementacji.
