# Struktura faktury — krok (a): składniki

**Data:** 02.12.2026 · **Gałąź:** `feat/ocr-model-lokalny` · zaakceptowane przez użytkownika.

## Cel

Faktura rozliczeniowa (np. gaz, prąd) ma na kolejnej stronie tabelę
rozliczenia: paliwo lub energię, opłatę abonamentową, opłaty dystrybucyjne
stałe i zmienne. Świstak odczytuje je jako **składniki faktury**, sprawdza
i zapisuje razem z fakturą.

## Jak działa

1. **Analiza AI** po polach głównych wykonuje **drugi krok**: model dostaje
   wyłącznie *tekst* dokumentu (dokładna warstwa PDF, bez obrazów) i zwraca
   wiersze tabeli oraz podsumowanie „Razem” (netto, VAT, brutto).
2. **Każdy wiersz musi mieć dowód** — dosłowny wiersz tabeli z tekstu.
   Netto, cena, ilość i daty muszą w nim występować.
3. **Kontrola sum** (`uslugi/skladniki.py::kontrola_sum`):
   - suma netto składników = „Razem” netto (błąd przy rozbieżności),
   - netto + VAT = brutto (błąd),
   - brutto ≠ kwota do zapłaty → informacja (nadpłata, odsetki), nie błąd.
   Sumy bez dowodu w tekście nie są używane.
4. **Karta SKŁADNIKI** w Analizie AI: tabela do poprawiania („Dodaj
   wiersz”, „Usuń zaznaczony wiersz”), ocena każdego wiersza, opis sumy.
   Wiersz poprawiony przez Ciebie oceniany jest tylko co do formatu
   („Wpisane przez Ciebie — sprawdź”).
5. **„Przenieś zweryfikowane pola do formularza”** przenosi też składniki,
   ale tylko gdy wszystkie wiersze są poprawne. Składniki widać
   w podsumowaniu faktury i zapisują się razem z nią (jedna transakcja).
6. Błąd modelu przy składnikach **nie psuje analizy** — pola w karcie DANE
   są gotowe, a karta SKŁADNIKI pokazuje przyczynę.

## Baza

Migracja `006_skladniki_rachunku.sql` (z automatyczną kopią bazy przed
migracją): tabela `skladniki_rachunku` (nazwa, okres, ilość, jednostka,
cena netto, stawka VAT, netto w groszach — może być ujemne przy korekcie).
Kwota i kategoria faktury nadal są w `rachunki` / `pozycje_rachunku`.
`zapisz_rachunek(..., skladniki=None)` nie zmienia zapisanych składników.

## Okres faktury

Ustalenie z odbioru: gdy faktura podaje okres opłat stałych w pełnych
miesiącach (np. 01.09–31.10) oraz osobny okres między odczytami
(np. 31.08–31.10), **okres faktury = pełne miesiące opłat stałych**.

## Dalej

- (b) raty z planów płatności (prognozy),
- (c) statystyki według składników i zużycia.

Testy: `testy/test_skladniki.py` (dane zmyślone).
