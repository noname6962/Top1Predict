# TOP1 — analiza offline endurance

Osobna aplikacja desktopowa do analizy po wyścigu. Dane i pliki MHT pozostają lokalnie. Klasyczne wyścigi offline nie są jeszcze obsługiwane.

Kod aplikacji znajduje się w katalogu `offline-endurance` repozytorium. Gotowy pakiet Windows jest budowany przez GitHub Actions: na stronie **Actions** wybierz ostatnie zakończone powodzeniem uruchomienie „Offline endurance - testy i pakiet Windows”, a następnie pobierz artefakt `TOP1-Offline-Windows`. Artefakty są przechowywane przez 90 dni; pobranie może wymagać zalogowania do GitHuba.

## Wydanie offline 0.5.1


W **Stinty → Balast 100 kg** odznacz **Uwzględniaj balast 100 kg w analizie tego wyścigu**, aby obliczyć tempo kierowców i gokartów bez korekty masy. Wszystkie zakwalifikowane stinty uczestniczą w obliczeniach. Nadal można sprawdzić kandydatów i ręcznie wskazać stint. Kliknij **Zapisz**, aby zachować ustawienie dla tego wydarzenia. Domyślnie korekta jest włączona.

- **Stinty → Balast 100 kg** pokazuje dla każdego zespołu, który stint najlepiej pasuje do przejazdu o 10 kg cięższego, drugi możliwy stint oraz różnicę między nimi. Skrót jest też na pulpicie.
- Aby wpisać potwierdzony stint, wybierz jego numer w kolumnie **Wybór 100 kg**. Pozostałe stinty zespołu otrzymują klasę 90 kg. Rankingi kierowców i gokartów przeliczają się po zmianie. **Zapisz** zachowuje wybór, a **Automatycznie** przywraca oszacowanie z tempa.
- W widoku **Stinty · skorygowane** kolumna **Wpływ balastu** pokazuje korektę w sekundach na okrążenie. Przy wskazaniu automatycznym jej wielkość zależy od tego, na ile dany stint pasuje do klasy 100 kg.

- **Przegląd** pokazuje liczebność danych, wykres różnic tempa i okrążenia wybranego stintu. Wybierz kierowców albo gokarty oraz grupę, najszybszy wynik lub konkretne odniesienie.
- **Kliknij punkt wykresu**, aby zobaczyć jego sektory, sąsiednie pomiary, powody kwalifikacji i źródłowy plik. Na wykresie można też użyć strzałek i klawisza Enter.
- W **Jakości danych** możesz ocenić sygnał, wyłączyć pojedyncze okrążenie z porównań lub przejść do korekty. Po zmianach kliknij **Zapisz**. Widok **Próba bez sygnału** pozwala również odnotować przeoczenie detektora.
- W widoku **Sieć porównań** komórki pokazują liczbę odrębnych stintów danej pary kierowca–gokart. W **Jakości modelu** są podane metoda przedziałów oraz wyniki przeliczeń po pominięciu poszczególnych stintów.


## Uruchomienie na Windows

Po pobraniu artefaktu ZIP rozpakuj go i uruchom `TOP1-Offline.exe`. Plik EXE oraz podkatalog `_internal` muszą pozostać razem. Ten wariant nie wymaga zainstalowanego Pythona ani internetu. Po samodzielnym zbudowaniu pakiet znajduje się w `dist\TOP1-Offline\TOP1-Offline.exe`.

### Uruchomienie ze źródeł

Wymagany jest Python 3.12 w wersji 64-bitowej. W tym katalogu uruchom `uruchom.bat` lub w terminalu:

```powershell
python app.py
```

Jeśli zależności nie są jeszcze zainstalowane, jednorazowo wykonaj (wymaga internetu tylko podczas instalacji):

```powershell
python -m pip install --target .deps -r requirements.txt
```

Można zamiast tego utworzyć środowisko wirtualne i zainstalować pakiety w nim. Po zainstalowaniu aplikacja działa bez internetu. Zależności w `.deps` nie są częścią repozytorium.

## Obsługa

1. Zostaw włączony tryb Endurance i wpisz nazwę wydarzenia.
2. Wpisz lub wklej do tabeli nazwy, numery zespołów i gokarty z ostatnich stintów. Numery zespołów wyznaczają kolejność zmian.
3. Wpisz lub wklej w kolejności gokarty wszystkich stintów jednego zespołu. Ostatni gokart identyfikuje zespół.
4. Przeciągnij pliki `.mht`/`.mhtml` lub wybierz je przyciskiem, a następnie sprawdź przypisanie plików do zespołów.
5. Sprawdź przypisane gokarty, ostrzeżenia i okrążenia. Progi postoju i zmiany można zmienić; korekty tabel są zapisywane. W kolumnie „Typ” dostępne są `normal`, `start`, `pit`, `change`, `suspicious`. Wpisanie numeru stintu w okrążeniu ustawia ten numer od wybranego okrążenia aż do kolejnej zmiany lub korekty.
6. Otwórz wyniki i zapisz wydarzenie przyciskiem **Zapisz**. Plik `.top1db` jest lokalną bazą SQLite i zawiera również oryginalne pliki MHT. Przycisk **Otwórz wydarzenie** przywraca dane i korekty.

W kroku kontroli zakładka **Warunki i synchronizacja** pozwala wpisać korektę czasu startu zespołów, wybrać szerokość okna porównania, pominąć pierwsze okrążenie po zmianie oraz oznaczyć okresy zdarzeń do opisu albo wyłączenia. W zakładce **Wykluczenia stintów** można wyłączyć pojedynczy stint i ponownie przeliczyć wynik. Wszystkie te ustawienia są zapisywane z wydarzeniem.

W wynikach menu boczne grupuje widoki według kierowców, gokartów, stintów i historii. Strzałka w nagłówku tabeli otwiera filtr wartości lub zakresu liczbowego. Filtry kolumn łączą się z wyszukiwaniem. W **Inne → Opcje analizy** można wykluczyć zespoły lub kierowców i przeliczyć wyniki. Wykluczenie nazwiska obejmuje wszystkie jego wystąpienia, również w innych zespołach. Ustawienia zapisują się w wydarzeniu.

Widoki **Kierowcy · skorygowane**, **Gokarty · skorygowane** i **Stinty · skorygowane** pokazują szacunki z uwzględnieniem wspólnego tempa, kierowcy i gokarta. Wybór odniesienia zapisuje się z wydarzeniem. W przygotowanym wyścigu jest nim średnia grupy, a w pliku bez zapisanej preferencji najlepszy dostępny wynik. Prawy przycisk myszy na wierszu pozwala wybrać inny punkt odniesienia; ujemna wartość oznacza wtedy szybsze tempo względem wybranego uczestnika. Przedziały są orientacyjne i nie obejmują wszystkich nieznanych czynników. Zakładki **Wspólne tempo**, **Porównania stintów**, **Sektory · surowe** i **Jakość modelu** pokazują kontekst, dane oraz ograniczenia. Historia analizuje zapisane wydarzenia osobno, bez zakładania, że identyczna nazwa kierowcy lub numer gokarta zawsze oznacza tę samą osobę lub pojazd. Zapisane ścieżki historii wymagają, by pliki nadal znajdowały się na tym komputerze.

Szczegóły metody, interpretacji i ograniczeń zawiera `DOKUMENTACJA_ANALIZY_PERFORMANCE.md`.

Kliknięcie nagłówka kolumny sortuje tabelę, a kolejne kliknięcie odwraca kierunek. Liczby i czasy są sortowane liczbowo. Tabela kolejnych gokartów pozostaje w porządku stintów, ponieważ kolejność wierszy stanowi dane wejściowe.

Analiza dla niepełnego zestawu plików jest częściowa. Zmiany i pit stopy są kandydatami ustalonymi na podstawie czasów — przed interpretacją wyników trzeba zweryfikować ostrzeżenia i granice stintów. W porównaniu tempa pomijane są start, pit stop, zmiana i okrążenia podejrzane. Przypisania nieznane są pozostawiane puste.

Błędne czasy sektorów, np. po zmianie kierowców, pojawiają się w części informacyjnej: pełny czas okrążenia pozostaje w analizie. Mniejsza liczba okrążeń zespołu może wynikać ze zdublowania i nie jest traktowana jako błąd. Aplikacja nie wymaga określonej liczby pit stopów; ich wykrywanie służy wyłączeniu odpowiednich okrążeń z porównania tempa.

Zmiana kierowcy widoczna między okrążeniami jest traktowana jako granica kolejnego stintu także wtedy, gdy czas zmiany nie mieści się w typowym zakresie. Takie przypadki są oznaczone do sprawdzenia. Wcześniej zapisane wydarzenia są ponownie przeliczane po otwarciu; zapisane ręczne korekty pozostają aktywne.

## Rozwój i testy

```powershell
python -m pip install --target .deps -r requirements-dev.txt
python run_tests.py
```

Aby ponownie zbudować pakiet Windows po zmianach w kodzie:

```powershell
$env:PYTHONPATH = (Resolve-Path .deps).Path
python -m PyInstaller --noconfirm TOP1-Offline.spec
```

`analysis_core` jest niezależnym od GUI modułem obliczeniowym, a `racefacer_import` jest adapterem formatu MHT. Repozytorium nie zawiera kodu aplikacji live, dlatego podłączenie jej do wspólnego silnika wymaga dostępu do tego kodu i nie zostało jeszcze wykonane. Szczegóły architektury i reguł znajdują się w `PLAN_TECHNICZNY_OFFLINE_ENDURANCE.md`.
