# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Praca PDF/OCR poza głównym wątkiem Qt; bez dostępu do elementów GUI."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from uslugi.geometria import Zaznaczenie
from uslugi.odczyt_pdf import OdczytAnulowany, odczytaj_pdf


class SygnalyOdczytu(QObject):
    gotowe = Signal(object)
    blad = Signal(str)
    anulowano = Signal()
    brak_wizji = Signal(str, object)  # model OCR bez wizji, modele z wizją


class ZadanieOdczytu(QRunnable):
    def __init__(self, sciezka: Path, obszar: Zaznaczenie | None = None, *,
                 silnik_ocr: str = "tesseract", model_ocr: str | None = None,
                 limit_czasu: float | None = None):
        super().__init__()
        self.sciezka = Path(sciezka)
        self.obszar = obszar
        self.silnik_ocr = silnik_ocr
        self.przerwij = threading.Event()
        self.sygnaly = SygnalyOdczytu()
        self.ocr_modelem = None
        if silnik_ocr != "tesseract" and model_ocr:
            from uslugi.ocr_llm import OcrModelem

            self.ocr_modelem = (
                OcrModelem(model_ocr, limit_czasu=limit_czasu)
                if limit_czasu else OcrModelem(model_ocr)
            )

    def anuluj(self) -> None:
        """Przerwij odczyt, także trwające zapytanie OCR do Ollamy."""
        self.przerwij.set()
        if self.ocr_modelem is not None:
            self.ocr_modelem.anuluj()

    @Slot()
    def run(self) -> None:
        try:
            wynik = odczytaj_pdf(
                self.sciezka, self.obszar, przerwij=self.przerwij,
                silnik_ocr=self.silnik_ocr, ocr_modelem=self.ocr_modelem,
            )
        except OdczytAnulowany:
            self.sygnaly.anulowano.emit()
        except Exception as blad:
            from uslugi.ocr_llm import BrakWizjiOCR

            if isinstance(blad, BrakWizjiOCR) and not self.przerwij.is_set():
                from uslugi.modele_wizji import zainstalowane_z_wizja

                try:
                    zainstalowane = zainstalowane_z_wizja()
                except Exception:  # noqa: BLE001
                    zainstalowane = []
                self.sygnaly.brak_wizji.emit(blad.model_id, zainstalowane)
                return
            if self.przerwij.is_set():
                self.sygnaly.anulowano.emit()
            else:
                self.sygnaly.blad.emit(str(blad))
        else:
            self.sygnaly.gotowe.emit(wynik)
