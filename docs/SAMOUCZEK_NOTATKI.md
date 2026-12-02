# Notatki do instrukcji i samouczka Świstaka

Zasady i ustalenia z odbiorów, które **muszą trafić** do przyszłej
instrukcji użytkownika i samouczka dla początkujących. Uzupełniaj ten plik
przy każdej zmianie zachowania programu widocznej dla użytkownika.

## Zasady nadrzędne

1. **Odczyt tekstu (OCR) jest wymagany do prawidłowego działania programu.**
   Świstak wykonuje go automatycznie jako pierwszy krok **Analizy AI**
   (warstwa tekstowa PDF, a dla skanów Tesseract albo lokalny model).
   Model porównuje obraz faktury z odczytanym tekstem. Bez tekstu
   Świstak nie może sprawdzić podanych wartości, więc analiza się nie uruchomi.
2. **Odbiorca nie zna się na modelach AI.** Komunikaty mają mówić prostym
   językiem, co się stało i co kliknąć. Zamiast „HTTP 400” czy „vision”:
   „Ten model rozumie tylko tekst — nie odczyta skanu”.
3. **Gotowe polecenia do skopiowania.** Gdy trzeba coś zainstalować, podajemy
   pełne polecenie z przyciskiem „Kopiuj polecenie” i instrukcją
   „wklej w Terminalu i naciśnij Enter”.
4. **Najpierw to, co użytkownik już ma.** Zanim zaproponujemy instalację,
   pokazujemy zainstalowane modele, które działają („Użyj tego modelu”).
5. **Liczby do porównania z dokumentem pokazujemy tak jak na fakturze:**
   daty DD.MM.RRRR, numer konta w grupach cyfr („61 1090 1014 0000 …”).
   Zapis w bazie pozostaje bez odstępów.
6. **Faktury nie opuszczają komputera.** Nie proponujemy modeli chmurowych
   (`*-cloud`). Dane z prawdziwych faktur nie trafiają do repozytorium.

## Przebieg nowej faktury (stan na 02.12.2026)

**Importuj PDF → Analiza AI** (odczyt tekstu → analiza modelu → sprawdzenie)
**→ Edycja danych → Faktura → Dokumenty**

- Karta **DANE**: wyniki, ocena każdego pola (krótko; pełny opis w dymku
  po najechaniu myszą), przyciski **Analizuj zaznaczony fragment**
  i **Odczytaj QR**.
- Karta **SKŁADNIKI**: składniki faktury z tabeli rozliczenia (paliwo,
  abonament, opłaty dystrybucyjne) z kontrolą sumy; przenoszone i zapisywane
  razem z fakturą, gdy wszystkie wiersze są poprawne.
- **Okno „Wynik analizy”** otwiera się samo po analizie: zakładki FAKTURA
  i SKŁADNIKI w dużym oknie, podgląd PDF zostaje obok. Po zamknięciu —
  przycisk „Otwórz fakturę w oknie”.
- Karta **AGENT**: wybór modelu, wzorce, wskazówki.
- **Moje faktury — kolory:** czerwony = po terminie, żółty = płatne dziś
  lub w ciągu 7 dni, zielony = więcej niż 7 dni do terminu; opłacone bez
  koloru. Kolumna Status mówi to samo słowami („5 dni po terminie”, „za 3 dni”).
- Karta **TEKST**: odczytany tekst dokumentu, kopiowanie, ponowny odczyt.

## Tematy samouczka (do rozpisania)

- [ ] Pierwsze uruchomienie: Ollama, model `gemma3:4b`, Tesseract z językiem
      polskim. Co zrobić, gdy czegoś brakuje (poradniki w programie).
- [ ] Model „widzi obrazy” a model „tylko tekst”: znacznik w Ustawieniach,
      przycisk „Jakie modele wybrać?”.
- [ ] Jak czytać ocenę pól: „Zgodne — sprawdź”, „Przybliżone”, „Tylko OCR AI”,
      „To data sprzedaży”, „To nie nazwa firmy”. Za każdym razem człowiek
      zatwierdza dane.
- [ ] Bardzo długie faktury: zaznaczenie fragmentu i „Analizuj zaznaczony fragment”.
- [ ] Mały model (4b) słabiej czyta drobny druk. Przy 16 GB RAM rozważ
      większy model (poradnik pokazuje, które się zmieszczą).
- [ ] Kod QR: przeniesienie kwoty i konta wymaga osobnego potwierdzenia.
- [ ] Faktury archiwalne: przy zapisie faktury z terminem sprzed ponad 30 dni
      Świstak pyta „Czy ta faktura jest już opłacona?” i prosi o datę zapłaty
      (podpowiada termin). Na pulpicie karta „Po terminie” pokazuje, ile faktur
      jest ponad 90 dni po terminie — warto sprawdzić, czy nie są opłacone.
- [ ] Kategoria: przy nowej fakturze (brak zatwierdzonego wzorca dostawcy)
      Świstak po analizie **sam otwiera okno „Wykryto nową fakturę bez
      przypisanej kategorii”**. Wybór z listy (domyślne + własne, propozycja AI
      oznaczona), „Dodaj nową kategorię…” albo „Później” (wtedy lista
      w wierszu Kategoria w karcie DANE). Po zapisaniu wzorca kolejne faktury
      tego dostawcy dostają kategorię automatycznie.
