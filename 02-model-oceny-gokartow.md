# Plan wdrożenia modelu oceny gokartów SR5

## Cel

Przed następną sesją model szacuje różnicę tempa gokartów dla porównywalnych kierowców, warunków i konfiguracji toru. Jednostką jest sekunda na okrążenie. Wynik `-0,20 s/okr.` oznacza szacowaną przewagę nad punktem odniesienia, z podanym przedziałem niepewności. Ranking jest oceną osiągów na podstawie dostępnych obserwacji.

Historia Adama posłuży do chronologicznego sprawdzenia przewidywań na sesjach z wybranego dnia, z uwzględnieniem wszystkich kierowców i ich dostępnych okrążeń. Struktura modułu musi umożliwić taki test. Osobny plan pozyskania i przygotowania zbioru powstanie później.

## Wejście

Model czyta zatwierdzoną migawkę danych zgodną z plikiem `01-kolektor-danych.md`. Dla każdego przejazdu potrzebuje identyfikatorów sesji, kierowcy i gokarta, klasy, czasu rozpoczęcia i zakończenia, etapu, konfiguracji toru, numerów i czasów okrążeń oraz flag kompletności. Zmienne z brakującą wartością pozostają nieznane. Ustalona ręcznie korekta jest wersjonowana wraz z czasem jej wprowadzenia.

Klasa SR5 jest przyjęta dla wskazanych przez użytkownika historycznych sesji Adama w TOP1. Pozostali uczestnicy i dane live wymagają potwierdzenia klasy ze źródła lub kontekstu floty. Inne tory i klasy pozostają poza rankingiem SR5.

## Konfiguracja i jakość okrążeń

1. Rozdzielić długość nitki `indoor`, `outdoor`, `unknown` od kierunku `normal`, `reverse`, `unknown`. Czas około 37 s dla indoor i 46 s dla outdoor to wskazówki do kalibracji, a nie sztywne granice. Dopasować zakresy na oznaczonych sesjach i zachować stan niepewny.
2. Oznaczać źródło i czas poznania konfiguracji. Używać potwierdzonego opisu sesji lub rundy i ręcznych korekt. Kierunku nie wnioskujemy automatycznie tylko z wyniku czasu.
3. Oznaczyć okrążenia wyjazdowe, pit-stop, zatrzymanie, błąd pomiaru i inne wyraźne zdarzenia na podstawie dostępnych danych. Zachować wynik oryginalny i powód wykluczenia. Progi kontroli jakości muszą być ustawialne i sprawdzone na danych, a brak pewności zachowany jako flaga.
4. Dla treningów i wyścigów liczyć medianę kwalifikujących się okrążeń jednego przejazdu oraz liczbę użytych okrążeń. Uwzględniać różną jakość obserwacji i zależność wielu okrążeń od jednego przejazdu. Przy zbyt małej liczbie okrążeń oznaczyć ograniczoną jakość.
5. Jednookrążeniowe kwalifikacje są osobnym typem obserwacji. Nie usuwać ich wyniku jako rozgrzewki tylko dlatego, że jest pierwszy. Sesje z samym rekordem lub średnią używać wyłącznie w analizie odpowiedniego typu, z osobnym oznaczeniem.

## Model i ograniczenia identyfikowalności

Zacząć od prostej referencji, np. historycznych średnich przejazdów dla gokarta w porównywalnej konfiguracji, obliczonych wyłącznie z wcześniej dostępnych danych. Następnie dopasować model efektów mieszanych w `statsmodels`, z efektami kierowcy, gokarta i sesji, właściwymi dla faktycznej struktury danych. Osobno modelować rodzaje przejazdów i konfiguracje tam, gdzie liczebność na to pozwala.

Sprawdzać sieć porównań kierowców i gokartów. Jeśli grupa gokartów nie ma wiarygodnego połączenia przez powracających kierowców lub porównywalne sesje, nie przypisywać jej pozornej dokładnej pozycji w całej flocie. Dla niewielkich prób stosować regularizację, prezentować szeroką niepewność i status niewystarczających danych. Jeżeli model nie jest zbieżny lub jego przedziały są niepoprawne, zapisać przyczynę i pokazać dostępny wynik referencyjny ze stosownym oznaczeniem.

Przewidywane zmiany sprawności kartów w czasie uwzględniać przez konfigurowalne okno historyczne lub wagi aktualności. Daty serwisu, wymiany egzemplarza lub zmiany numeru stanowią zdarzenia sprzętowe, jeśli są znane. Nie zakładać stałości sprzętu na przestrzeni wielu miesięcy. Wyboru okna dokonać na podstawie chronologicznego sprawdzenia, bez używania przyszłych danych.

## Kontrakt prognozy

Funkcja `predict_as_of(as_of, configuration, direction, data_snapshot)` przyjmuje dane dostępne do chwili `as_of`. Zwraca `prediction_id`, wersję modelu i danych, moment prognozy, moment ostatniej uwzględnionej obserwacji, ustawienia konfiguracji i listę gokartów. Każdy wynik ma `kart_id`, numer, `effect_s_per_lap`, dolną i górną granicę przedziału, liczbę sesji, kierowców i przesiadek oraz status jakości. Punkt odniesienia i definicja przedziału muszą być jawne.

Prognozę utrwala się przed sesją. Dostępność obserwacji oznacza moment, w którym wynik rzeczywiście mógł być znany, np. zakończenie sesji lub otrzymanie ostatnich danych, a nie tylko datę przejazdu. Późniejsze poprawki nie mogą pojawić się w odtworzonym stanie sprzed ich poznania. Jeśli wejściowa konfiguracja nie była wtedy znana, wynik pozostaje nieokreślony albo jest obliczony dla jawnego scenariusza.

## Weryfikacja

- Chronologicznie uczyć na sesjach do momentu prognozy, zapisać prognozę i ocenić ją na następnych przejazdach. Dane z testowanego przejazdu wchodzą do treningu dopiero po ocenie.
- Mierzyć trafność kierunku przewidywanej różnicy przy przesiadkach, błąd różnicy tempa w s/okr. i pokrycie przedziałów. Raportować liczbę niezależnych porównań, niepewność i wyniki osobno dla konfiguracji oraz typu sesji.
- Porównać model z referencją i przedstawić wyniki także dla małych prób. Jedna sesja lub jeden kierowca nie stanowią dowodu uniwersalnej przewagi gokarta.
- Testować syntetyczne sytuacje, w których znane są efekty kierowców i gokartów, zmianę warunków między sesjami, niepołączone grupy, nowe gokarty, zmiany numeru oraz awarię dopasowania.
- Sprawdzić, że dopisanie późniejszych danych lub późniejsza ręczna korekta nie zmienia wcześniej zapisanej prognozy.

## Kolejność

1. Zdefiniować schemat wejścia, znaczenie braków i wersjonowanie korekt.
2. Wdrożyć czyszczenie, agregowanie przejazdów i prostą metodę odniesienia.
3. Wdrożyć dopasowanie efektów, diagnostykę porównywalności i przedziały.
4. Dodać prognozowanie `as_of` i trwałe zapisy wyników.
5. Po przygotowaniu historycznych danych porównać prognozy z późniejszymi sesjami i dobrać ustawienia na podstawie wyników.
