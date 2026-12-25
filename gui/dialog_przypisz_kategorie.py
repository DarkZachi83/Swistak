# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Okno po analizie nowej faktury: „przypisz kategorię”.

Pojawia się, gdy dla faktury nie ma kategorii z zatwierdzonego wzorca
(np. pierwsza faktura od dostawcy). Propozycja AI jest tylko zaznaczona.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from i18n import t


class DialogPrzypiszKategorie(QDialog):
    """Wynik: ``akcja`` ∈ {"przypisz", "dodaj", None}; ``wybrana`` — nazwa."""

    def __init__(self, parent, kategorie: list[str], *, propozycja: str | None = None,
                 dostawca: str | None = None):
        super().__init__(parent)
        self.setObjectName("dialogPrzypiszKategorie")
        self.setWindowTitle(t("category_prompt.title"))
        self.setMinimumWidth(480)
        self.akcja: str | None = None
        self.wybrana: str | None = None

        uklad = QVBoxLayout(self)
        naglowek = QLabel("⚠ " + t("category_prompt.headline"))
        naglowek.setObjectName("pulpitTytul")
        naglowek.setWordWrap(True)
        uklad.addWidget(naglowek)
        opis = QLabel(t("category_prompt.body_supplier", supplier=dostawca) if dostawca
                      else t("category_prompt.body"))
        opis.setWordWrap(True)
        uklad.addWidget(opis)

        self.lista = QComboBox()
        self.lista.setObjectName("listaPrzypiszKategorie")
        self.lista.addItem(t("ai.category_placeholder"), "")
        for nazwa in kategorie:
            etykieta = nazwa + (t("category_prompt.ai_mark") if nazwa == propozycja else "")
            self.lista.addItem(etykieta, nazwa)
        if propozycja and self.lista.findData(propozycja) >= 0:
            self.lista.setCurrentIndex(self.lista.findData(propozycja))
        self.lista.currentIndexChanged.connect(self._odswiez)
        uklad.addWidget(self.lista)
        wskazowka = QLabel(t("category_prompt.hint"))
        wskazowka.setObjectName("podpowiedz")
        wskazowka.setWordWrap(True)
        uklad.addWidget(wskazowka)

        dol = QHBoxLayout()
        self.btn_dodaj = QPushButton(t("ai.category_add"))
        self.btn_dodaj.clicked.connect(self._dodaj)
        dol.addWidget(self.btn_dodaj)
        dol.addStretch()
        self.btn_pozniej = QPushButton(t("category_prompt.later"))
        self.btn_pozniej.clicked.connect(self.reject)
        dol.addWidget(self.btn_pozniej)
        self.btn_przypisz = QPushButton(t("category_prompt.assign"))
        self.btn_przypisz.setDefault(True)
        self.btn_przypisz.clicked.connect(self._przypisz)
        dol.addWidget(self.btn_przypisz)
        uklad.addLayout(dol)
        self._odswiez()

    def _odswiez(self) -> None:
        self.btn_przypisz.setEnabled(bool(self.lista.currentData()))

    def _przypisz(self) -> None:
        if not self.lista.currentData():
            return
        self.akcja, self.wybrana = "przypisz", self.lista.currentData()
        self.accept()

    def _dodaj(self) -> None:
        self.akcja = "dodaj"
        self.accept()
