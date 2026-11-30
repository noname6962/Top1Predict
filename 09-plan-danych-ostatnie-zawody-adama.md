# Plan zebrania danych z ostatnich zawodów Adama

## Cel i zakres

Zebrać wszystkie dostępne czasy wszystkich okrążeń wszystkich kierowców i gokartów w sesjach ostatnich zakończonych zawodów TOP1 Karting, w których uczestniczył Adam Zawisza. Dane mają umożliwić odtworzenie zawodów w kolejności sesji oraz sprawdzenie, jak dobrze model przewidywał różnice między gokartami w kolejnych przejazdach.

Jednostką zakresu jest sesja, w której uczestniczył Adam. Dla każdej takiej sesji zbieramy **całą jej stawkę**, łącznie z kierowcami, którzy nie ukończyli przejazdu. Do zbioru wchodzą treningi oficjalne, kwalifikacje i finał Adama, jeżeli są dostępne w historii i należą do tego dnia zawodów. Inne sesje tego samego dnia bez Adama rejestrujemy w spisie jako poza zakresem. Odróżniamy trening oficjalny od rekreacyjnej jazdy na podstawie opisu lub harmonogramu, a przypadek niejasny oznaczamy do wyjaśnienia.

## 1. Ustalenie ostatnich zawodów

1. Otworzyć [historię sesji Adama w RaceFacer](https://www.racefacer.com/pl/profile/adam.zawisza/sessions). Jeśli strona przekierowuje do Race.ART, skorzystać z dostępnego widoku profilu po zalogowaniu. Race.ART podaje, że wyniki z RaceFacer są dostępne w nowym serwisie. [Informacja Race.ART](https://race.art/en)
2. Przejrzeć najnowsze pozycje profilu, łącznie z kolejnymi stronami listy. Dla każdej kandydatki sprawdzić tor, datę, godzinę i oznaczenie zawodów lub etapu. Wybrać najpóźniejsze **zakończone zawody TOP1 z udziałem Adama**, a nie automatycznie jego ostatnią dowolną jazdę.
3. Potwierdzić rundę w opisie sesji, harmonogramie lub na stronie zawodów Sodi. Zapisać datę, nazwę, kategorię, źródła i moment sprawdzenia. Jeżeli ostatniej rundy nie da się jednoznacznie potwierdzić, pozostawić wybór jako nierozstrzygnięty i zebrać dostępne informacje do wyjaśnienia.
4. Wykonać pełny spis wszystkich sesji Adama dla wybranej rundy, przeglądając całą listę na tę datę. Zapisać godzinę lokalną i UTC, nazwę sesji, etap, link lub identyfikator źródła oraz obecność Adama. Odnotować pozycje, których nie można otworzyć.

W obecnej próbie automatyczny odczyt podanego profilu nie zwrócił treści. Wcześniejszy dostęp HTTP zatrzymał się na weryfikacji Cloudflare. **Data ostatnich zawodów i dostępność szczegółowych okrążeń pozostają do sprawdzenia po uzyskaniu dostępu do widoku.**

## 2. Sprawdzenie, jakie szczegóły są dostępne

Najpierw otworzyć jedną kwalifikację lub finał i sprawdzić, czy widok sesji zawiera:

- listę wszystkich uczestników, również nieukończonych przejazdów;
- numer gokarta przypisany do każdego przejazdu i ewentualną zmianę kierowcy lub gokarta;
- numer i czas każdego okrążenia każdego uczestnika, a także sektor lub flagę przejazdu, jeżeli występują;
- stabilny identyfikator sesji i przejazdu, datę oraz godzinę;
- paginację, zwijane szczegóły, osobne zakładki lub raport do pobrania.

Zapisać faktyczny sposób dostępu i zakres pól. Preferować dostępny eksport wyników lub widok szczegółów sesji. Jeśli strona wymaga logowania lub rozwiązania weryfikacji, dostęp uzyskuje uprawniony użytkownik w normalnym przepływie serwisu. Nie zapisywać hasła ani kodów logowania w zbiorze. Gdy szczegóły nie są dostępne, sprawdzić udostępniony raport lub eksport od toru i odnotować źródło. Odczyt historii Adama wskazuje sesje do zebrania, ale kompletność stawki trzeba potwierdzić w szczegółach każdej z nich.

## 3. Zebranie danych wszystkich uczestników

Dla każdej pozycji spisu w kolejności czasu:

1. Otworzyć szczegóły i zapisać oryginalny raport, dane źródłowe albo inny wierny zapis udostępnionego widoku. Zachować link, identyfikator i czas pobrania. Otworzyć wszystkie strony oraz sekcje zawierające uczestników i okrążenia.
2. Zebrać wszystkie wiersze uczestników, ich identyfikatory źródłowe, nazwy lub pseudonimy, numery gokartów, liczbę okrążeń i pozycję, jeśli występuje. Nazwisko samo w sobie nie jest trwałym identyfikatorem. Nie łączyć automatycznie różnych osób o identycznej nazwie.
3. Dla każdego uczestnika zebrać **każdy dostępny numer okrążenia i jego czas**, łącznie z wolnymi, wyjazdowymi, pit-stopami i okrążeniami z nieukończonych przejazdów. Zbiór pierwotny przechowuje oryginalne wartości. Flagi wykluczeń do modelu powstają osobno, z powodem.
4. Zachować powiązanie sesja → przejazd → kierowca → gokart → okrążenie. Przy zmianie gokarta lub kierowcy zapisać dostępne przedziały okrążeń. Jeśli źródło nie pozwala przypisać części czasu do właściwego gokarta, oznaczyć ją jako niepewną.
5. Czasy przekonwertować do całkowitych milisekund, zachowując oryginalny zapis i jednostkę. Brakujący czas pozostałby pusty z przyczyną braku. Wyniku nie odtwarzamy na podstawie średniej, najlepszego okrążenia ani łącznego czasu.
6. Dla każdej pozycji zapisać pochodzenie, datę pobrania, źródłowy identyfikator oraz status dostępności. Powtórny import tej samej sesji musi rozpoznawać istniejące rekordy i sygnalizować różnice w źródle.

Klasa gokarta w sesjach Adama wynosi **SR5** zgodnie z informacją użytkownika. Dla pozostałych uczestników zapisać klasę źródłową, jeśli jest widoczna. Jeśli przyjęcie SR5 dla całej sesji wynika z kategorii zawodów lub innego potwierdzonego kontekstu, odnotować to źródło.

## 4. Konfiguracja i kierunek toru

- Zapisać `indoor`, `outdoor` lub `nieustalony` oraz `normal`, `reverse` lub `nieustalony` jako osobne pola sesji.
- Jako wskazówkę w rozpoznawaniu nitki wykorzystać przekazane przez użytkownika czasy około **37 s indoor i 46 s outdoor**. Sprawdzić tempo kilku prawidłowych okrążeń i kierowców, a przypadki graniczne pozostawić do weryfikacji.
- Kierunek potwierdzić dla konkretnej rundy w opisie zawodów lub komunikacie organizatora, np. w [podanym przykładzie strony rundy Sodi](https://www.sodiwseries.com/en-gb/races/top1-karting/wlk-sprint-90kg-runda-xv-144562.html), jeżeli okaże się ona właściwą rundą. Zapisać link i treść lub pole stanowiące podstawę oznaczenia. Sama data nie dowodzi kierunku wcześniejszego treningu.
- Zapisać, kiedy informacja o konfiguracji była dostępna. Dzięki temu test modelu przed sesją może korzystać tylko z ustawień znanych w tym momencie.

## 5. Struktura i przechowywanie

Przygotować prywatny zestaw w SQLite, zgodny z kontraktem kolektora. Dane pierwotne utrzymywać osobno od poprawionych i przetworzonych wyników.

| Zbiór | Wymagane pola |
|---|---|
| **Spis sesji** | Zawody, data i godzina, identyfikator źródła, etap, udział Adama, liczba uczestników według źródła, status dostępu i link. |
| **Przejazdy** | Sesja, źródłowy identyfikator przejazdu, kierowca, numer i identyfikator gokarta, liczba okrążeń według źródła, status ukończenia. |
| **Okrążenia** | Przejazd, numer, czas w ms, oryginalna wartość, dostępne sektory i flagi, status poprawności i źródło. |
| **Zdarzenia i korekty** | Zmiana kierowcy lub gokarta, pit-stop i inne dostępne zdarzenia. Korekta zawiera autora, czas, poprzednią wartość, nową wartość i powód. |
| **Rejestr źródeł i braków** | Adres lub raport, czas pobrania, zakres dostępnych pól, przyczyny braków, liczniki kontroli i status weryfikacji. |

Obecny kolektor SQLite może wymagać migracji do zapisania historycznych identyfikatorów, sektorów, powiązania ze źródłem i segmentów przejazdu. Migrację należy przygotować tak, aby nie zmieniała istniejących zapisów live. Ponowny import nie może podwajać przejazdów, a konflikt czasu musi trafić do ręcznego rozstrzygnięcia.

## 6. Kontrola kompletności

Wygenerować tabelę kontrolną osobno dla każdej sesji i każdego kierowcy:

| Kontrola | Co porównujemy |
|---|---|
| Liczba sesji | Wszystkie pozycje Adama z wybranej rundy w spisie z sesjami zaimportowanymi. |
| Liczba kierowców | Liczbę uczestników widocznych w pełnym raporcie sesji z liczbą zaimportowanych przejazdów. |
| Liczba gokartów | Numery widoczne przy uczestnikach z numerami zapisanymi w bazie, z uwzględnieniem ewentualnych zmian. |
| Liczba okrążeń | Licznik w raporcie każdego przejazdu z numerami i czasami odczytanymi ze szczegółów. Wszelkie różnice wypisać jako luki. |
| Zgodność czasów | Próbkowo porównać czasy z oryginałem, a automatycznie sprawdzić format, duplikaty i błędne konwersje. |
| Chronologia | Zweryfikować kolejność rozpoczęcia i zakończenia oraz kolejność okrążeń. Przy braku godziny oznaczyć niepewność kolejności. |
| Tożsamość | Adam występuje w każdej sesji zbioru. Ewentualne dopasowania osób są poparte identyfikatorem lub potwierdzone ręcznie. |

Sprawdzić całą paginację i wszystkie szczegóły. Raport ma podawać liczbę pozycji według źródła, liczbę pobranych oraz konkretne braki. Wynik `kompletny` jest dopuszczalny dopiero po uzgodnieniu liczników dla wszystkich sesji i kierowców. Jeśli serwis pokazuje wyłącznie rekord lub podsumowanie, oznaczyć przejazd jako `dostępne podsumowanie, brak pełnych okrążeń`.

## 7. Przygotowanie do późniejszego testu modelu

Zachować surowy zbiór jako migawkę z datą i wersją, a dane do modelu generować oddzielnie. Sesje sortować według rzeczywistego czasu, a przed każdą sesją zapisywać prognozę z wyników znanych wcześniej. Dopiero po zapisaniu prognozy wolno dołączyć wynik ocenianej sesji do kolejnej iteracji. Później porównać przewidywaną różnicę gokartów z obserwacjami kierowców, którzy zmienili gokart, oraz z prostą metodą odniesienia. Jeżeli runda nie zapewnia dostatecznej liczby przesiadek, raport ma to pokazać zamiast deklarować trafność modelu.

Jeden dzień może pozwolić przetestować działanie całego procesu i ujawnić błędy. Ocena skuteczności na większej liczbie niezależnych porównań wymagałaby kolejnych danych. Kwalifikacje WLK przewidują dwa przejazdy na różnych gokartach, co może dostarczyć porównań, o ile szczegóły Q1 i Q2 są dostępne. [Regulamin WLK](https://zawody.top1karting.pl/regulamin.html)

## Rezultat i warunki odbioru

Efektem pracy będą prywatna baza sesji, przejazdów i okrążeń, zachowane źródła oraz raport kompletności z listą braków. Odbiór pełny wymaga potwierdzenia daty ostatnich zawodów i uzgodnienia wszystkich widocznych kierowców, gokartów oraz numerów i czasów ich okrążeń dla każdej sesji Adama. Gdy źródło nie udostępni wymaganych szczegółów, raport określi dokładnie, których danych brakuje i jakie źródło pozwoliłoby je uzupełnić.
