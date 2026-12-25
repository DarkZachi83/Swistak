# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Odczyt tekstu PDF / OCR skanów. Bez rozpoznawania pól rachunku.

LLM-first: ten moduł WYŁĄCZNIE pozyskuje tekst i przekazuje go później
do Ollamy. Nie dopasowuje kwot, terminów ani dostawców za pomocą reguł.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

import pdfplumber

from uslugi.geometria import Zaznaczenie
from uslugi.rasteryzacja import SilnikRasteryzacji, rasteryzuj_strone


class BladOdczytu(RuntimeError):
    """Odczyt nie może zostać wykonany lub brakuje silnika OCR."""


class OdczytAnulowany(BladOdczytu):
    """Użytkownik przerwał przetwarzanie."""


SilnikOCR = Literal["auto", "tesseract", "model"]
SILNIKI_OCR = ("auto", "tesseract", "model")
# (pdf, strona 0-based, zaznaczenie, przerwij) → tekst przepisany przez model
OcrModelemFn = Callable[..., str]

INSTRUKCJA_TESSERACT = (
    "Linux: sudo apt install tesseract-ocr tesseract-ocr-pol tesseract-ocr-eng; "
    "Windows: zainstaluj Tesseract z danymi „pol” i dodaj go do PATH. "
    "Możesz też wybrać OCR lokalnym modelem w Ustawieniach."
)


def problem_tesseracta(jezyk: str = "pol+eng") -> str | None:
    """Opis brakującego elementu Tesseracta albo None, gdy wszystko działa."""
    try:
        import pytesseract
    except ImportError:
        return "Brak pakietu Python pytesseract (requirements.txt)."
    try:
        pytesseract.get_tesseract_version()
    except pytesseract.TesseractNotFoundError:
        return "Nie znaleziono programu Tesseract OCR. " + INSTRUKCJA_TESSERACT
    except Exception as blad:  # noqa: BLE001 - diagnostyka środowiska
        return f"Tesseract OCR nie uruchamia się ({blad}). " + INSTRUKCJA_TESSERACT
    try:
        dostepne = set(pytesseract.get_languages(config=""))
    except Exception:  # noqa: BLE001 - starsze wersje bez --list-langs
        return None
    brakujace = [j for j in jezyk.split("+") if j and j not in dostepne]
    if brakujace:
        return ("Brak danych językowych Tesseract OCR: " + ", ".join(brakujace)
                + ". " + INSTRUKCJA_TESSERACT)
    return None


@dataclass(frozen=True)
class TekstStrony:
    strona: int  # 0-based
    tekst: str
    metoda: str  # 'tekst', 'ocr', 'brak'


@dataclass(frozen=True)
class WynikOdczytu:
    strony: tuple[TekstStrony, ...]

    @property
    def tekst_dla_llm(self) -> str:
        """Zachowaj numery stron i ich kolejność, nie wykonuj interpretacji."""
        return "\n\n".join(
            f"=== STRONA {s.strona + 1} (metoda: {s.metoda}) ===\n{s.tekst}"
            for s in self.strony if s.tekst.strip()
        )

    @property
    def czy_pusty(self) -> bool:
        return not any(s.tekst.strip() for s in self.strony)


_CID = re.compile(r"\(cid:\d+\)\s?")
_SKLEJONE_DATY = re.compile(r"(\d{2}\.\d{2}\.\d{4})(?=\d{2}\.\d{2}\.\d{4})")
PROG_SMIECI = 0.3  # udział usuniętych znaków, od którego strona idzie do OCR
# Znacznik uzupełnienia OCR po dokładnej warstwie tekstowej tej samej strony.
ZNACZNIK_UZUPELNIENIA_OCR = "[UZUPEŁNIENIE OCR — może zawierać błędy odczytu]"


def oczysc_warstwe_tekstowa(tekst: str) -> tuple[str, float]:
    """Usuń artefakty warstwy PDF; zwróć (tekst, udział usuniętych znaków).

    * ``(cid:123)`` — glify czcionek bez mapowania na znaki,
    * wiersze z obróconego tekstu, rozbite na pojedyncze litery
      („O P ul G d . b J N a io …”).
    Nie zmienia treści czytelnych wierszy.
    """
    if not tekst:
        return "", 0.0
    # Sklejone daty z kolumn tabeli („01.09.202531.10.2025”) → dwie daty.
    tekst = _SKLEJONE_DATY.sub(r"\1 ", tekst)
    bez_cid = _CID.sub("", tekst)
    wiersze = []
    for wiersz in bez_cid.splitlines():
        tokeny = wiersz.split()
        if len(tokeny) >= 12 and sum(len(x) == 1 for x in tokeny) / len(tokeny) > 0.6:
            continue
        wiersze.append(wiersz.rstrip())
    czysty = "\n".join(wiersze).strip()
    return czysty, 1 - len(czysty) / max(len(tekst.strip()), 1)


def _sprawdz_anulowanie(przerwij: threading.Event | None) -> None:
    if przerwij is not None and przerwij.is_set():
        raise OdczytAnulowany("Odczyt anulowano")


def _bbox(page, region: Zaznaczenie) -> tuple[float, float, float, float]:
    if not (0 <= region.lewo < region.prawo <= 1 and
            0 <= region.gora < region.dol <= 1):
        raise ValueError("Niepoprawne współrzędne zaznaczenia PDF")
    # pdfplumber: x0, top, x1, bottom względem górnego lewego rogu strony.
    return (
        float(region.lewo * page.width),
        float(region.gora * page.height),
        float(region.prawo * page.width),
        float(region.dol * page.height),
    )


def _uruchom_ocr(
    sciezka: Path, numer_strony: int, region: Zaznaczenie | None,
    dpi: int, jezyk: str, silnik: SilnikRasteryzacji = "pdfium",
) -> str:
    """Wybrany rasteryzator → obraz PIL → lokalny Tesseract."""
    try:
        import pytesseract
        with rasteryzuj_strone(sciezka, numer_strony, dpi, silnik) as obraz:
            if region is not None:
                szer, wys = obraz.size
                ramka = (
                    round(region.lewo * szer), round(region.gora * wys),
                    round(region.prawo * szer), round(region.dol * wys),
                )
                if ramka[2] <= ramka[0] or ramka[3] <= ramka[1]:
                    raise BladOdczytu("Zaznaczony obszar ma zerowy rozmiar")
                with obraz.crop(ramka) as wycinek:
                    return pytesseract.image_to_string(
                        wycinek, lang=jezyk, config="--psm 6", timeout=90,
                    ).strip()
            return pytesseract.image_to_string(
                obraz, lang=jezyk, config="--psm 3", timeout=90,
            ).strip()
    except (OdczytAnulowany, BladOdczytu):
        raise
    except Exception as blad:
        if type(blad).__name__ == "TesseractNotFoundError":
            raise BladOdczytu(
                "Nie znaleziono programu Tesseract OCR. " + INSTRUKCJA_TESSERACT
            ) from blad
        raise BladOdczytu(
            "OCR nie powiódł się. Sprawdź PDFium, Tesseract i dane językowe "
            f"(pol+eng). Dla opcjonalnego Popplera wymagane są "
            f"requirements-compare.txt i pdftoppm. Szczegóły: {blad}"
        ) from blad


def _ocr_modelem(
    ocr_modelem: OcrModelemFn | None, sciezka: Path, numer_strony: int,
    region: Zaznaczenie | None, przerwij: threading.Event | None,
) -> str:
    if ocr_modelem is None:
        raise BladOdczytu("Wybierz lokalny model Ollama do OCR w Ustawieniach")
    from ai_core.errors import TaskCancelled

    try:
        return (ocr_modelem(sciezka, numer_strony, region, przerwij) or "").strip()
    except TaskCancelled as blad:
        raise OdczytAnulowany("Odczyt anulowano") from blad
    except BladOdczytu:
        raise
    except Exception as blad:  # noqa: BLE001 - komunikat bez treści dokumentu
        raise BladOdczytu(str(blad)) from blad


def odczytaj_pdf(
    sciezka: str | Path,
    obszar: Zaznaczenie | None = None,
    *,
    z_ocr: bool = True,
    dpi: int = 220,
    jezyk: str = "pol+eng",
    przerwij: threading.Event | None = None,
    maks_stron: int = 50,
    silnik_rasteryzacji: SilnikRasteryzacji = "pdfium",
    silnik_ocr: SilnikOCR = "tesseract",
    ocr_modelem: OcrModelemFn | None = None,
) -> WynikOdczytu:
    """Pozyskaj tekst z warstwy PDF, a dla stron bez tekstu uruchom OCR.

    OCR jest fallbackiem *technicznym* dla brakującej warstwy tekstowej,
    NIE fallbackiem rozpoznawania informacji, za które odpowiada LLM.
    Zaznaczenie dotyczy jednej strony i jest niezależne od zoomu GUI.

    ``silnik_ocr``: ``tesseract`` (domyślnie), ``model`` — przepisanie
    strony lokalnym modelem vision (metoda ``ocr_ai``), ``auto`` — Tesseract,
    a gdy go brak albo nic nie odczytał, model lokalny.
    """
    plik = Path(sciezka).expanduser()
    if not plik.is_file() or plik.suffix.lower() != ".pdf":
        raise BladOdczytu("Nie znaleziono pliku PDF")
    if not (100 <= dpi <= 400):
        raise ValueError("DPI OCR musi być w zakresie 100–400")
    if maks_stron < 1:
        raise ValueError("Limit stron musi być dodatni")
    if silnik_rasteryzacji not in ("pdfium", "poppler"):
        raise ValueError("Nieznany silnik rasteryzacji")
    if silnik_ocr not in SILNIKI_OCR:
        raise ValueError("Nieznany silnik OCR")
    if silnik_ocr == "model" and ocr_modelem is None:
        raise BladOdczytu("Wybierz lokalny model Ollama do OCR w Ustawieniach")
    if silnik_ocr == "auto" and ocr_modelem is None:
        silnik_ocr = "tesseract"
    _sprawdz_anulowanie(przerwij)
    tesseract_problem: list[str | None] = []  # sprawdzany raz, leniwie

    def ocr_strony(numer: int, prog: int) -> tuple[str, str]:
        if silnik_ocr == "model":
            return _ocr_modelem(ocr_modelem, plik, numer, obszar, przerwij), "ocr_ai"
        if silnik_ocr == "tesseract":
            return _uruchom_ocr(
                plik, numer, obszar, dpi, jezyk, silnik_rasteryzacji
            ), "ocr"
        # auto: najpierw niezależny Tesseract, potem model lokalny.
        if not tesseract_problem:
            tesseract_problem.append(problem_tesseracta(jezyk))
        tekst_t = ""
        if tesseract_problem[0] is None:
            try:
                tekst_t = _uruchom_ocr(plik, numer, obszar, dpi, jezyk, silnik_rasteryzacji)
            except OdczytAnulowany:
                raise
            except BladOdczytu:
                tekst_t = ""
            if len(tekst_t) >= prog:
                return tekst_t, "ocr"
        _sprawdz_anulowanie(przerwij)
        try:
            return _ocr_modelem(ocr_modelem, plik, numer, obszar, przerwij), "ocr_ai"
        except OdczytAnulowany:
            raise
        except BladOdczytu:
            if tekst_t:
                return tekst_t, "ocr"
            raise
    wynik: list[TekstStrony] = []
    try:
        with pdfplumber.open(plik) as pdf:
            liczba = len(pdf.pages)
            if liczba == 0:
                raise BladOdczytu("Dokument PDF nie ma stron")
            if liczba > maks_stron and obszar is None:
                raise BladOdczytu(
                    f"Dokument ma {liczba} stron; limit automatycznego odczytu to "
                    f"{maks_stron}. Zaznacz pojedynczy obszar."
                )
            if obszar is not None and not (0 <= obszar.strona < liczba):
                raise BladOdczytu("Wybrana strona nie istnieje w PDF")

            indeksy = [obszar.strona] if obszar else range(liczba)
            for numer in indeksy:
                _sprawdz_anulowanie(przerwij)
                strona = pdf.pages[numer]
                fragment = strona.crop(_bbox(strona, obszar)) if obszar else strona
                try:
                    tekst = (fragment.extract_text() or "").strip()
                except Exception as blad:
                    raise BladOdczytu(
                        f"Nie udało się przeczytać warstwy tekstowej strony {numer + 1}"
                    ) from blad
                tekst, smieci = oczysc_warstwe_tekstowa(tekst)
                # Nieliczne znaki mogą pochodzić np. ze stopki zeskanowanej strony.
                prog = 4 if obszar else 15
                metoda = "tekst" if len(tekst) >= prog else "brak"
                if metoda == "tekst" and smieci >= PROG_SMIECI and z_ocr:
                    # Warstwa w dużej części nieczytelna (np. obrócone blankiety).
                    # Czytelne wiersze warstwy PDF są DOKŁADNE (cyfry kont, kwot),
                    # więc zostają; OCR jest tylko oznaczonym uzupełnieniem.
                    _sprawdz_anulowanie(przerwij)
                    try:
                        tekst_ocr, metoda_ocr = ocr_strony(numer, prog)
                    except OdczytAnulowany:
                        raise
                    except BladOdczytu:
                        tekst_ocr = ""
                    if len(tekst_ocr) >= prog:
                        tekst = (f"{tekst}\n\n{ZNACZNIK_UZUPELNIENIA_OCR}\n{tekst_ocr}"
                                 if len(tekst) >= prog else tekst_ocr)
                        metoda = ("tekst_" if len(tekst) > len(tekst_ocr) else "") + metoda_ocr
                if metoda == "brak" and z_ocr:
                    _sprawdz_anulowanie(przerwij)
                    tekst_ocr, metoda_ocr = ocr_strony(numer, prog)
                    _sprawdz_anulowanie(przerwij)
                    if tekst_ocr:
                        tekst, metoda = tekst_ocr, metoda_ocr
                elif metoda == "brak" and tekst:
                    metoda = "tekst"  # zachowaj krótki odczyt przy wyłączonym OCR
                wynik.append(TekstStrony(numer, tekst, metoda))
                strona.flush_cache()
                _sprawdz_anulowanie(przerwij)
    except (BladOdczytu, ValueError):
        raise
    except Exception as blad:
        raise BladOdczytu(f"Nie można odczytać dokumentu PDF: {blad}") from blad
    return WynikOdczytu(tuple(wynik))
