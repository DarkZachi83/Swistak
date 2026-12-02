# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Asynchroniczna analiza przez lokalną Ollamę: żadnych zmian w bazie."""
from __future__ import annotations

import threading
import copy
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from ai_core.errors import ExtractionContextExceeded, ModelWithoutVision
from uslugi.analiza_ai_core import analizuj_przez_ai_core


class SygnalyAnalizy(QObject):
    etap = Signal(int, str)  # prepare / ollama / validate
    gotowe = Signal(int, object)  # dokument_id, AnalizaModelu
    blad = Signal(int, str)
    anulowano = Signal(int)
    # dokument_id, model bez wizji, zainstalowane modele z wizją, zablokowano
    brak_wizji = Signal(int, str, object, bool)


class ZadanieAnalizy(QRunnable):
    def __init__(self, dokument_id: int, tekst: str, kategorie: list[str],
                 model: str, wzorzec: dict | None = None,
                 model_ekstrakcji: str | None = None,
                 sciezka_pdf: Path | None = None,
                 limit_czasu: int | None = None):
        super().__init__()
        self.dokument_id = dokument_id
        self.tekst = tekst
        self.kategorie = list(kategorie)
        self.model = model
        self.model_ekstrakcji = model_ekstrakcji
        self.wzorzec = copy.deepcopy(wzorzec)
        self.sciezka_pdf = sciezka_pdf
        self.limit_czasu = limit_czasu
        self.przerwij = threading.Event()
        self._lock = threading.Lock()
        self._provider = None
        self._task_id = ""
        self.sygnaly = SygnalyAnalizy()

    def _podlacz_provider(self, provider, task_id: str) -> None:
        with self._lock:
            self._provider = provider if task_id else None
            self._task_id = task_id
            cancelled = self.przerwij.is_set()
        if cancelled and task_id:
            provider.cancel(task_id)

    def anuluj(self) -> None:
        """Best effort: przerwij sieć Ollamy oraz odrzuć spóźniony wynik."""
        self.przerwij.set()
        with self._lock:
            provider, task_id = self._provider, self._task_id
        if provider is not None and task_id:
            provider.cancel(task_id)

    @Slot()
    def run(self) -> None:
        if self.przerwij.is_set():
            self.sygnaly.anulowano.emit(self.dokument_id)
            return
        try:
            self.sygnaly.etap.emit(self.dokument_id, "prepare")
            wynik = analizuj_przez_ai_core(
                self.tekst, self.kategorie, self.model, wzorzec=self.wzorzec,
                model_ekstrakcji=self.model_ekstrakcji,
                postep=lambda etap: self.sygnaly.etap.emit(self.dokument_id, etap),
                przerwij=self.przerwij, podlacz_provider=self._podlacz_provider,
                **({"sciezka_pdf": self.sciezka_pdf} if self.sciezka_pdf is not None else {}),
                **({"timeout": self.limit_czasu} if self.limit_czasu else {}),
                skladniki=True,
            )
        except ModelWithoutVision as blad:
            if self.przerwij.is_set():
                self.sygnaly.anulowano.emit(self.dokument_id)
            else:
                self.sygnaly.brak_wizji.emit(
                    self.dokument_id, blad.model_id, self._zainstalowane_z_wizja(), True,
                )
        except Exception as blad:
            if self.przerwij.is_set():
                self.sygnaly.anulowano.emit(self.dokument_id)
            else:
                komunikat = blad.code if isinstance(blad, ExtractionContextExceeded) else str(blad)
                self.sygnaly.blad.emit(self.dokument_id, komunikat)
        else:
            if self.przerwij.is_set():
                self.sygnaly.anulowano.emit(self.dokument_id)
            else:
                self.sygnaly.gotowe.emit(self.dokument_id, wynik)
                if getattr(wynik, "powod_awaryjny", "") == "brak_wizji":
                    self.sygnaly.brak_wizji.emit(
                        self.dokument_id, getattr(wynik, "model", ""),
                        self._zainstalowane_z_wizja(), False,
                    )

    @staticmethod
    def _zainstalowane_z_wizja() -> list[str]:
        from uslugi.modele_wizji import zainstalowane_z_wizja

        try:
            return zainstalowane_z_wizja()
        except Exception:  # noqa: BLE001 - poradnik działa także bez listy
            return []
