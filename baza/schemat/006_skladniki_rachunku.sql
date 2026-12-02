-- SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
-- Składniki faktury z tabeli rozliczenia (np. paliwo, abonament, dystrybucja).
-- Informacja szczegółowa: kwotę i kategorię faktury nadal określa tabela
-- rachunki/pozycje_rachunku. Kwoty w groszach; netto może być ujemne (korekta).
CREATE TABLE skladniki_rachunku (
    id INTEGER PRIMARY KEY,
    rachunek_id INTEGER NOT NULL REFERENCES rachunki(id) ON DELETE CASCADE,
    lp INTEGER NOT NULL CHECK(lp >= 1),
    nazwa TEXT NOT NULL CHECK(length(trim(nazwa)) BETWEEN 1 AND 200),
    okres_od TEXT CHECK(okres_od IS NULL OR length(okres_od) = 10),
    okres_do TEXT CHECK(okres_do IS NULL OR length(okres_do) = 10),
    ilosc TEXT NOT NULL DEFAULT '' CHECK(length(ilosc) <= 40),
    jednostka TEXT NOT NULL DEFAULT '' CHECK(length(jednostka) <= 20),
    cena_netto TEXT NOT NULL DEFAULT '' CHECK(length(cena_netto) <= 40),
    stawka_vat TEXT NOT NULL DEFAULT '' CHECK(length(stawka_vat) <= 10),
    netto_grosze INTEGER NOT NULL,
    szczegoly TEXT NOT NULL DEFAULT '' CHECK(length(szczegoly) <= 300),
    CHECK(okres_od IS NULL OR okres_do IS NULL OR okres_od <= okres_do),
    UNIQUE(rachunek_id, lp)
);
CREATE INDEX idx_skladniki_rachunek ON skladniki_rachunku(rachunek_id);
