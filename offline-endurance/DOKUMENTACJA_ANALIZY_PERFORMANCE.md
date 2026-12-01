# Analiza performance endurance

## Dane i oś czasu

Analiza korzysta z czasów całych okrążeń, kierowcy, gokarta i przypisanego stintu. Liczy czas od startu przez sumowanie wszystkich okrążeń zespołu, również postojów i zmian, a następnie przypisuje środek okrążenia do okna czasu. Początek wyścigu wszystkich zespołów jest domyślnie wspólny i jest założeniem; użytkownik może wprowadzić korektę w sekundach. Jeśli brakuje pierwszego lub kolejnego okrążenia, nieznanej części osi czasu nie dopisuje się automatycznie. Daty zapisania MHT nie są czasami przejazdu okrążeń.

Okrążenia startowe, zmiany, pit stopy i inne oznaczone jako podejrzane są wyłączane z porównań tempa. Użytkownik może dodatkowo wyłączyć pierwsze okrążenie po zmianie, przedziały czasowe oraz wybrane stinty. Decyzje automatyczne i przypisania można zmienić w widoku kontroli. Wyłączenie normalnego okrążenia z modelu nie usuwa go ze źródła ani nie zmienia sumowania czasu.

Okno z danymi tylko jednego zespołu nie jest wykorzystywane do modelowania wspólnego tempa. Lista wyłączonych okrążeń i ostrzeżenia są dostępne w zakładce Jakość modelu. Niedokończone zapisy oraz nieznane przypisania mogą ograniczać dostępne porównania.

## Model wydarzenia

Podstawową obserwacją jest mediana poprawnych okrążeń dla danej kombinacji zespół–stint–kierowca–gokart w oknie czasu. Komórki mają równą wagę początkową. Model dopasowuje poziom bazowy oraz efekty kierowcy, gokarta i okna czasu. Od wersji 0.5.0 dla endurance dopasowuje również różnicę między klasami 90 i 100 kg, gdy pozwalają na to dane. Efekty kierowców, gokartów i okien sumują się do zera w każdej kategorii. Ujemna różnica względem punktu odniesienia oznacza szybszy szacowany czas.

Wykres i tabela korzystają z tych samych liczb. Odniesieniem może być średni efekt w grupie wydarzenia, najszybszy dostępny uczestnik albo konkretna osoba lub maszyna. Dla pary przedział i czułość są obliczane z bezpośredniego kontrastu uwzględniającego współzależność oszacowań. Wartość ujemna oznacza szybsze tempo od wybranego odniesienia. Historia dobiera odniesienie osobno dla każdego wydarzenia i kategorii.

Opcje wyników pozwalają wykluczyć zespoły i kierowców. Wspólna nazwa kierowcy obejmuje wszystkie jej wystąpienia. Okrążenia wykluczonej osoby są pomijane w wynikach, ale nadal liczą się do osi czasu pozostałych okrążeń zespołu. Dane źródłowe i korekty nie są usuwane, a ustawienia wykluczeń zapisują się w wydarzeniu i obowiązują przy przeliczeniu historii.

Od wersji 0.4.0 model Huber 2.0 stosuje iteracyjne ważenie Huberem i karę 0,15 na sumę kwadratów **pełnych** efektów oddzielnie dla kierowców, gokartów i okien. W bazie kontrastów z pominiętą ostatnią kategorią blok kary ma postać 0,15 × (I + 11ᵀ), gdzie 1 to wektor jedynek. Wyraz wolny ma karę zero. Dzięki temu zmiana nazw i numerów zachowuje oszacowania. Ponowne otwarcie starszego pliku przelicza wyniki nowym wzorem.

Przed dopasowaniem sprawdzana jest spójność sieci kierowca–gokart oraz rząd macierzy modelu. Przy braku powiązań, zbyt małej próbie lub nieidentyfikowalności nie jest pokazywany ranking skorygowany. Dla pojedynczego kierowcy lub gokarta z mniej niż dwoma stintami, mniej niż dwoma różnymi partnerami porównania albo mniej niż ośmioma stintami w modelu wartości są ukrywane jako niewystarczające. Są to wstępne progi techniczne, nie gwarancja wiarygodności.

Domyślnie każdy stint jest kolejno usuwany, a model wraz z wagami dopasowywany od nowa. Dla kontrastu o oszacowaniach θ₋g po usunięciu stintu g wariancja jackknife wynosi (G−1)/G × Σ(θ₋g − średnia θ₋g)². Wykres podaje wynik pełnego modelu ±1,96 takiego błędu standardowego. W razie utraty identyfikowalności w którymkolwiek przeliczeniu wykres podaje sam punkt, o ile pozwalają na to pozostałe kryteria. Orientacyjne przedziały opisują zmienność przy usuwaniu stintów. Dodatkowe błędy zegara, rotacji lub pominiętych warunków wymagają odrębnej kontroli.

Opcja w **Kontrola → Wykluczenia stintów** pozwala przełączyć się na szybsze obliczenia. Test obejmuje wtedy do sześciu stintów. Przy dodatniej korekcie balastu orientacyjne przedziały wymagają pełnego przeliczenia. W pozostałych przypadkach szybkie przedziały korzystają z grupowanych reszt i końcowych wag. W symulacjach częściej pomijały prawdziwą różnicę. Czułość jest największą zaobserwowaną zmianą kontrastu w udanych przeliczeniach. MAE opisuje błąd przewidywania median komórek stint–okno w obrębie tego wydarzenia. Najpierw liczymy MAE w każdym pominiętym stincie, następnie średnią po stintach.

Skorygowane tempo stintu jest medianą wartości komórek stint/okno po odjęciu mediany wpływu czasu, wpływu gokarta i dostępnej korekty balastu. Porównanie „koniec − początek” to różnica median ostatniej i pierwszej jednej trzeciej uwzględnionych okrążeń. Ruch i incydenty mogą wpływać na oba wyniki.

Wskaźnik „3 okr. w tempie od” pokazuje numer liczony od pierwszego uwzględnionego okrążenia stintu, od którego kierowca przejechał trzy kolejne okrążenia nie wolniejsze niż mediana stintu plus 0,30 s. Brak trzech kolejnych pomiarów daje brak wyniku. Jest to opisowy wskaźnik dojścia do tempa w tej próbie, zależny m.in. od ruchu i filtrów, nie bezpośredni pomiar zdolności adaptacji.

## Rejestr pomiarów i sygnały do przeglądu

Każde źródłowe okrążenie otrzymuje decyzję w obrębie danego wydarzenia i zespołu. Zegar uwzględnia wszystkie zmierzone czasy. Widok **Tempo stintu** obejmuje pomiary użyte w statystykach stintów. **W modelu** wymaga dodatkowo wspólnego okna z innym zespołem i udanego dopasowania modelu. **Wszystkie** pokazuje także postoje, luki w zegarze, nieznane przypisania i ręczne wyłączenia. W szczegółach widać wszystkie przyczyny. Dla rozłącznego bilansu liczbowego uwzględnia się pierwszy powód każdego wyłączenia. Surowe tabele tempa używają dotychczasowej klasyfikacji okrążeń.

Detektor MAD 1.0 porównuje okrążenie z maksymalnie dziesięcioma pomiarami z każdej strony w ciągłym odcinku tego samego zespołu, stintu, kierowcy i gokarta. Pierwsze dwa okrążenia stintu pozostają poza tym testem. Postój, zmiana obsady, filtrowany okres lub nieznany zegar przerywają porównywalny ciąg. Lokalna mediana i MAD pomijają rozpatrywany pomiar. Potrzeba co najmniej ośmiu sąsiadów. Skala wynosi max(1,4826 × MAD, 0,120 s). Robocze progi sygnału to 4,5 skali dla spowolnienia i 5 skal dla przyspieszenia. Ręcznie wyłączony pomiar nadal może mieć ocenę, a tło dla sąsiadów liczy się z pomiarów dopuszczonych.

Spowolnienia co najmniej trzech różnych zespołów w granicach ±25 s od końca oznaczonego okrążenia tworzą dodatkowy sygnał czasowy. Jego interpretacja zależy od synchronizacji. Okrążenie oznaczone wyłącznie przez MAD nadal uczestniczy w obliczeniach. Osobną klasyfikację postoju lub zmiany można poprawić w źródłowym wierszu.

Ocena zawiera czas UTC, uzasadnienie, stan detektora przy przeglądzie i powiązanie ze skrótem źródła. Ręczne korekty mają zapis poprzedniej i nowej wartości. Widok próby kontrolnej losuje do 30 zwykłych okrążeń bez sygnału z ustalonym ziarnem dla bieżącego zestawu. Po zmianie danych lub filtrów próba może się zmienić. Przy zapisanej ocenie zostaje informacja o sposobie jej wyboru. Bilans przeglądu dotyczy ocenionych pomiarów. Estymacja czułości na prawdziwych zdarzeniach wymaga zweryfikowanych etykiet i odpowiedniego doboru próby.

## Sektory i historia

Tabela sektorów pokazuje wyłącznie surowe mediany S1 i S2 dla okrążeń uwzględnionych w porównaniach, gdy oba sektory są dodatnie i ich suma różni się od czasu okrążenia o maksymalnie 0,25 s. Błędne sektory nie usuwają pełnego czasu okrążenia z analizy tempa. Wyniki sektorów nie są korygowane o kierowcę, gokart ani warunki.

Zakładka historii ponownie analizuje wybrane pliki `.top1db` oddzielnie, według zapisanych w nich ustawień. Wyniki opisują względne pozycje w danym wydarzeniu i nie są łączone we wspólny model. Powtarzające się nazwisko lub numer gokarta nie gwarantuje tej samej osoby czy maszyny. Ścieżki plików historii są zapisywane lokalnie; po przeniesieniu wydarzenia ścieżki mogą wymagać ponownego wyboru.

## Jeden stint 100 kg w endurance

Zgodnie z regułą podaną dla tych zawodów każdy zespół przejeżdża dokładnie jeden z zaplanowanych stintów w klasie 100 kg. Pozostałe należą do klasy 90 kg. Model rozpatruje różnicę 10 kg między klasami. Wymaga liczby stintów z rotacji, również kiedy któregoś przejazdu zabrakło w pliku pomiarowym.

1. Pierwsze dopasowanie szacuje wpływ kierowcy, gokarta i wspólnego tempa stawki. Dla każdego stintu obliczamy medianę różnic między zaobserwowanym i przewidywanym tempem w oknach. Wymagamy łącznie przynajmniej pięciu użytych okrążeń w przynajmniej dwóch wspólnych oknach oraz powtórnego występu kierowcy i gokarta w innym stincie. Odchylenia porównujemy wewnątrz zespołu.
2. Tabela wskazuje pierwszego i drugiego kandydata tylko przy porównywalnych wszystkich stintach, poprawnych granicach i mierzalnej różnicy. **Przewaga** to różnica tych dwóch odchyleń w s/okr. Przy remisie lub braku porównania użytkownik wciąż może wpisać potwierdzony stint.
3. Dla zespołu z nieznanym wyborem model rozpatruje każdy możliwy przydział jednego ciężkiego stintu. Początkowa waga każdego przydziału wynosi 1/N. Rozkład normalny odchyleń, po wycentrowaniu w zespole, służy do wspólnego oszacowania straty oraz zmienności między stintami. Algorytm EM ma dwa punkty początkowe i dolną granicę odchylenia 0,030 s. Brakujący stint wciąż może być ciężki. Ustalenie ręczne przypisuje pełną wagę wybranemu stintowi.
4. Wagi automatyczne wpływają na ranking, kiedy co najmniej trzy zespoły dostarczają porównań, a podwojony przyrost logarytmu wiarygodności przekracza logarytm liczby niezależnych kontrastów wewnątrz zespołów. **Wyraźniejszy sygnał** wymaga dodatkowo przewagi co najmniej równej oszacowanemu odchyleniu między stintami. Są to progi robocze. Zmierzenie rzeczywistej trafności wymaga niezależnych zapisów masy.
5. Końcowy model Hubera ponownie dopasowuje kierowców, gokarty i czas oraz jedną wspólną, nieujemną różnicę klas w tym wyścigu. Przy wadze przydziału p oczekiwana korekta stintu wynosi p × różnica klas. Dopasowanie uwzględnia wariancję klasy p(1−p). Przy słabym sygnale automatycznym szacowanie różnicy nadal jest możliwe, jeśli ręczne wskazania zapewniają porównania klas. Przy pokrywaniu się klasy z kierowcą, gokartem lub fazą wyścigu aplikacja sygnalizuje brak osobnego oszacowania i stosuje model bazowy.
6. W sprawdzianie odkładamy cały stint. Oba dopasowania i automatyczny przydział są powtarzane na pozostałych stintach. Zapisany przez użytkownika wybór traktujemy jako informację dostępną przed sprawdzianem. Rozpiętość uzyskanych korekt pokazuje wrażliwość wyniku na usunięcie stintu. Zero oznacza również przeliczenie, w którym dane nie uzasadniły korekty.

W **Stinty → Balast 100 kg** wybór numeru przelicza wyniki kierowców, gokartów i stintów. **Automatycznie** usuwa ręczne wskazanie. **Zapisz** zachowuje wybór pod numerem zespołu i wpis w historii zmian wydarzenia. Starsze pliki otwierają się z wyborem automatycznym. MHT dostarcza czasów przejazdów. Zapis z ważenia albo rozpiska zespołu pozwalają potwierdzić przydział. Dłuższy ruch, flagi, deszcz lub awaria mogą również spowolnić cały stint. Znane okresy takich zdarzeń można opisać lub wyłączyć z porównania.
