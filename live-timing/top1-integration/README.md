# Automatyczne prognozy z danych kolektora

Proces `pipeline.py` co 30 sekund wykonuje spójny lokalny zrzut SQLite, sprawdza zakończone sesje i potwierdzone metadane, przelicza zmienione grupy, a wynik dopisuje atomowo do istniejącego lokalnego `outbox`. Uruchomiony kolektor wysyła kolejkę do Supabase, również po odzyskaniu połączenia. Potrzebne są **oba stale działające procesy**. Ten proces nie pobiera danych z Racefacer ani nie wysyła ich samodzielnie.

W środowisku projektu z zainstalowanymi zależnościami modelu, z katalogu głównego projektu:

```powershell
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-integration\pipeline.py --db "C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\top1.sqlite" --metadata "C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\metadata.json" --interval 30
```

Ścieżka bazy musi wskazywać **tę samą istniejącą bazę**, której używa kolektor; ścieżka JSON musi wskazywać istniejący, prywatny plik. Test pojedynczego przebiegu: dopisz `--once`. `--lookback-days 90` określa długość okna. Kolektor powinien najpierw utworzyć i zmigrować bazę. Wyniki i ewentualne błędy pojawiają się w logu procesu; `--once` zwraca niezerowy kod w razie błędu. Zmiany JSON są wczytywane przed każdym przebiegiem; plik należy zapisywać atomowo, np. przez zapis pliku tymczasowego i zastąpienie docelowego.

## Jawne metadane

Nie ma automatycznego łączenia zawodników po nazwie: kolektor nie dostarcza potwierdzonego, stabilnego identyfikatora osoby. Każdy występ `run_id` wymaga ręcznego przypisania stałego, niejawnego `driver_id` i czasu potwierdzenia. Tę samą osobę trzeba w kolejnych występach oznaczać tym samym identyfikatorem. Nie należy używać imion ani danych osobowych jako `driver_id`; przechowuj JSON i bazę poza katalogiem publicznym i repozytorium. Wpis bez potwierdzenia jest pomijany.

Przykładowy plik `metadata.json`:

```json
{
  "sessions": {
    "session-id-z-bazy": [
      {"configuration":"indoor", "direction":"normal", "run_type":"race", "known_at":"2026-11-30T17:40:00Z"}
    ]
  },
  "runs": {
    "run-id-z-bazy": [
      {"driver_id":"driver-001", "known_at":"2026-11-30T17:45:00Z"}
    ]
  },
  "lap_exclusions": {}
}
```

Na początku wystarczy utworzyć plik o treści `{"sessions": {}, "runs": {}, "lap_exclusions": {}}`. Pusty plik daje brak prognoz opartych na zidentyfikowanych kierowcach. Aby zobaczyć identyfikatory w prywatnej konsoli Windows, z katalogu projektu uruchom:

```powershell
C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-integration\inspect_runs.py --db "C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-dane\top1.sqlite"
(Get-Date).ToUniversalTime().ToString('o')
```

Pierwsze polecenie wypisuje czas sesji, jej nazwę, `session_id`, `run_id`, nazwę kierowcy i dane gokarta. Drugie podaje bieżący czas UTC do `known_at`. Dla każdego zweryfikowanego występu skopiuj `run_id` jako klucz w sekcji `runs`, wpisz przydzielony osobie stały pseudonim `driver_id` i bieżący czas; powtórz po kolejnych sesjach. W sekcji `sessions` dodaj analogicznie `session_id` oraz potwierdzone wartości toru, kierunku i rodzaju, chyba że wszystkie te wartości ustalono już przez ustawienia zawodów lub korektę administratora. Zapisy i weryfikację może wykonać wyłącznie osoba mająca dostęp do danych. Nie wysyłaj wyniku listowania publicznie.

`known_at` to rzeczywista chwila potwierdzenia z oznaczeniem strefy, a nie czas sesji wybrany wstecz. Można dopisywać następne wersje w tablicy. Czas potwierdzenia nie może być fałszywie cofany: prowadziłoby to do przecieku informacji w testach historycznych. W razie błędnego przypisania dodaj następną wersję z nowym `known_at`; pusta wartość `driver_id` wycofuje wcześniejsze przypisanie. Jednorazowy obiekt zamiast tablicy również jest akceptowany.

Identyfikatory występów i sesji można sprawdzić lokalnie przez SQLite, np. `SELECT session_id, run_id, driver_name, kart_number, kart_type FROM runs ORDER BY session_id, run_id;`. Imię jest jedynie pomocą dla administratora podczas ręcznej weryfikacji; samo podobieństwo nazw nie jest dowodem tożsamości. Identyfikatory wewnętrzne i przypisania są prywatne. `configuration` to `indoor`/`outdoor`, `direction` to `normal`/`reverse`, a `run_type` to `race`/`training`/`qualifying`. Wersje sesji mogą też pochodzić z ustawień zawodów i lokalnych korekt administratora `session_corrections`; wygrywa najnowszy znany wpis, a przy identycznym czasie korekta ma pierwszeństwo. Wartość `unknown` blokuje użycie danej sesji. Korekta powoduje przeliczenie także poprzedniej grupy. Opcjonalne `lap_exclusions` przyjmuje dla `run_id` listę obiektów `{"lap_number": 2, "known_at": "...Z", "reason": "..."}`.

## Warunki i ograniczenia

* Sesja musi być zakończona i mieć `boundary_quality=observed`. Wymagane są potwierdzone SR5, numer i identyfikator gokarta, pomierzone czasy oraz potwierdzone tożsamości. Gdy Racefacer nie dostarczy tych pól, identyfikacja sesji będzie niepewna albo brak jej rodzaju/kierunku, ranking nie powstanie z tych danych. Sam czas 37 lub 46 sekund nie ustala konfiguracji.
* Wyniki są rozdzielone według konfiguracji, kierunku i rodzaju sesji. Model wymaga odpowiedniej liczby występów, kierowców, sesji i połączeń między gokartami; `no_data`, `insufficient_data` i `fit_failed` są poprawnymi komunikatami, a nie rankingiem. Przedziały modelu nie są zweryfikowaną skutecznością prognozy.
* Prognoza powstaje w czasie faktycznego obliczenia; jeżeli kolejna sesja zdążyła się rozpocząć, nie można jej traktować jako prognozy wykonanej przed tą sesją. Nie zapewniono tu automatycznego historycznego backtestu ani UI do potwierdzania tożsamości.
* Wpisy obliczeń i kolejka są trwałe, a powtarzanie niezmienionego przebiegu nie duplikuje publikacji. Dane osobowe i surowe okrążenia nie są dodawane do prognozy, jednak lokalny plik i baza zawierają dane prywatne. Nie umieszczaj ich w chmurze publicznej, logach ani repozytorium.
* Po wykryciu przez kolektor konfliktu synchronizacji proces wstrzymuje dopisywanie prognoz i zgłasza błąd. Po wyjaśnieniu konfliktu według instrukcji kolektora wznawia pracę automatycznie. Nie należy kasować blokady bez uzgodnienia stanu lokalnego i serwera.

Testy: z katalogu `C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\top1-integration` uruchom `C:\Users\asad\Documents\Codex\2026-11-29\p\outputs\.venv\Scripts\python.exe -m unittest discover -s tests -v`.
