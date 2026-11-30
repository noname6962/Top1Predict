# Orkiestracja agentów — hosting i konfiguracja

Plan odnosi się do `04-hosting-i-konfiguracja.md`. Zespół przygotowuje i sprawdza uruchomienie kolektora Windows, bazy SQLite, dashboardu Streamlit Community Cloud oraz kanału poleceń i wyników Supabase.

## Role i organizacja pracy

| Rola | Odpowiedzialność |
|---|---|
| Koordynator | Uzgadnia konfigurację z modułami, zarządza zależnościami i śledzi, które konta oraz uprawnienia są faktycznie dostępne. Integruje i odbiera całość. |
| Implementator hostingu | Przygotowuje migracje, konfigurację środowiska, uruchamianie kolektora, mechanizm publikacji i procedury kopii. |
| Recenzent bezpieczeństwa i niezawodności | Niezależnie sprawdza role, RLS, przechowywanie sekretów, obsługę utraty łączności i możliwość odtworzenia bazy. |
| Agent weryfikacji | Wykonuje testy migracji, uruchomienia Windows, ponowień, przywracania kopii oraz pełnej ścieżki administrator–kolektor–dashboard. |

Koordynator pracuje z maksymalnie trzema agentami równolegle. Przydziela właściciela migracjom i konfiguracji, aby agenci nie zmieniali tych samych plików równocześnie. Recenzent używa ustalonej wersji i dostępu testowego. Środowiska testowe i właściwe muszą mieć czytelne identyfikatory, a polecenia testowe własną instalację kolektora.

## Kolejność i pętla

1. Na podstawie kontraktów pozostałych modułów implementator tworzy wersjonowane migracje, definicje uprawnień, konfigurację aplikacji i uruchamiania procesu Windows. Weryfikator przygotowuje plan sprawdzenia czystej instalacji, ponownego uruchomienia migracji i odtwarzania kopii.
2. Recenzent analizuje tożsamości administratora i kolektora, prawa dostępu, RLS, ochronę sekretów i zakres danych publikowanych do chmury. Weryfikator próbuje dozwolonych i zabronionych operacji na koncie testowym. Implementator poprawia wykryte problemy, a obie role ponownie sprawdzają swoje przypadki.
3. Weryfikator sprawdza uruchomienie po restarcie systemu, pojedynczą instancję kolektora, przywrócenie stanu i zachowanie po utracie Supabase. Oddzielnie sprawdza odłączenie RaceFacer oraz poprawną informację o lukach. Po każdej poprawce ponawia istotne testy regresji.
4. Sprawdzić spójną kopię SQLite przy działającym WAL i odtworzyć ją w osobnej lokalizacji. Sprawdzić odtworzenie potrzebnych konfiguracji i korekt chmurowych. Recenzent ocenia, czy procedura pozwala przywrócić stan w praktyce.
5. Koordynator przeprowadza próbę integracyjną z pozostałymi modułami, a weryfikator zapisuje dowody odbioru. Kolejna iteracja obejmuje zgłoszenie, poprawkę, powtórny test i niezależny przegląd do spełnienia warunków.

## Scenariusze odbioru

| Scenariusz | Warunek zaliczenia |
|---|---|
| Czysty komputer i czysta baza testowa | Zależności, migracje i uruchomienie przebiegają według dokumentacji. Sekrety nie trafiają do repozytorium ani logów. |
| Dostęp widza, administratora i kolektora | Każdy wykonuje swoje operacje. Próby zapisu bez uprawnień są odrzucane po stronie serwera i bazy. |
| Restart Windows podczas zawodów | Kolektor uruchamia się ponownie, odczytuje stan, uzgadnia RaceFacer i zgłasza luki. |
| Supabase niedostępne po potwierdzonym START | Zbieranie lokalne trwa, panel pokazuje nieaktualny status, a zaległa publikacja po powrocie jest jednokrotna. |
| Kopia i przywrócenie | Odtworzona baza w osobnej lokalizacji ma zgodne sesje, przejazdy i okrążenia. |
| Pełny przepływ z telefonu | Administrator wysyła START, widzi potwierdzenie, zamyka przeglądarkę, wraca po dwóch sesjach i kończy zapis przez STOP. |
| Przerwa i wybudzenie Streamlit | Dashboard odzyskuje dostęp do ostatniego stanu, bez wpływu na działający kolektor. |

## Zamknięcie i zależności zewnętrzne

Koordynator zapisuje wersję kodu i migracji, środowisko, wynik prób, lokalizację procedury odtworzenia oraz otwarte błędy. Weryfikacja lokalna i z kontrolowanymi usługami może się zakończyć przed uzyskaniem dostępu do kont chmurowych. Odbiór faktycznego wdrożenia wymaga sprawdzenia na skonfigurowanych kontach i rzeczywistym komputerze. Brak dostępu, weryfikacja dostawcy lub brak aktywnej sesji są konkretnymi otwartymi warunkami, a nie wynikiem zaliczonym na podstawie symulacji.
