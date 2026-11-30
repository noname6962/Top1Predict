# Model oceny gokartów TOP1

Moduł tworzy prognozę osiągów SR5 na podstawie zakończonych sesji, z osobnymi efektami kierowcy, sesji i gokarta. Oblicza różnice w sekundach na okrążenie, warunkowe przedziały niepewności oraz kontrasty par gokartów. Obsługuje porównywanie późniejszych przejazdów tego samego kierowcy w chronologicznym odtworzeniu.

Wersja ma status **eksperymentalny**. Testy wykorzystują dane syntetyczne. Zbiór ostatniej rundy Adama nie został zebrany w całości i brak potwierdzonych numerów gokartów, dlatego nie wykonano walidacji rzeczywistej trafności.

## Instalacja

Kod przetestowano na Pythonie 3.12. W katalogu projektu w Windows:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Dane z kolektora

Potrzebna jest lokalna baza SQLite z kolektora oraz prywatny plik JSON z potwierdzoną klasyfikacją sesji i tożsamością każdego używanego przejazdu. Bez tych oznaczeń przejazdy są pomijane. Samą nazwą kierowcy nie łączymy osób, a źródłowy numer konfiguracji nie jest automatycznie tłumaczony na indoor lub outdoor.

Przykładowy plik `metadata.json`:

```json
{
  "sessions": {
    "SESSION-UUID": {
      "configuration": "indoor",
      "direction": "normal",
      "run_type": "race",
      "known_at": "2026-11-23T18:00:00+00:00"
    }
  },
  "runs": {
    "RUN-UUID": {
      "driver_id": "verified-driver-id",
      "known_at": "2026-11-23T18:00:00+00:00"
    }
  },
  "lap_exclusions": {
    "RUN-UUID": [
      {"lap_number": 1, "reason": "okrążenie wyjazdowe", "known_at": "2026-11-23T18:15:00+00:00"}
    ]
  }
}
```

Zamiast pojedynczego obiektu sesji lub kierowcy można podać listę wersji. Dla każdej prognozy wybierana jest najpóźniejsza wersja znana w chwili `as_of`. Flagi wykluczenia okrążeń są opcjonalne i zawierają moment ich poznania. Poza jawnymi flagami adapter stosuje tylko statusy jakości przechowywane przez kolektor. Nie usuwa automatycznie pierwszego okrążenia kwalifikacji ani nie rozpoznaje pit-stopu po samym czasie. Przejazd treningowy lub wyścigowy oparty na jednym okrążeniu otrzymuje oznaczenie ograniczonej jakości.

Przykład prognozy, po uzupełnieniu ścieżek i metadanych:

```powershell
.\.venv\Scripts\python.exe -m top1_model --collector-db C:\dane\top1.sqlite --metadata C:\dane\metadata.json --as-of 2026-11-23T19:00:00+00:00 --configuration indoor --direction normal --run-type race --lookback-days 90 --output C:\dane\prognoza.json
```

Można też przekazać `--runs-json` z tablicą znormalizowanych przejazdów. Każdy wymaga `session_id`, `driver_id`, `kart_id`, `kart_number`, `available_at`, `configuration`, `direction`, `run_type` oraz `pace_ms`. Daty muszą zawierać strefę czasową. Dla okna aktualności opcjonalny `session_ended_at` wskazuje faktyczny koniec sesji. Przy jego braku używany jest czas dostępności.

Plik wynikowy jest niemutowalny. Istniejący plik o innej zawartości nie zostaje nadpisany. Wynik opisuje punkt odniesienia i czas ostatniej uwzględnionej obserwacji. `no_data`, `insufficient_data` oraz `fit_failed` oznaczają brak wystarczającej podstawy do podania oceny modelu. `baseline_mean_s` to prosta średnia przejazdów, która może być obciążona umiejętnościami kierowców i warunkami.

## Odtworzenie sesji

Do powyższego polecenia można dodać `--replay`. Przekazywane przejazdy muszą mieć `session_started_at` i `available_at`. Model generuje prognozę sprzed każdej sesji, a późniejszy wynik ocenia na przesiadkach tego samego kierowcy. Raport przedstawia liczbę porównań, błąd oraz trafność kierunku obok prostej średniej.

Zmierzona różnica tempa między sesjami zawiera także wpływ ruchu i warunków. Przedziały modelu są warunkowymi przedziałami efektu gokarta, a nie przedziałami predykcji pojedynczego przejazdu. Dlatego udział obserwowanych różnic w tych przedziałach jest opisany jako diagnostyka, bez interpretowania go jako skalibrowanego pokrycia predykcyjnego.

## Ograniczenia źródła i historii

Kolektor ma bieżący stan okrążeń, a nie pełne wersjonowanie ich zmian. Jeżeli po czasie zmodyfikowano istniejący rekord, odtworzenie jego wcześniejszej wartości z samej aktualnej bazy może być niemożliwe. Wersjonowane metadane i zapisane prognozy należy zachowywać wraz z migawkami bazy. Przyszłe korekty nie zastępują już zapisanego pliku prognozy.

Okno aktualności ogranicza wpływ dawnych wyników, ale ewidencja serwisu i wymiany egzemplarzy nie jest jeszcze automatycznie podłączona. To samo ID gokarta po wymianie należy w danych traktować jako nową zweryfikowaną tożsamość sprzętu. Wyniki z niepołączonych grup porównań mają odrębne punkty odniesienia.
