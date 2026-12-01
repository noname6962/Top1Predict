# Analiza performance endurance

## Dane i oś czasu

Analiza korzysta z czasów całych okrążeń, kierowcy, gokarta i przypisanego stintu. Liczy czas od startu przez sumowanie wszystkich okrążeń zespołu, również postojów i zmian, a następnie przypisuje środek okrążenia do okna czasu. Początek wyścigu wszystkich zespołów jest domyślnie wspólny i jest założeniem; użytkownik może wprowadzić korektę w sekundach. Jeśli brakuje pierwszego lub kolejnego okrążenia, nieznanej części osi czasu nie dopisuje się automatycznie. Daty zapisania MHT nie są czasami przejazdu okrążeń.

Okrążenia startowe, zmiany, pit stopy i inne oznaczone jako podejrzane są wyłączane z porównań tempa. Użytkownik może dodatkowo wyłączyć pierwsze okrążenie po zmianie, przedziały czasowe oraz wybrane stinty. Decyzje automatyczne i przypisania można zmienić w widoku kontroli. Wyłączenie normalnego okrążenia z modelu nie usuwa go ze źródła ani nie zmienia sumowania czasu.

Okno z danymi tylko jednego zespołu nie jest wykorzystywane do modelowania wspólnego tempa. Lista wyłączonych okrążeń i ostrzeżenia są dostępne w zakładce Jakość modelu. Niedokończone zapisy oraz nieznane przypisania mogą ograniczać dostępne porównania.

## Model wydarzenia

Podstawową obserwacją jest mediana poprawnych okrążeń dla danej kombinacji zespół–stint–kierowca–gokart w oknie czasu. Komórki mają równą wagę początkową, zamiast traktować każde kolejne okrążenie jako niezależną próbę. Model dopasowuje jednocześnie poziom bazowy oraz efekty kierowcy, gokarta i okna czasu. Efekty każdej kategorii są wycentrowane do zera względem uczestników danego wydarzenia; ujemna wartość efektu oznacza szybszy szacowany czas.

Tabele skorygowanych kierowców i gokartów przedstawiają różnice względem wybranego uczestnika; domyślnie jest nim najlepszy wynik z wystarczającymi danymi. Przedział i czułość dotyczą bezpośrednio różnicy obu efektów, z uwzględnieniem ich współzależności w modelu. Po ręcznym wyborze punktu odniesienia wartości ujemne oznaczają uczestników szybszych od niego. W historii punkt odniesienia dobiera się osobno dla każdego wydarzenia i kategorii; różne wydarzenia nie mają wspólnej skali.

Opcje wyników pozwalają wykluczyć zespoły i kierowców. Wspólna nazwa kierowcy obejmuje wszystkie jej wystąpienia. Okrążenia wykluczonej osoby są pomijane w wynikach, ale nadal liczą się do osi czasu pozostałych okrążeń zespołu. Dane źródłowe i korekty nie są usuwane, a ustawienia wykluczeń zapisują się w wydarzeniu i obowiązują przy przeliczeniu historii.

W bieżącej wersji stosowane są: regresja grzbietowa z parametrem 0,15, iteracyjne ważenie Huberem w celu ograniczenia wpływu wartości odstających oraz orientacyjny przedział wyliczany z błędu grupowanego po parze zespół–stint. Nie jest to pomiar przyczynowy ani pełny przedział uwzględniający wszystkie źródła błędu. Założenia, korekty, rotacja, przybliżony zegar, dobór okien i niezaobserwowane czynniki mogą istotnie wpłynąć na wynik. Nie należy traktować małych różnic jako pewnego rankingu.

Przed dopasowaniem sprawdzana jest spójność sieci kierowca–gokart oraz rząd macierzy modelu. Przy braku powiązań, zbyt małej próbie lub nieidentyfikowalności nie jest pokazywany ranking skorygowany. Dla pojedynczego kierowcy lub gokarta z mniej niż dwoma stintami, mniej niż dwoma różnymi partnerami porównania albo mniej niż ośmioma stintami w modelu wartości są ukrywane jako niewystarczające. Są to wstępne progi techniczne, nie gwarancja wiarygodności.

Ocenę jakości uzupełnia sprawdzian na maksymalnie sześciu oddzielnie pominiętych stintach. Do testu dopuszczane są tylko treningi, w których model pozostaje identyfikowalny. Aplikacja porównuje błąd modelu z błędem prostego punktu odniesienia — mediany danych treningowych. Czułość w tabeli to największa zmiana wyniku wśród tych kilku testów, a nie pełny test wszystkich stintów. Jeśli porównania nie da się wykonać, aplikacja to sygnalizuje.

Skorygowane tempo stintu jest medianą wartości komórek stint/okno, od której odjęto medianę oszacowanego wpływu czasu i oszacowany wpływ gokarta. Porównanie „koniec − początek” to różnica median ostatniej i pierwszej jednej trzeciej uwzględnionych okrążeń. Oba wyniki mogą zawierać wpływ ruchu, incydentów i innych nieznanych czynników; nie stanowią dowodu zmęczenia zawodnika, pogody ani stanu gokarta.

Wskaźnik „3 okr. w tempie od” pokazuje numer liczony od pierwszego uwzględnionego okrążenia stintu, od którego kierowca przejechał trzy kolejne okrążenia nie wolniejsze niż mediana stintu plus 0,30 s. Brak trzech kolejnych pomiarów daje brak wyniku. Jest to opisowy wskaźnik dojścia do tempa w tej próbie, zależny m.in. od ruchu i filtrów, nie bezpośredni pomiar zdolności adaptacji.

## Sektory i historia

Tabela sektorów pokazuje wyłącznie surowe mediany S1 i S2 dla okrążeń uwzględnionych w porównaniach, gdy oba sektory są dodatnie i ich suma różni się od czasu okrążenia o maksymalnie 0,25 s. Błędne sektory nie usuwają pełnego czasu okrążenia z analizy tempa. Wyniki sektorów nie są korygowane o kierowcę, gokart ani warunki.

Zakładka historii ponownie analizuje wybrane pliki `.top1db` oddzielnie, według zapisanych w nich ustawień. Wyniki opisują względne pozycje w danym wydarzeniu i nie są łączone we wspólny model. Powtarzające się nazwisko lub numer gokarta nie gwarantuje tej samej osoby czy maszyny. Ścieżki plików historii są zapisywane lokalnie; po przeniesieniu wydarzenia ścieżki mogą wymagać ponownego wyboru.

Masa i balast nie są zmiennymi modelu, zgodnie z zasadą jednakowej minimalnej wagi. Informacje o deszczu, flagach, ruchu i awariach można dodawać jako opisy i okresy do wyłączenia; model nie rozpoznaje ich przyczyn automatycznie.
