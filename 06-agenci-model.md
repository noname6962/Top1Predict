# Orkiestracja agentów — model oceny gokartów

Plan odnosi się do `02-model-oceny-gokartow.md`. Zadaniem zespołu jest poprawna technicznie implementacja modelu i sprawdzenie jakości przewidywań na kolejnych sesjach po przygotowaniu historycznych danych.

## Zespół

| Rola | Odpowiedzialność |
|---|---|
| Koordynator | Uzgadnia format danych kolektora i prognoz dashboardu, pilnuje chronologii, integruje zmiany i rozstrzyga odbiór na podstawie dowodów. |
| Implementator modelu | Buduje przygotowanie okrążeń, punkt odniesienia, model efektów, diagnostykę i funkcję `predict_as_of`. |
| Recenzent statystyczny | Weryfikuje identyfikowalność, założenia, jakość przedziałów, sposób traktowania braków i możliwość wycieku przyszłych informacji. Niezależnie ocenia raport błędów. |
| Agent weryfikacji | Przygotowuje syntetyczne przypadki o znanych zależnościach, wykonuje chronologiczne porównania oraz zestawia wyniki z prostą metodą odniesienia. |

Maksymalnie trzy role pracują równolegle pod koordynatorem. Implementator jest właścicielem kodu modelu, weryfikator testów i raportu, a recenzent dostarcza uwagi bez równoczesnej edycji tych samych plików. Zmiany kontraktu są uzgadniane przed scaleniem.

## Pętla tworzenia i oceny

1. Koordynator przekazuje wspólny schemat sesji i zapis dostępności danych. Implementator tworzy bazową metodę referencyjną, filtr `as_of` i zapis prognozy. Agent weryfikacji ustala oczekiwane wartości dla prostych niezależnych przykładów.
2. Implementator dodaje agregację poprawnych okrążeń, osobny tryb kwalifikacji i oznaczenia jakości. Weryfikator sprawdza rozgrzewkę, pit-stop, pojedyncze kwalifikacyjne okrążenie, nieznaną konfigurację i dane niekompletne.
3. Implementator wdraża model uwzględniający kierowcę, gokart i warunki sesji oraz diagnostykę porównywalności. Recenzent sprawdza formułę, ograniczenia dopasowania i znaczenie przedziałów. Weryfikator wykonuje eksperymenty o znanych efektach, osobno z nierówną liczbą przejazdów i niepołączonymi grupami.
4. Każdy wykryty błąd jest rejestrowany z danymi wejściowymi, wynikiem i oczekiwaniem. Implementator poprawia kod, weryfikator powtarza odpowiedni test i testy regresji, recenzent ocenia poprawkę. W razie niemożności dopasowania model ma jawny stan oraz wynik referencyjny, jeżeli jest dostępny.
5. Po udostępnieniu sprawdzonego zbioru historycznego koordynator uruchamia chronologiczne odtwarzanie dnia. Przed każdą późniejszą sesją zapisuje prognozę z danych wcześniej dostępnych, po sesji ocenia ją i dopiero wtedy dopuszcza nowe dane do kolejnej prognozy.

## Weryfikacja bez przecieku informacji

- Dopisanie późniejszej sesji i późniejszej poprawki nie zmienia wcześniej zapisanej prognozy ani jej metadanych.
- Czas dostępności obserwacji, konfiguracji i ręcznych korekt jest nie późniejszy niż moment prognozy. Nieznany wcześniej kierunek jest jawnie nieznany lub opisany jako scenariusz.
- Dla przesiadek w kolejnych sesjach raport podaje liczbę porównań, trafność kierunku, błąd w s/okr. i pokrycie przedziałów. Wyniki pokazuje według konfiguracji i typu przejazdu oraz obok prostej referencji.
- Do testów syntetycznych należą zmiana warunków dla wszystkich w sesji, poprawa kierowcy niezależna od gokarta, zmiana wydajności po serwisie, niepołączone grupy i nowy gokart z małą liczbą obserwacji.
- Kalibrację parametrów wykonuje się wyłącznie na wcześniejszej części danych niż porównywana prognoza. Agent weryfikacji dokumentuje okres, wersje i liczebność, aby mała próba nie została przedstawiona jako mocny wynik.

## Odbiór i warunki częściowego zakończenia

Odbiór techniczny wymaga przejścia przypadków syntetycznych, niezależnego przeglądu, powtarzalnych prognoz i zgodności kontraktu dashboardu. Odbiór przydatności wymaga przeprowadzenia historycznego porównania z następnymi sesjami i pokazania wyników wobec metody referencyjnej. W przypadku słabej jakości model pozostaje jawnie eksperymentalny, a zespół wraca do poprawy lub przedstawia konkretną przyczynę, np. brak porównywalnych przesiadek.

Dostępność pełnych wyników z profilu Adama i plan przygotowania zbioru są osobnym etapem. Ich brak nie blokuje testów syntetycznych, ale pozostawia historyczny odbiór jakości otwarty.
