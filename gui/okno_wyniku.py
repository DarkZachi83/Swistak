# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Osobne okno „Wynik analizy” z zakładkami Faktura i Składniki.

Okno nie blokuje programu: podgląd PDF w głównym oknie zostaje dostępny.
Karty są PRZENOSZONE z panelu Analizy AI (nie kopiowane), więc walidacja,
wybór kategorii i przenoszenie do formularza działają bez zmian.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QGuiApplication
from PySide6.QtWidgets import QDialog, QTabWidget, QVBoxLayout, QWidget

from i18n import t


class OknoWynikuAnalizy(QDialog):
    zamknieto = Signal()

    def __init__(self, parent: QWidget | None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("oknoWynikuAnalizy")
        self.setModal(False)
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        uklad = QVBoxLayout(self)
        uklad.setContentsMargins(8, 8, 8, 8)
        self.zakladki = QTabWidget()
        self.zakladki.setObjectName("zakladkiWynikuAnalizy")
        uklad.addWidget(self.zakladki)
        self.przetlumacz()

    def przetlumacz(self) -> None:
        self.setWindowTitle(t("result_window.title"))

    def ustaw_rozmiar_poczatkowy(self) -> None:
        """Duże okno (ok. 80% ekranu), wyśrodkowane — tabela ma gdzie się zmieścić."""
        ekran = (self.parentWidget().screen() if self.parentWidget() is not None
                 else QGuiApplication.primaryScreen())
        if ekran is None:
            self.resize(1200, 800)
            return
        obszar = ekran.availableGeometry()
        self.resize(int(obszar.width() * 0.8), int(obszar.height() * 0.8))
        self.move(obszar.center() - self.rect().center())

    def closeEvent(self, zdarzenie: QCloseEvent) -> None:  # noqa: N802 - API Qt
        super().closeEvent(zdarzenie)
        self.zamknieto.emit()

    def done(self, wynik: int) -> None:
        super().done(wynik)
        self.zamknieto.emit()
