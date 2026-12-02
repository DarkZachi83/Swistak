# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Lokalne obrazy stron PDF dla multimodalnej analizy faktury.

Obrazów nie zapisujemy do archiwum ani na dysk; trafiają tylko do
lokalnej Ollamy. Ograniczenia chronią RAM i zapobiegają cichej utracie stron.
"""
from __future__ import annotations

import base64
import io
import threading
from pathlib import Path

from PIL import Image

from ai_core.errors import TaskCancelled
from uslugi.geometria import Zaznaczenie
from uslugi.rasteryzacja import _BLOKADA_PDFIUM, rasteryzuj_strone

MAKS_STRON_WIZJI = 6
MAKS_BOK_OBRAZU = 1600
# Mniejszy wariant, gdy obrazy nie mieszczą się w kontekście modelu.
MAKS_BOK_OBRAZU_ZMNIEJSZONY = 1100
MAKS_BAJTOW_OBRAZU = 2_000_000
MAKS_BAJTOW_CALOSCI = 9_000_000


def _koduj_jpeg(obraz: Image.Image, maks_bok: int) -> bytes:
    obraz.thumbnail((maks_bok, maks_bok), Image.Resampling.LANCZOS)
    bufor = io.BytesIO()
    obraz.save(bufor, format="JPEG", quality=80)
    dane = bufor.getvalue()
    if len(dane) > MAKS_BAJTOW_OBRAZU:
        bufor = io.BytesIO()
        obraz.save(bufor, format="JPEG", quality=60)
        dane = bufor.getvalue()
    return dane


def obraz_do_ocr(
    sciezka: str | Path, numer_strony: int, obszar: Zaznaczenie | None = None,
    *, maks_bok: int = MAKS_BOK_OBRAZU, dpi: int = 200,
) -> str:
    """Jedna strona (lub zaznaczony fragment) jako base64 JPEG dla OCR modelem.

    Obraz istnieje wyłącznie w pamięci; nic nie trafia na dysk.
    """
    with rasteryzuj_strone(Path(sciezka).expanduser(), numer_strony, dpi=dpi) as oryginal:
        if obszar is not None:
            szer, wys = oryginal.size
            ramka = (
                round(obszar.lewo * szer), round(obszar.gora * wys),
                round(obszar.prawo * szer), round(obszar.dol * wys),
            )
            if ramka[2] <= ramka[0] or ramka[3] <= ramka[1]:
                raise ValueError("Zaznaczony obszar ma zerowy rozmiar")
            obraz = oryginal.crop(ramka)
        else:
            obraz = oryginal.copy()
    try:
        dane = _koduj_jpeg(obraz, maks_bok)
    finally:
        obraz.close()
    if len(dane) > MAKS_BAJTOW_OBRAZU:
        raise ValueError("Obraz strony jest zbyt duży do bezpiecznego odczytu AI")
    return base64.b64encode(dane).decode("ascii")


def przygotuj_obrazy_faktury(
    sciezka: str | Path, *, przerwij: threading.Event | None = None,
    maks_bok: int = MAKS_BOK_OBRAZU,
) -> list[str]:
    """Zakoduj WSZYSTKIE strony PDF albo zgłoś jawny błąd limitu."""
    plik = Path(sciezka).expanduser()
    if not plik.is_file() or plik.suffix.casefold() != ".pdf":
        raise ValueError("Nie znaleziono oryginalnego dokumentu PDF")
    import pypdfium2 as pdfium

    with _BLOKADA_PDFIUM:
        with pdfium.PdfDocument(str(plik)) as dokument:
            liczba = len(dokument)
    if not 1 <= liczba <= MAKS_STRON_WIZJI:
        raise ValueError(
            f"Analiza obrazu obsługuje od 1 do {MAKS_STRON_WIZJI} stron PDF; "
            f"dokument ma {liczba} stron. Nie pominięto żadnej strony po cichu."
        )

    obrazy: list[str] = []
    razem = 0
    for numer in range(liczba):
        if przerwij is not None and przerwij.is_set():
            raise TaskCancelled("Anulowano analizę obrazu")
        with rasteryzuj_strone(plik, numer, dpi=150) as oryginal:
            obraz = oryginal.copy()
            try:
                dane = _koduj_jpeg(obraz, maks_bok)
            finally:
                obraz.close()
        razem += len(dane)
        if len(dane) > MAKS_BAJTOW_OBRAZU or razem > MAKS_BAJTOW_CALOSCI:
            raise ValueError("Obrazy faktury są zbyt duże do bezpiecznej analizy AI")
        obrazy.append(base64.b64encode(dane).decode("ascii"))
    if przerwij is not None and przerwij.is_set():
        raise TaskCancelled("Anulowano analizę obrazu")
    return obrazy
