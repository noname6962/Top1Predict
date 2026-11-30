# Plan wdrożenia dashboardu Streamlit

## Cel i użytkownicy

Dashboard pozwala z telefonu sprawdzić, które gokarty SR5 mają najlepsze przewidywane tempo w zadanej konfiguracji. Administrator dodatkowo uruchamia i kończy nagrywanie zawodów oraz poprawia ich opis. Dashboard działa w Streamlit Community Cloud i odczytuje stan oraz wyniki z Supabase. Kolektor, baza główna i obliczenia modelu działają na komputerze Windows.

## Struktura ekranów

### Ranking

- Filtry `indoor / outdoor / nieznane`, `normal / reverse / nieznany`, okres wyników i typ sesji, jeśli model obsługuje taki podział. Początkowa konfiguracja jest ostatnią potwierdzoną, wraz z informacją o dacie jej potwierdzenia.
- Tabela ma numer gokarta, szacowaną przewagę w s/okr. wobec średniej wskazanej floty, przedział niepewności, liczbę sesji, kierowców i przesiadek oraz ostatnią obserwację. Ujemny wynik oznacza krótszy czas, co opisuje krótka legenda.
- Niepewne lub nieporównywalne wyniki mają wyraźny status. W razie braku obserwacji w danej konfiguracji ekran wyświetla informację o braku danych. Nie przenosi domyślnie rankingu z innej konfiguracji.
- Nad tabelą wyświetlać czas wygenerowania prognozy, ostatniej uwzględnionej sesji i ostatniej publikacji. Wartości czasu pochodzą z danych, a nie z odświeżenia przeglądarki.

### Porównanie gokartów

Użytkownik wybiera dwa numery. Wykres lub karta pokazuje różnicę w s/okr. i przedział niepewności, ilość wspólnych kierowców i porównań oraz dostępne okresy obserwacji. Gdy wyników jest za mało lub grupy są nieporównywalne, ekran podaje powód zamiast wyświetlać pewnego zwycięzcę. Przy małym ekranie karty układają się jedna pod drugą.

### Zawody i sesje

Lista zawodów ma datę, status i kompletność. Po wejściu w zawody widoczne są sesje, stan sesji, liczba obserwowanych kierowców i okrążeń, luki i konfiguracja ze źródłem. Na karcie sesji można wyświetlić prognozę zapisaną przed rozpoczęciem i wyniki późniejszych przejazdów po ich publikacji. Nie ujawniać prywatnych danych kierowców na publicznym ekranie.

### Panel administratora

1. Administrator loguje się przez OIDC. Serwer sprawdza tożsamość i listę administratorów przy każdej operacji zapisu. Ukrycie przycisku nie jest mechanizmem autoryzacji.
2. Formularz startu obejmuje nazwę zawodów, opcjonalne oznaczenie nitki i kierunku oraz źródło ustawień. Pole nieznane jest dozwolone. Przycisk `Rozpocznij zawody` wysyła polecenie opisane w planie kolektora.
3. Status przedstawia `oczekuje na kolektor`, `nagrywa`, `brak kontaktu`, `oczekuje na zakończenie` lub `zakończono`. Pokazuje czas żądania, faktycznego potwierdzenia, ostatni kontakt kolektora, ostatni kontakt RaceFacer i ostatnie zapisane okrążenie. Starsze statusy mają widoczne oznaczenie.
4. `Zakończ zawody` tworzy polecenie STOP. Dwukrotne kliknięcie nie tworzy dwóch zawodów ani sprzecznych poleceń. Ekran obsługuje awarię sieci i nie potwierdza wykonania przed odpowiedzią kolektora.
5. Edycja konfiguracji, kierunku i granic sesji wymaga wpisania powodu, zapisuje autora i czas oraz wyzwala przeliczenie dotkniętych wyników. Podgląd pokazuje stan poprzedni i nowy. Historia pierwotnych danych jest zachowana.

## Kontrakty z pozostałymi modułami

Dashboard czyta wersjonowane podsumowania zawodów i sesji, statusy poleceń oraz prognozy opisane w planie modelu. Wynik `prediction_id` ma `as_of`, konfigurację, wersję modelu, punkt odniesienia, wyniki i informacje o jakości. Przedsięwzięcie może być obserwowane z wielu urządzeń, a źródłem prawdy o stanie jest baza, nie `st.session_state`.

Panel wysyła polecenie raz z unikalnym `command_id` i obserwuje status tego samego polecenia. Serwer stosuje autoryzację po zalogowaniu OIDC oraz sprawdzenie uprawnień. Parametry aplikacji i sekrety pozostają po stronie serwera. Token zapisu kolektora ma osobny ograniczony zakres uprawnień.

Do odświeżania samego statusu podczas otwartej strony zastosować fragment Streamlit z konfigurowalnym interwałem. Cache rankingów musi mieć określony czas życia lub numer wersji i reagować na publikację nowej prognozy. Zamknięcie przeglądarki nie steruje życiem kolektora.

## Puste i błędne stany

- Świeża instalacja — komunikat o braku ukończonych sesji i dostęp do panelu startu dla administratora.
- Start przy wyłączonym komputerze — polecenie oczekuje do terminu ważności, panel nie twierdzi, że nagrywanie działa.
- Brak Supabase — widoczny błąd połączenia i data ostatnich znanych danych, jeśli są dostępne. Stare dane nie wyglądają jak bieżące.
- Błąd lub brak zbieżności modelu — status i data ostatniej poprawnej prognozy, a jeśli dostępna, wyraźnie opisana metoda referencyjna.
- Rekord sesji z lukami — widoczna liczba lub zakres luk i wpływ na kwalifikację do analizy.

## Kolejność implementacji i odbiór

1. Przygotować adapter odczytu z danymi przykładowymi odpowiadającymi wspólnym kontraktom. Zbudować ranking, porównanie i szczegóły sesji.
2. Podłączyć autoryzację oraz odczyt rzeczywistych podsumowań. Dodać statusy odświeżane niezależnie od tabeli.
3. Wdrożyć start, stop i korekty z idempotencją oraz audytem. Sprawdzić dostęp widza i administratora.
4. Zweryfikować na telefonie i komputerze: wybór dwóch gokartów, czytelność przedziałów, prawdziwe znaczniki czasu, komunikaty o braku danych i błąd połączenia.
5. Przeprowadzić próbę od kliknięcia startu do dwóch sesji, zamknięcia przeglądarki, ponownego otwarcia i zatrzymania zapisu. Panel i baza muszą pokazać zgodny stan.
