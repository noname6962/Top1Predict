# Plan techniczny: analiza offline wyścigów endurance

## 1. Cel i zakres

Zbudować osobną aplikację z interfejsem graficznym do analizy po wyścigu. Użytkownik wprowadza dane zespołów i listę gokartów jednego zespołu w tabelach, a następnie importuje pliki MHT z zapisami Racefacer. Aplikacja odtwarza gokarty zespołów w kolejnych stintach, przypisuje kierowcę i gokart do okrążeń oraz pokazuje analizę kierowców i gokartów.

Aplikacje offline i live są osobnymi bytami, ale korzystają z **jednego wspólnego silnika analitycznego**. Zmiana algorytmu w silniku ma być dostępna obu aplikacjom po aktualizacji zależności, bez kopiowania implementacji. Offline nie wymaga uruchomienia aplikacji live, serwera ani dostępu do internetu po instalacji.

Zakres pierwszej wersji obejmuje endurance. Tryb offline dla klasycznych wyścigów pozostaje **TBC**: można zarezerwować miejsce w wyborze trybu, ale nie obiecywać jego działania.

### Aktualny stan projektu i założenie architektoniczne

W udostępnionym katalogu znajduje się puste repozytorium Git bez commitów. Technologia i architektura istniejącej aplikacji live nie są znane. Poniższy stos jest **propozycją dla nowej implementacji**, a nie opisem obecnego kodu. Pierwszym krokiem wdrożenia jest uzyskanie dostępu do kodu live i weryfikacja integracji; jeżeli używa innego języka lub posiada wartościowy silnik, wybór wspólnej granicy integracji należy dostosować do rzeczywistego stanu przed implementacją.

## 2. Proponowany stos technologiczny

| Obszar | Propozycja | Uzasadnienie |
|---|---|---|
| Język | Python 3, wersja ustalona po sprawdzeniu projektu live | Wspólny model danych, parsery i obliczenia bez duplikacji logiki. |
| GUI desktop | PySide6 / Qt | Natywne okna, edytowalne tabele, kreator kroków oraz przeciąganie plików. |
| MHT/MHTML | Standardowy moduł `email` do MIME + `lxml` do HTML | Odczyt lokalnego archiwum i tabel bez renderowania strony ani wykonywania skryptów. |
| Obliczenia | Python; `numpy` tylko jeśli rzeczywiście potrzebny | Jeden silnik z jednoznacznymi zasadami filtrowania i agregacji. |
| Dane lokalne | SQLite przez `sqlite3` i katalog plików źródłowych | Samodzielna praca bez sieci, zapis wydarzeń i korekt. |
| Wykresy | Qt Charts / PySide6, po sprawdzeniu dostępności w wybranej dystrybucji | Wykresy tempa i porównań zintegrowane z aplikacją. |
| Testy | `pytest`, a dla wybranych przepływów GUI `pytest-qt` | Testy obliczeń, importu oraz krytycznych interakcji. |
| Jakość kodu | `ruff`, kontrola typów `mypy` lub `pyright` | Spójny styl i kontrola kontraktów między modułami. |
| Dystrybucja | PyInstaller, początkowo Windows x64 | Uruchamianie samodzielnej aplikacji bez ręcznej instalacji Pythona. |

Wersje Pythona i bibliotek należy przypiąć w repozytorium po audycie istniejącego kodu. Przed dystrybucją sprawdzić warunki licencji Qt/PySide i bibliotek oraz sposób dołączania ich do pakietu. Jeśli live nie jest napisany w Pythonie, nie zakładać, że może bezpośrednio zaimportować bibliotekę: najpierw porównać przeniesienie wspólnego silnika do zgodnego języka z lokalnym procesem/usługą i stabilnym kontraktem IPC. W obu wariantach istnieje jedna implementacja analizy; sposób integracji jest decyzją po audycie.

## 3. Proponowana architektura

```text
 Aplikacja offline: GUI desktop             Aplikacja live: obecny interfejs
             │                                        │
  kreator / korekty / raporty                 adapter bieżących danych
             │                                        │
  import MHT / dane z tabel                           │
             └───────────────┬────────────────────────┘
                             ▼
             Wspólny silnik analityczny
   modele → walidacja → klasyfikacja → metryki → wyniki
                             ▲
     osobny moduł endurance: rotacja i przypisanie stintów
```

Proponowany podział katalogów, jeżeli audyt potwierdzi stos Python:

```text
apps/
  offline/                  # okna, kreator, raporty i zapis lokalny
  live/                     # istniejąca aplikacja lub cienki adapter do niej
packages/
  analysis_core/            # wspólne modele, walidacja, metryki i analiza
  endurance/                # rotacja, stinty i reguły endurance
  racefacer_import/         # MHT → wspólny model danych
tests/
  fixtures/                 # zanonimizowane, możliwe do rozpowszechniania próbki
  unit/ integration/ gui/
```

Wspólny silnik nie zależy od GUI, SQLite ani formatu MHT. Otrzymuje ujednolicone dane oraz ustawienia, zwraca wyniki, ostrzeżenia i informacje o pochodzeniu danych. Adapter live dostarcza ten sam model, ale dane częściowe i aktualizowane w czasie rzeczywistym; offline dostarcza dane z importu i zatwierdzone korekty. Reguły dostępne tylko w endurance muszą być jawnie włączane, aby nie zmieniały zachowania innych typów wyścigów.

## 4. Przepływ w GUI

### Ekran startowy

- Utworzenie wydarzenia offline lub otwarcie wcześniej zapisanego wydarzenia.
- Suwak **Endurance**. Po włączeniu otwiera się kreator endurance; klasyczne wyścigi pozostają oznaczone jako TBC.
- Nazwa wydarzenia i data są możliwe do wpisania lub zmiany; nazwa wykryta w MHT może być podpowiedzią.

### Krok 1 — zespoły

Edytowalna tabela z dokładnie trzema kolumnami:

| Nazwa zespołu | Nr zespołu | Gokart w ostatnim stincie |
|---|---:|---:|

Dodawanie i usuwanie wierszy, wklejanie wielu wierszy ze schowka oraz czytelne wskazanie błędnych komórek. Numer zespołu określa kolejność zmian, a nie aktualną pozycję w wyścigu. Walidacja: wymagane wartości, dodatnie numery, unikalne numery zespołów i gokarty z ostatniego stintu; nazwy nie mogą być puste. Przed dalszym krokiem użytkownik rozwiązuje błędy uniemożliwiające jednoznaczną rekonstrukcję. Liczba gokartów w modelu = liczba zespołów + 1.

### Krok 2 — kolejne gokarty jednego zespołu

Jedna edytowalna tabela z numerami gokartów w kolejności chronologicznej, od pierwszego do ostatniego stintu; numer stintu może być wyświetlany automatycznie. Dodawanie/usuwanie wierszy i wklejanie listy. Aplikacja identyfikuje zespół po zgodności ostatniego numeru z tabelą z kroku 1 i pokazuje jego nazwę do kontroli. Jeżeli nie ma dokładnie jednego dopasowania, powrót do danych i korekta. Cała lista jest następnie sprawdzana z wynikiem rotacji.

Nie wymagać żadnego z dwóch plików Excel: ich zawartość została zastąpiona tabelami GUI.

### Krok 3 — import MHT

Obszar **przeciągnij i upuść pliki MHT/MHTML** oraz przycisk wyboru wielu plików. Jeden plik odpowiada jednemu zespołowi. Lista importu pokazuje nazwę pliku, rozpoznany zespół, liczbę okrążeń, wynik walidacji i możliwość usunięcia pliku. Zespół dopasowuje się po nazwie z możliwością ręcznego przypisania przy różnicach nazw. Nie wolno po cichu przypisać dwóch plików temu samemu zespołowi. Wyświetlić brakujące zespoły, uszkodzone pliki i problematyczne formaty.

### Krok 4 — kontrola rekonstrukcji

- Tabela **zespół × stint** z gokartami oraz widok okrążeń z kierowcą, typem okrążenia, stintem i gokartem.
- Lista wykrytych zmian i pit stopów, z czasem, różnicą względem lokalnego tempa oraz poziomem pewności.
- Ręczne korekty granicy stintu, klasyfikacji okrążenia, przypisania kierowcy/gokarta i dopasowania pliku; po korekcie natychmiastowe przeliczenie zależnych wyników.
- Czytelne błędy blokujące oraz ostrzeżenia. Bez pełnej liczby MHT można pokazać wyniki częściowe dla dostępnych zespołów, z widoczną informacją o brakach. Nierozstrzygnięte przypisania gokartów lub granice stintów muszą być oznaczone jako nieznane — nie wolno przedstawiać ich jako pewnych.

### Krok 5 — wyniki

Widoki: **Wydarzenie**, **Kierowcy**, **Stinty**, **Gokarty** i szczegóły okrążeń. Filtrowanie po zespole, kierowcy, stincie i gokarcie; przejście od wyniku do okrążeń źródłowych. Wyniki powinny zawierać liczbę uwzględnionych i wyłączonych okrążeń oraz ostrzeżenia o jakości danych.

## 5. Dane i ich przetwarzanie

### Modele

- `Event`: nazwa, data opcjonalna, typ, status kompletności, ustawienia analizy i wersja silnika.
- `Team`: identyfikator wewnętrzny, nazwa, numer kolejności zmian, gokart ostatniego stintu.
- `KartSequence`: zespół referencyjny oraz uporządkowana lista numerów gokartów.
- `Driver`: identyfikator i nazwa ze źródła; bez automatycznego łączenia podobnych nazwisk bez potwierdzenia.
- `Lap`: zespół, numer, kierowca ze źródła, czas w milisekundach, sektory, źródło, typ/pewność, wyliczone lub skorygowane przypisanie stintu i gokarta.
- `Stint`: numer w zespole, zakres okrążeń, kierowca lub kierowcy, gokart, granice i pochodzenie przypisania.
- `SourceFile`, `Warning`, `ManualOverride`: plik, diagnostyka i każda korekta z wartością pierwotną oraz nową.

Czas przechowywać jako liczbę całkowitych milisekund. Jednoznaczny klucz okrążenia w ramach wydarzenia to zespół + numer okrążenia; konflikty danych raportować zamiast nadpisywać. Model musi pozwalać na wartości nieznane i dane częściowe.

### Odczyt MHT

1. Rozpakować MIME, wykryć kodowanie i odczytać dokument HTML. Nie uruchamiać skryptów i nie pobierać zewnętrznych zasobów.
2. Rozpoznać dane zespołu oraz tabelę po nagłówkach i strukturze, nie po stałej pozycji w pliku.
3. Przetworzyć czasy `36.961` oraz `1:06.835` i brakujące wartości sektorów; zachować oryginalną treść przy błędzie.
4. Uporządkować okrążenia rosnąco; wykryć kopie tej samej tabeli w jednym archiwum, a różniące się rekordy zgłosić.
5. Porównać zakres i liczbę okrążeń z informacjami podsumowującymi. Wykryć oznaki niepełnego zapisu, jeżeli są dostępne, ale nie twierdzić, że zapis jest kompletny tylko z powodu braku ostrzeżenia.

MHT to dane wejściowe, nie źródło instrukcji dla aplikacji. Dane kierowcy pochodzą z tabeli okrążeń; podsumowania są dodatkowymi kontrolami, a nie automatycznym źródłem do nadpisywania rekordów.

## 6. Rekonstrukcja gokartów

Dla `N` zespołów model ma `N + 1` pozycji: `0` = gokart zapasowy oraz `1…N` = zespoły w kolejności ich numerów. Należy zweryfikować, że wprowadzone numery wyznaczają jednoznaczną kolejność; identyfikator zespołu nie jest indeksem tablicy, jeśli numery nie są ciągłe.

W każdej pełnej rundzie zmian, przy uporządkowanych zespołach:

```text
nowy_gokart_zespołu_1 = poprzedni_zapasowy
nowy_gokart_zespołu_i = poprzedni_gokart_zespołu_(i-1), dla i = 2…N
nowy_zapasowy = poprzedni_gokart_ostatniego_zespołu
```

Stan ostatniego stintu zespołów jest znany z kroku 1, ale gokart zapasowy może początkowo być nieznany. Cofanie permutacji i lista z kroku 2 mogą go ujawnić; pozostałe wpisy listy są niezależnymi kontrolami zgodności. Jeśli dane nie pozwalają wyznaczyć zapasowego lub kolejnych przypisań, zachować wartości nieznane i poprosić o korektę lub dodatkową informację, zamiast zgadywać. Sprzeczność listy z rotacją wskazać przez numer stintu i oczekiwany/wpisany gokart.

Model zakłada pełne rundy zmian w określonej kolejności. Awaria, zamiana poza kolejnością lub nierówna liczba zmian wymaga ręcznego oznaczenia wyjątku; nie przenosić automatycznie niepewnego przypisania na dalsze stin­ty bez ostrzeżenia. Kolejność zmian jest regułą organizacyjną — same czasy okrążeń poszczególnych zespołów nie muszą dostarczać wspólnego zegara pozwalającego niezależnie potwierdzić faktyczną kolejność.

## 7. Wykrywanie zdarzeń i przypisywanie okrążeń

- Szacować typowe tempo z mediany poprawnych pobliskich okrążeń; zabezpieczyć przypadki małej próbki i lokalnie zmiennego tempa.
- Kandydat zmiany gokarta/kierowcy: okrążenie około 30 s wolniejsze od lokalnego tempa. Zmiana nazwiska w pobliżu zwiększa pewność, ale nie jest warunkiem koniecznym: kolejny stint może przejechać ten sam kierowca.
- Kandydat pit stopu: około 10–25 s wolniej od lokalnego tempa. Przedziały są ustawieniami analizy, a nie nieomylną klasyfikacją; wartości graniczne i zdarzenia mieszane oznaczać do kontroli.
- Nie wymagać minimalnej liczby pit stopów. Ich wykrywanie służy oznaczeniu i wyłączeniu takich okrążeń z porównań tempa.
- Domyślna propozycja: okrążenie zmiany należy do kończącego stintu i kierowcy ze źródła, następne do nowego stintu. Fizyczny moment zmiany gokarta w obrębie tego okrążenia może być nieznany. Okrążenie zmiany oznaczyć jako mieszane/wyłączone z porównań tempa; użytkownik może skorygować granicę.
- Zwykły pit stop nie tworzy automatycznie nowego stintu. Zmiana, pit stop, okrążenie startowe, błędne lub inne odstające okrążenie są oznaczane i domyślnie wyłączane z porównań tempa. Widok pozwala sprawdzić i zmienić decyzję.
- Brak pewności co do liczby zmian lub przypisania gokarta skutkuje statusem nieznanym/ostrzeżeniem, nie arbitralnym dopasowaniem numeru stintu.

## 8. Silnik analizy

Wszystkie aplikacje używają tej samej implementacji obliczeń i tej samej definicji metryk. Dane wejściowe i ustawienia są jawne, a wyniki deterministyczne dla tej samej wersji silnika.

### Kierowca — per event i per stint

Dla całego wydarzenia oraz osobno dla każdego stintu: liczba stintów i okrążeń, liczba okrążeń uwzględnionych w tempie, najlepszy poprawny czas, mediana, średnia i miara regularności, np. rozstęp międzykwartylowy. W widoku stintu dodatkowo zakres okrążeń, gokart i zdarzenia. W widoku eventu dodatkowo używane gokarty i porównanie jego stintów.

### Gokart

Liczba stintów, kierowców i uwzględnionych okrążeń; najlepszy czas, mediana i rozrzut tempa per stint oraz zbiorczo. Pokazać również porównanie z innymi gokartami dla tych samych kierowców, jeśli dane na to pozwalają. Liczebność próby i różnice warunków muszą być widoczne: wynik opisuje obserwowane tempo, a nie udowodniony efekt techniczny gokarta. Przy zbyt małej liczbie danych pokazać brak wiarygodnej oceny, a nie sztuczną precyzję.

Dokładne progi liczebności, sposób agregacji i ewentualne bardziej zaawansowane porównania ustalić na danych z kilku pełnych wydarzeń; nie ukrywać tych ustawień przed użytkownikiem. Nie mieszać bez oznaczenia metryk z różnych wersji silnika.

## 9. Zapis, prywatność i odporność

- SQLite przechowuje wydarzenia, modele, ustawienia, wyniki i korekty; źródłowe MHT mogą być kopiowane do lokalnego katalogu wydarzenia, z jasną informacją dla użytkownika.
- Zachować oryginalne wartości, wersję parsera i silnika oraz źródło zmian. Ponowne przeliczenie nie usuwa ręcznych korekt bez wyraźnej decyzji użytkownika.
- Parsowanie i przeliczanie uruchamiać poza wątkiem GUI; pokazać postęp, błąd oraz możliwość powrotu do kreatora.
- Ograniczyć rozmiar i liczbę plików w sposób konfigurowalny; obsłużyć błędny MIME, brak HTML, nietypowe kodowanie oraz nieobsługiwany format bez zamknięcia aplikacji.
- Przechowywanie, analiza i przegląd wyników odbywają się lokalnie. Dane nie są wysyłane do usług zewnętrznych w ramach tej funkcji.

## 10. Etapy wdrożenia

1. **Audyt projektu live:** ustalić stos, istniejące definicje metryk, sposób pozyskania danych i granicę integracji; zdecydować o technologii wspólnego silnika oraz pakietowaniu.
2. **Kontrakt i testy danych:** ustalić modele, jednostki czasu, wersjonowanie oraz próbki testowe; opisać istniejące zachowanie live, aby nie wprowadzić regresji.
3. **Wspólny silnik:** wydzielić istniejące obliczenia albo utworzyć jeden moduł zgodny z audytem; podłączyć adapter live i sprawdzić zgodność wyników przed zmianą zachowania.
4. **Logika endurance:** wprowadzić permutację gokartów, walidację, wykrywanie zdarzeń, niepewność i korekty.
5. **Importer MHT:** parsowanie, identyfikacja zespołów, deduplikacja, walidacja i diagnostyka plików.
6. **GUI offline:** kreator, import drag-and-drop, kontrola danych, widoki analizy, zapis i ponowne otwieranie wydarzenia.
7. **Weryfikacja i dystrybucja:** testy jednostkowe, integracyjne i GUI, porównanie z ręcznie zweryfikowanym wydarzeniem oraz przygotowanie pakietu Windows.

## 11. Kryteria odbioru i przypadki testowe

1. Użytkownik wprowadza zespoły i listę gokartów w GUI bez plików Excel, przeciąga wiele plików MHT lub wybiera je przyciskiem, zatwierdza dane i otrzymuje raport.
2. Dla przykładowych danych jest 11 zespołów i 12 gokartów; lista `10, 18, 17, 5, 2, 8, 14, 13` zostaje przypisana do BRACING. Gokart zapasowy na koniec to `14`; dla TOP1 R kolejność ośmiu stintów to `22, 7, 21, 9, 10, 18, 17, 5`.
3. Przykładowy MHT TOP1 R daje 359 unikalnych okrążeń mimo trzech kopii tabeli w archiwum. Czasy minutowe są poprawnie parsowane. System wskazuje siedem kandydatów na zmianę i cztery kandydaty na pit stop, pod warunkiem domyślnych progów dobranych do tego przykładu.
4. Różnica między sumą okrążeń w podsumowaniu kierowców a tabelą, a także możliwy niepełny zapis wyścigu, są pokazane jako diagnostyka, bez cichej zmiany danych.
5. Testy obejmują brak gokarta zapasowego, niejednoznaczną sekwencję, nieciągłe i zdublowane numery zespołów, niezgodne dane, niepełną liczbę MHT, błędne czasy i różne kodowania.
6. Testy obejmują ponowny stint tego samego kierowcy, pit stop bez zmiany kierowcy, zmianę przy nietypowym czasie, wyjątek w kolejności zmian, ręczną korektę i ponowne przeliczenie.
7. Przypadki z za małą liczbą okrążeń lub nieznanym gokartem nie generują pozornie pewnego rankingu. Korekty i wyniki przetrwają zamknięcie i ponowne otwarcie aplikacji.
8. Aplikacja offline działa bez internetu i bez uruchomionej aplikacji live. Testy kontraktowe potwierdzają, że te same znormalizowane dane i ustawienia dają te same metryki we wspólnym silniku dla obu adapterów.

## 12. Decyzje do potwierdzenia przed finalizacją reguł

1. Czy w praktyce zawsze występują pełne rundy zmian w kolejności numerów zespołów oraz ta sama liczba stintów? Jak dokumentowane są wyjątki i awarie?
2. Czy przyjąć opisane wyżej domyślne przypisanie okrążenia zmiany do stintu kończącego kierowcy?
3. Gdzie znajduje się kod aplikacji live i jaką ma technologię? Od tego zależy ostateczna integracja wspólnego silnika i dobór stosu.

## 13. Dane odniesienia

Plan bazuje na przykładach przekazanych 30.11.2026: `zespoly.xlsx`, `numery-gokartow.xlsx` i `Live Timing (5).mht`. Pliki Excel służyły do analizy formatu i przykładowej rotacji; docelowy przepływ użytkownika zastępuje je tabelami w GUI. Przykładowy MHT wygląda na zapis przed końcem wyścigu, dlatego nie stanowi dowodu, że wszystkie dane końcowego wydarzenia są dostępne.
