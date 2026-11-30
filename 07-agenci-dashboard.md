# Orkiestracja agentów — dashboard Streamlit

Plan odnosi się do `03-dashboard-streamlit.md`. Celem jest czytelny ranking na telefonie oraz panel, z którego administrator może uruchomić i zakończyć zapis zawodów.

## Role i granice pracy

| Rola | Odpowiedzialność |
|---|---|
| Koordynator | Uzgadnia kontrakty prognozy i poleceń, integruje moduł i decyduje o odbiorze. |
| Implementator UI | Tworzy widoki rankingu, porównania, sesji i panel administratora, z obsługą rzeczywistych stanów i błędów. |
| Recenzent | Sprawdza autoryzację po stronie serwera, zgodność stanów z kolektorem i prawidłową interpretację prognoz. |
| Agent weryfikacji | Ocenia przepływ na wąskim i szerokim ekranie, wykonuje próby startu/stopu, filtrów, stanów pustych i nieaktualnych danych. |

Zespół działa z koordynatorem i maksymalnie trzema równoległymi agentami. Weryfikator pracuje na scenariuszach i testach odrębnych od plików implementacji. Recenzent przegląda ustaloną wersję zmian. Poprawki wykonuje właściciel modułu. Kontrakty o polach prognozy, tożsamości, `command_id` i stanie zawodów uzgadnia koordynator z właścicielami modelu i hostingu.

## Pętla wdrożenia

1. Koordynator przekazuje plan UI i wersje kontraktów. Agent weryfikacji przygotowuje dane pokazujące kompletne wyniki, szerokie przedziały, brak porównywalności, luki i brak aktualnych danych. Implementator buduje widok rankingu i porównania na tych danych.
2. Weryfikator otwiera aplikację w rozmiarze telefonu i komputera, wybiera dwa gokarty oraz ocenia czytelność numeru, przewagi, niepewności i aktualności. Przekazuje konkretne problemy i kroki odtworzenia. Implementator poprawia i ponawia sprawdzenie.
3. Implementator dodaje sesje i panel administratora. Recenzent sprawdza, czy serwer weryfikuje administratora dla każdego zapisu, a widz nie może wywołać polecenia bezpośrednio. Weryfikator sprawdza powtórne kliknięcia, utratę sieci, niepotwierdzony START, STOP i wygasłe polecenie.
4. Po każdej poprawce agent weryfikacji powtarza przypadek wykrywający błąd i sprawdza wpływ na powiązany przepływ. Recenzent ocenia poprawkę na nowej wersji. Koordynator kieruje następną rundę aż do spełnienia kryteriów odbioru.
5. Po dostępności kolektora i kanału Supabase uruchomić próbę integracyjną z panelu, obejmującą potwierdzenie przez kolektor, zamknięcie karty, dwie sesje i STOP. W razie braku aktywnej sesji wykonać część testu na adapterze kontrolowanym i oznaczyć test live jako oczekujący.

## Kontrole odbiorcze

| Przypadek | Oczekiwanie |
|---|---|
| Filtry indoor/outdoor oraz normal/reverse | Wyniki odpowiadają wybranej konfiguracji, nieznane dane są jawne. |
| Porównanie dwóch gokartów | Dwa numery, różnica, przedział i liczba porównań są widoczne i opisane zgodnie z modelem. |
| Mała próba lub niepołączone dane | Widać ograniczenie, aplikacja nie wskazuje pewnego zwycięzcy. |
| START, gdy komputer jest wyłączony | Panel pokazuje oczekiwanie i brak potwierdzenia do czasu rzeczywistej odpowiedzi kolektora. |
| Utrata Supabase lub stary heartbeat | Widoczny czas ostatnich danych i stan nieaktualny. |
| Użytkownik bez uprawnień | Nie może wysłać polecenia ani zmienić danych również przez bezpośrednie wywołanie zapisu. |
| Korekta sesji | Jest zachowana historia zmiany, autor, czas i powód, a wynik przeliczenia ma nową wersję. |

## Zamknięcie modułu

Koordynator zamyka moduł po kontroli na telefonie i komputerze, przejściu weryfikacji uprawnień, testów stanów błędnych i próby z rzeczywistymi usługami. Raport zawiera wersję aplikacji, zakres testów, ewentualne problemy oraz datę ostatniej udanej próby end-to-end. Odtworzenie danych niepełnych lub brak dostępu do środowiska jest opisane jako ograniczenie, z pozostawieniem odpowiedniego kryterium otwartego.
