# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Składniki faktury (tabela rozliczenia) i kontrola ich sum.

Składniki to szczegóły faktury, np. „Paliwo gazowe”, „Opłata abonamentowa”.
Kwota do zapłaty i kategoria faktury pozostają w tabeli ``rachunki``.
Kontrola sum porównuje wyłącznie liczby — niczego nie dopisuje sama.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from uslugi.rachunki import grosze_na_kwote, kwota_na_grosze

MAKS_SKLADNIKOW = 60


@dataclass(frozen=True)
class Skladnik:
    nazwa: str
    netto_grosze: int
    okres_od: str | None = None  # ISO
    okres_do: str | None = None
    ilosc: str = ""
    jednostka: str = ""
    cena_netto: str = ""
    stawka_vat: str = ""
    szczegoly: str = ""


@dataclass(frozen=True)
class KontrolaSum:
    """Wynik porównania sumy składników z podsumowaniem faktury."""
    suma_netto_grosze: int
    zgodna: bool | None  # None: brak danych do porównania
    uwagi: tuple[str, ...] = field(default_factory=tuple)


def kwota_ze_znakiem(tekst: str) -> int:
    """Kwota w groszach, także ujemna (korekty, nadpłaty)."""
    tekst = (tekst or "").strip().replace("−", "-")
    ujemna = tekst.startswith("-")
    grosze = kwota_na_grosze(tekst.lstrip("-").strip())
    return -grosze if ujemna else grosze


def kwota_ze_znakiem_tekst(grosze: int) -> str:
    return ("-" if grosze < 0 else "") + grosze_na_kwote(abs(grosze))


def _data(tekst: str | None, pole: str) -> str | None:
    tekst = (tekst or "").strip()
    if not tekst:
        return None
    if re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}", tekst):
        dzien, miesiac, rok = map(int, tekst.split("."))
        return date(rok, miesiac, dzien).isoformat()
    try:
        return date.fromisoformat(tekst).isoformat()
    except ValueError as blad:
        raise ValueError(f"{pole}: wymagana data DD.MM.RRRR") from blad


def utworz_skladnik(*, nazwa: str, netto: str, okres_od: str | None = None,
                    okres_do: str | None = None, ilosc: str = "", jednostka: str = "",
                    cena_netto: str = "", stawka_vat: str = "", szczegoly: str = "") -> Skladnik:
    """Zbuduj i sprawdź składnik z wartości tekstowych (z modelu lub tabeli)."""
    nazwa = " ".join((nazwa or "").split())
    if not 1 <= len(nazwa) <= 200:
        raise ValueError("Nazwa składnika jest wymagana (maks. 200 znaków)")
    od, do = _data(okres_od, "Okres od"), _data(okres_do, "Okres do")
    if od and do and od > do:
        raise ValueError("Początek okresu składnika późniejszy niż koniec")
    for etykieta, wartosc, limit in (("Ilość", ilosc, 40), ("Jednostka", jednostka, 20),
                                     ("Cena netto", cena_netto, 40), ("VAT", stawka_vat, 10),
                                     ("Szczegóły", szczegoly, 300)):
        if len((wartosc or "").strip()) > limit:
            raise ValueError(f"{etykieta}: za długa wartość")
    return Skladnik(nazwa=nazwa, netto_grosze=kwota_ze_znakiem(netto), okres_od=od, okres_do=do,
                    ilosc=(ilosc or "").strip(), jednostka=(jednostka or "").strip(),
                    cena_netto=(cena_netto or "").strip(),
                    stawka_vat=(stawka_vat or "").strip().rstrip("%").strip(),
                    szczegoly=(szczegoly or "").strip())


def kontrola_sum(skladniki: list[Skladnik], *, razem_netto: int | None = None,
                 razem_vat: int | None = None, razem_brutto: int | None = None,
                 kwota_do_zaplaty: int | None = None) -> KontrolaSum:
    """Porównaj sumę netto składników z „Razem” oraz brutto z kwotą do zapłaty."""
    suma = sum(s.netto_grosze for s in skladniki)
    uwagi: list[str] = []
    zgodna: bool | None = None
    if razem_netto is not None and skladniki:
        zgodna = suma == razem_netto
        if not zgodna:
            uwagi.append(
                f"Suma netto składników {kwota_ze_znakiem_tekst(suma)} zł różni się od "
                f"„Razem” {kwota_ze_znakiem_tekst(razem_netto)} zł — sprawdź wiersze."
            )
    if None not in (razem_netto, razem_vat, razem_brutto):
        if razem_netto + razem_vat != razem_brutto:
            zgodna = False
            uwagi.append("Netto + VAT nie daje brutto z podsumowania — sprawdź.")
    if razem_brutto is not None and kwota_do_zaplaty is not None \
            and razem_brutto != kwota_do_zaplaty:
        # Nadpłata, odsetki lub zaległość — nie błąd, ale do świadomej oceny.
        uwagi.append(
            f"Brutto faktury {kwota_ze_znakiem_tekst(razem_brutto)} zł różni się od kwoty do "
            f"zapłaty {grosze_na_kwote(kwota_do_zaplaty)} zł (np. nadpłata, odsetki) — sprawdź."
        )
    return KontrolaSum(suma, zgodna, tuple(uwagi))
