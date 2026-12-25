# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Tabela rozliczenia odczytana wprost z dokładnej warstwy tekstowej PDF.

Wyjątek od zasady „rozpoznaje model, reguły tylko sprawdzają” — zatwierdzony
przez użytkownika i ograniczony do tabel z twardą kontrolą: wynik jest
przyjmowany WYŁĄCZNIE wtedy, gdy suma netto wierszy równa się co do grosza
podsumowaniu („Razem”, „Sprzedaż ogółem”) z tej samej faktury. W przeciwnym
razie zwracamy None i składniki odczytuje model (oznaczone do sprawdzenia).

Wiersz tabeli polskiej faktury kończy się: … cena netto · stawka VAT · netto,
np. „Opłata abonamentowa T-1 01.01.2026 28.02.2026 2,0000 mc 5,00000 23 10,00”.
"""
from __future__ import annotations

import re

from uslugi.analiza_skladnikow import AnalizaSkladnikow, WierszSkladnika, przelicz
from uslugi.skladniki import kwota_ze_znakiem, utworz_skladnik

_KWOTA = r"-?\d{1,3}(?:[ \u00a0]?\d{3})*,\d{2}"
_WIERSZ = re.compile(
    rf"^(?P<przod>\S.*?)\s+(?P<cena>-?\d+,\d{{2,6}})\s+(?P<vat>\d{{1,2}}|zw|np|oo)%?\s+"
    rf"(?P<netto>{_KWOTA})$", re.IGNORECASE,
)
_PODSUMOWANIE = re.compile(
    r"^\s*(?:[A-Z]\.\s*)?(razem|sprzeda[żz]\s+(?:og[óo]łem|vat)|suma|og[óo]łem|do\s+zap[łl]aty|"
    r"warto[śs][ćc]\s+(?:netto|brutto))", re.IGNORECASE,
)
_DATA = re.compile(r"(?<!\d)(\d{2}\.\d{2}\.\d{4})(?!\d)")
_ILOSC = re.compile(
    r"(?<![\w,.])(\d+(?:,\d+)?)\s*(mc|m-c|mies\.?|kWh|MWh|m³|m3|szt\.?|GJ|kW|dni)(?![\w³])",
    re.IGNORECASE,
)
_ODCZYTY = re.compile(r"(?<!\d)(\d+)\s+([ROS])\s+(\d+)\s+([ROS])(?![\w])")
_NAGLOWEK = re.compile(r"^=== STRONA \d+ \(metoda: ([a-z_]+)\) ===$")


def _linie_dokladne(tekst: str) -> list[str]:
    """Wiersze z dokładnej warstwy PDF (bez OCR i bez uzupełnień OCR)."""
    from uslugi.odczyt_pdf import ZNACZNIK_UZUPELNIENIA_OCR

    wynik, dokladna = [], True
    for linia in tekst.splitlines():
        naglowek = _NAGLOWEK.match(linia.strip())
        if naglowek:
            dokladna = naglowek.group(1).startswith("tekst")
            continue
        if linia.strip() == ZNACZNIK_UZUPELNIENIA_OCR:
            dokladna = False
            continue
        if dokladna:
            wynik.append(" ".join(linia.split()))
    return wynik


def _nazwa(przod: str) -> str:
    slowa = []
    for slowo in przod.split():
        if any(znak.isdigit() for znak in slowo):
            break
        slowa.append(slowo)
    return " ".join(slowa).strip(" :-–")


def _wiersz(linia: str) -> dict[str, str] | None:
    if _PODSUMOWANIE.match(linia):
        return None
    dopasowanie = _WIERSZ.match(linia)
    if not dopasowanie:
        return None
    przod = dopasowanie.group("przod")
    nazwa = _nazwa(przod)
    if len(nazwa) < 3:
        return None
    daty = _DATA.findall(przod)
    ilosci = _ILOSC.findall(przod)
    ilosc, jednostka = ilosci[-1] if ilosci else ("", "")
    szczegoly = []
    odczyty = _ODCZYTY.search(przod)
    if odczyty:
        szczegoly.append("odczyt {} {} → {} {}".format(*odczyty.groups()))
    szczegoly += [f"{wartosc} {miara}" for wartosc, miara in ilosci[:-1]]
    return {
        "nazwa": nazwa, "okres_od": daty[0] if daty else "",
        "okres_do": daty[1] if len(daty) > 1 else "",
        "ilosc": ilosc, "jednostka": jednostka,
        "cena_netto": dopasowanie.group("cena"), "stawka_vat": dopasowanie.group("vat"),
        "wartosc_netto": dopasowanie.group("netto").replace("\u00a0", " "), "dowod": linia,
        "szczegoly": "; ".join(szczegoly),
    }


def _sumy(linie: list[str]) -> tuple[int | None, int | None, int | None]:
    """(netto, VAT, brutto) z podsumowania; netto także z „Razem … 330,00”."""
    netto = vat = brutto = None
    for linia in linie:
        if not _PODSUMOWANIE.match(linia):
            continue
        kwoty = re.findall(rf"(?<![\d,]){_KWOTA}(?!\d)", linia)
        if len(kwoty) >= 3 and re.search(r"og[óo]łem", linia, re.IGNORECASE):
            netto, vat, brutto = (kwota_ze_znakiem(k) for k in kwoty[-3:])
        elif len(kwoty) >= 1 and netto is None and re.match(
                r"^\s*(?:[A-Z]\.\s*)?razem", linia, re.IGNORECASE):
            netto = kwota_ze_znakiem(kwoty[-1])
    return netto, vat, brutto


def odczytaj_tabele_rozliczenia(tekst: str, *,
                                kwota_do_zaplaty: int | None = None) -> AnalizaSkladnikow | None:
    """Składniki z warstwy PDF albo None, gdy suma nie potwierdza odczytu."""
    linie = _linie_dokladne(tekst)
    surowe = [w for w in (_wiersz(linia) for linia in linie) if w is not None]
    netto, vat, brutto = _sumy(linie)
    if not surowe or netto is None:
        return None
    wiersze = []
    for dane in surowe:
        try:
            skladnik = utworz_skladnik(
                nazwa=dane["nazwa"], netto=dane["wartosc_netto"],
                okres_od=dane["okres_od"] or None, okres_do=dane["okres_do"] or None,
                ilosc=dane["ilosc"], jednostka=dane["jednostka"],
                cena_netto=dane["cena_netto"], stawka_vat=dane["stawka_vat"],
                szczegoly=dane["szczegoly"],
            )
        except ValueError:
            return None
        wiersze.append(WierszSkladnika(dane, skladnik, True, "Odczytane z tabeli PDF — sprawdź"))
    if sum(w.skladnik.netto_grosze for w in wiersze) != netto:
        return None  # twarda kontrola: bez zgodnej sumy nie ufamy regule
    return przelicz(tuple(wiersze), razem_netto=netto, razem_vat=vat, razem_brutto=brutto,
                    kwota_do_zaplaty=kwota_do_zaplaty)
