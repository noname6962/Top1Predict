# Orkiestracja agentów — kolektor danych

Plan odnosi się do `01-kolektor-danych.md`. Celem jest wdrożony i sprawdzony moduł, który zapisuje kolejne sesje po poleceniu administratora oraz potrafi odtworzyć stan po awarii.

## Zespół i odpowiedzialność

| Rola | Odpowiedzialność |
|---|---|
| Koordynator | Ustala kontrakty z modelem, UI i hostingiem, przydziela pliki, integruje zmiany, podejmuje decyzję o odbiorze oraz pilnuje prawdziwych warunków testu. |
| Implementator | Tworzy adapter RaceFacer, rozpoznawanie sesji, zapis SQLite, obsługę poleceń i odzyskiwanie po błędach. Poprawia zgłoszone problemy. |
| Recenzent | Niezależnie przegląda zmianę, odtwarza błędy z raportów i wskazuje konkretne scenariusze, w których dane mogą zostać utracone lub błędnie przypisane. |
| Agent weryfikacji | Przygotowuje kontrolowane strumienie komunikatów, uruchamia testy i porównuje końcowy stan SQLite z oczekiwanym stanem. Raportuje wynik, wersję kodu i ograniczenia danych. |

Koordynator może uruchomić te trzy role równolegle w limicie czterech aktywnych agentów. Przed pracą przekazuje wersję kontraktu `event/session/run/lap`, stany START/STOP oraz zakres plików każdej roli. Testy i implementacja mają odrębnych właścicieli. Recenzent pracuje na migawce kodu i nie poprawia jej równolegle z implementatorem. Zmiany we wspólnym schemacie przechodzą przez koordynatora i aktualizację pozostałych modułów.

## Sekwencja i pętla

1. Koordynator przekazuje agentom plan modułu, założenia architektury i aktualny stan repozytorium. Implementator ustala schemat SQLite, adapter źródła i granice transakcji. Agent weryfikacji tworzy niezależne przykłady wraz z oczekiwanym stanem, nie kopiując algorytmu implementacji.
2. Implementator dostarcza pierwszą wersję obsługującą migawkę i zapis komunikatów. Recenzent sprawdza pochodzenie, jednoznaczność identyfikatorów i transakcyjność. Weryfikator porównuje otrzymane rekordy z przygotowanymi przypadkami.
3. Dodać automat startu, sesji, zakończenia i ponownego połączenia. Weryfikator uruchamia zestaw scenariuszy z poniższej tabeli. Recenzent zgłasza wyniki w formacie `ważność / warunki / rzeczywisty efekt / oczekiwany efekt / plik i linia`.
4. Koordynator przekazuje implementatorowi potwierdzone błędy. Ten nanosi poprawki, następnie weryfikator powtarza test, który wykrył problem, oraz istotne testy integracyjne. Recenzent sprawdza poprawkę i jej wpływ na istniejące ścieżki. Pętla trwa do spełnienia kryteriów odbioru.
5. Po zatwierdzeniu testów kontrolowanych koordynator organizuje weryfikację źródła podczas dwóch rzeczywistych sesji. Uzgadnia zapis z widokiem RaceFacer i dokumentuje luki oraz wersję kodu. Brak dostępnej aktywnej sesji oznacza niezaliczony test live, a testy kontrolowane można zakończyć niezależnie.

## Macierz testów

| Scenariusz | Wynik wymagany |
|---|---|
| START przy zakończonym poprzednim przejeździe | Poczekać na nową sesję, nie przypisać starego wyniku do zawodów. |
| START w połowie sesji | Zapisać stan początkowy i następne obserwacje, oznaczyć niepełny początek. |
| Dwie sesje, podobna nazwa i zmiana kierowców | Dwie rozróżnione sesje i poprawne przypisanie przejazdów. |
| Duplikaty i wiadomości poza kolejnością | Idempotentne zapisy i jawnie oznaczone konflikty. |
| Skok licznika, utrata sieci, restart procesu | Widoczne luki, poprawna kontynuacja i brak wymyślonych czasów. |
| Powtórne START/STOP, wygasły START, STOP w sesji | Jeden stan zawodów, brak ponownego uruchomienia i oznaczenie przerwanego przejazdu. |
| Odcięcie Supabase przy działającym RaceFacer | Lokalny zapis trwa po potwierdzonym starcie, synchronizacja jest idempotentna po powrocie sieci. |
| Niepewna granica sesji, ręczna korekta | Stan do weryfikacji i zachowany ślad poprawki. |

## Kryterium zamknięcia i raport

Zamknąć moduł po przejściu macierzy, niezależnym przeglądzie i uzgodnieniu dwóch rzeczywistych sesji z widokiem źródła. Uzgodnienie pokazuje liczbę kierowców, okrążeń, luk i zakres obserwacji. Koordynator przekazuje wersję kodu, wyniki testów, znane ograniczenia źródła i kontrakt do integracji. Jeżeli live nie jest dostępny lub źródło wymaga działania użytkownika, raport zawiera status częściowy, konkretną blokadę i niezrealizowane kryterium.
