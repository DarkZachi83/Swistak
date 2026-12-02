# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Osadzony formularz konfiguracji modeli z jawnym zapisem zmian."""
from __future__ import annotations

from PySide6.QtCore import QThreadPool, QTimer, Slot
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox,
    QVBoxLayout, QWidget,
)

from gui.dialog_modele_lokalne import DialogModeleLokalne
from gui.modele_worker import ZadanieListyOllama
from gui.poradnik_worker import ZadanieListyWizji, ZadanieWizjiModelu
from i18n import t
from ustawienia import AI_TIMEOUT_RANGE, DEFAULTS, OCR_ENGINES, SPECIALIST_ROLES


class Ustawienia(QWidget):
    def __init__(self, katalog, zapisz):
        super().__init__()
        self.setObjectName("ustawieniaSwistaka")
        self.zapisz = zapisz
        self._stan = {}
        self._zadanie = None
        self._status = ("settings.models_loading", {})
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        tresc = QWidget()
        body = QScrollArea()
        body.setFrameShape(QFrame.Shape.NoFrame)
        body.setWidgetResizable(True)
        body.setWidget(tresc)
        outer_layout.addWidget(body, 1)
        layout = QVBoxLayout(tresc)
        layout.setContentsMargins(6, 2, 8, 8)
        layout.setSpacing(12)
        self._napisy = []
        tytul = self._etykieta("settings.title")
        tytul.setObjectName("pulpitTytul")
        layout.addWidget(tytul)
        layout.addWidget(self._etykieta("settings.help"))
        layout.addWidget(self._etykieta("settings.model"))

        self.model = QComboBox()
        self.model.setObjectName("ustawieniaListaModeli")
        self.model.setEditable(True)
        self.model.setMinimumHeight(32)
        self.model.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model.setMinimumContentsLength(22)
        layout.addWidget(self.model)
        row = QHBoxLayout()
        self.szukaj = QPushButton()
        self.szukaj.setObjectName("ustawieniaSzukajLokalnie")
        self.szukaj.clicked.connect(self._wybierz_model)
        row.addWidget(self.szukaj)
        row.addStretch()
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setObjectName("ustawieniaStatusModeli")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        # Znacznik dla początkujących: czy model odczyta skan faktury.
        self._wizja: dict[str, object] = {}
        self._sprawdzane: set[str] = set()
        self._zadania_wizji: list = []
        self.wizja_modelu = QLabel()
        self.wizja_modelu.setObjectName("ustawieniaWizjaModelu")
        self.wizja_modelu.setWordWrap(True)
        self.btn_jakie_modele = QPushButton()
        self.btn_jakie_modele.setObjectName("ustawieniaJakieModele")
        self.btn_jakie_modele.clicked.connect(self._pokaz_poradnik)
        wiersz_wizji = QHBoxLayout()
        wiersz_wizji.addWidget(self.wizja_modelu, 1)
        wiersz_wizji.addWidget(self.btn_jakie_modele)
        layout.addLayout(wiersz_wizji)
        self._timer_wizji = QTimer(self)
        self._timer_wizji.setSingleShot(True)
        self._timer_wizji.setInterval(500)
        self._timer_wizji.timeout.connect(self._sprawdz_wizje)
        self.model.currentTextChanged.connect(lambda _tekst: self._odswiez_wizje())

        layout.addWidget(self._etykieta("settings.model_scan_dir"))
        self.katalog_modeli = QLineEdit()
        self.katalog_modeli.setObjectName("ustawieniaKatalogModeli")
        self.katalog_modeli.setReadOnly(True)
        layout.addWidget(self.katalog_modeli)
        note = self._etykieta("settings.model_hint")
        note.setObjectName("ustawieniaOpisModeli")
        layout.addWidget(note)

        self.specjalisci = QGroupBox()
        self.specjalisci.setObjectName("ustawieniaModeleSpecjalistyczne")
        roles = QFormLayout(self.specjalisci)
        roles.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.wybor_roli = {}
        for rola in SPECIALIST_ROLES:
            combo = QComboBox()
            combo.setObjectName("specialistModel_" + rola)
            combo.addItem("", "")
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(22)
            roles.addRow(self._etykieta("settings.specialists." + rola), combo)
            self.wybor_roli[rola] = combo
        layout.addWidget(self.specjalisci)

        self.grupa_ocr = QGroupBox()
        self.grupa_ocr.setObjectName("ustawieniaOCR")
        ocr = QFormLayout(self.grupa_ocr)
        ocr.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.silnik_ocr = QComboBox()
        self.silnik_ocr.setObjectName("ustawieniaSilnikOCR")
        for silnik in OCR_ENGINES:
            self.silnik_ocr.addItem("", silnik)
        ocr.addRow(self._etykieta("settings.ocr.engine"), self.silnik_ocr)
        self.model_ocr = QComboBox()
        self.model_ocr.setObjectName("ustawieniaModelOCR")
        self.model_ocr.addItem("", "")
        self.model_ocr.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_ocr.setMinimumContentsLength(22)
        ocr.addRow(self._etykieta("settings.ocr.model"), self.model_ocr)
        self.wizja_ocr = QLabel()
        self.wizja_ocr.setObjectName("ustawieniaWizjaOCR")
        self.wizja_ocr.setWordWrap(True)
        ocr.addRow(self.wizja_ocr)
        self.model_ocr.currentIndexChanged.connect(lambda _i: self._odswiez_wizje())
        self.limit_czasu = QSpinBox()
        self.limit_czasu.setObjectName("ustawieniaLimitCzasuAI")
        self.limit_czasu.setRange(*AI_TIMEOUT_RANGE)
        self.limit_czasu.setSingleStep(30)
        ocr.addRow(self._etykieta("settings.ai_timeout"), self.limit_czasu)
        opis_ocr = self._etykieta("settings.ocr.hint")
        opis_ocr.setObjectName("ustawieniaOpisOCR")
        ocr.addRow(opis_ocr)
        layout.addWidget(self.grupa_ocr)
        layout.addWidget(self._etykieta("settings.data_dir"))
        folder = QLineEdit(str(katalog))
        folder.setReadOnly(True)
        layout.addWidget(folder)
        self.btn_wzorce = QPushButton()
        layout.addWidget(self.btn_wzorce, 0)
        layout.addStretch()

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self._zastosuj)
        self.buttons.rejected.connect(self._przywroc)
        outer_layout.addWidget(self.buttons)
        self.przetlumacz()

    # --- znacznik obsługi obrazów -------------------------------------
    def _model_ocr_efektywny(self) -> str:
        return (self.model_ocr.currentData() or self.model.currentText()).strip()

    def _odswiez_wizje(self) -> None:
        self._pokaz_wizje()
        self._timer_wizji.start()

    def _sprawdz_wizje(self) -> None:
        for nazwa in {self.model.currentText().strip(), self._model_ocr_efektywny()}:
            if not nazwa or nazwa in self._wizja or nazwa in self._sprawdzane:
                continue
            self._sprawdzane.add(nazwa)
            zadanie = ZadanieWizjiModelu(nazwa)
            zadanie.sygnaly.gotowe.connect(self._wizja_gotowa)
            self._zadania_wizji.append(zadanie)
            QThreadPool.globalInstance().start(zadanie)

    @Slot(str, object)
    def _wizja_gotowa(self, nazwa: str, wynik) -> None:
        self._sprawdzane.discard(nazwa)
        self._zadania_wizji = [z for z in self._zadania_wizji if z.model != nazwa]
        if wynik is not None:  # „nie wiadomo” sprawdzimy ponownie później
            self._wizja[nazwa] = wynik
        else:
            self._wizja.pop(nazwa, None)
        self._pokaz_wizje(nieznane={nazwa} if wynik is None else set())

    def _tekst_wizji(self, nazwa: str, nieznane: set[str]) -> str:
        if not nazwa:
            return ""
        if nazwa in self._wizja:
            klucz = "settings.vision_yes" if self._wizja[nazwa] else "settings.vision_no"
        elif nazwa in nieznane:
            klucz = "settings.vision_unknown"
        else:
            klucz = "settings.vision_checking"
        return t(klucz, model=nazwa)

    def _pokaz_wizje(self, nieznane: set[str] | None = None) -> None:
        nieznane = nieznane or set()
        glowny = self.model.currentText().strip()
        self.wizja_modelu.setText(self._tekst_wizji(glowny, nieznane))
        ocr = self._model_ocr_efektywny()
        self.wizja_ocr.setVisible(bool(ocr) and ocr != glowny)
        self.wizja_ocr.setText(self._tekst_wizji(ocr, nieznane) if ocr != glowny else "")

    def _pokaz_poradnik(self) -> None:
        self.btn_jakie_modele.setEnabled(False)
        zadanie = ZadanieListyWizji()
        zadanie.sygnaly.gotowe.connect(self._otworz_poradnik)
        self._zadanie_listy_wizji = zadanie
        QThreadPool.globalInstance().start(zadanie)

    @Slot(object)
    def _otworz_poradnik(self, zainstalowane) -> None:
        from gui.dialog_brak_wizji import otworz_poradnik

        self.btn_jakie_modele.setEnabled(True)
        self._zadanie_listy_wizji = None
        zainstalowane = list(zainstalowane or [])
        for nazwa in zainstalowane:
            self._wizja[nazwa] = True
        dialog = otworz_poradnik(self, self.model.currentText().strip(),
                                 "informacja", zainstalowane)
        if dialog.akcja == "uzyj" and dialog.wybrany_model:
            self._dodaj_modele([dialog.wybrany_model])
            self.model.setCurrentText(dialog.wybrany_model)
            self._zastosuj()

    def _etykieta(self, klucz):
        label = QLabel()
        label.setWordWrap(True)
        self._napisy.append((label, klucz))
        return label

    def przetlumacz(self):
        for etykieta, klucz in self._napisy:
            etykieta.setText(t(klucz))
        self.szukaj.setText(t("settings.find_models"))
        self.szukaj.setToolTip(t("models.search_hint"))
        self.katalog_modeli.setPlaceholderText(t("models.custom_empty"))
        self.katalog_modeli.setToolTip(t("models.custom_hint"))
        self.specjalisci.setTitle(t("settings.specialists.title"))
        for selector in self.wybor_roli.values():
            selector.setItemText(0, t("settings.specialists.default"))
        self.grupa_ocr.setTitle(t("settings.ocr.title"))
        for indeks in range(self.silnik_ocr.count()):
            self.silnik_ocr.setItemText(
                indeks, t("settings.ocr.engine_" + self.silnik_ocr.itemData(indeks))
            )
        self.model_ocr.setItemText(0, t("settings.ocr.model_default"))
        self.limit_czasu.setSuffix(" s")
        self.btn_jakie_modele.setText(t("settings.vision_help"))
        self._pokaz_wizje()
        self.btn_wzorce.setText(t("patterns.manage"))
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setText(t("settings.apply"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("settings.cancel"))
        klucz, pola = self._status
        self.status.setText(t(klucz, **pola))

    def wczytaj(self, prefs, model):
        self._stan = {"ollama_model": model, "model_scan_dir": prefs.get("model_scan_dir", "")}
        self._stan.update({"model_" + r: prefs.get("model_" + r, "") for r in SPECIALIST_ROLES})
        for klucz in ("ocr_engine", "ocr_model", "ai_timeout_s"):
            self._stan[klucz] = prefs.get(klucz, DEFAULTS[klucz])
        self._przywroc()

    def _przywroc(self):
        if self.model.findText(self._stan["ollama_model"]) < 0:
            self.model.addItem(self._stan["ollama_model"])
        self.model.setCurrentText(self._stan["ollama_model"])
        self.katalog_modeli.setText(self._stan["model_scan_dir"])
        for rola, selector in self.wybor_roli.items():
            wybrany = self._stan["model_" + rola]
            if selector.findData(wybrany) < 0:
                selector.addItem(wybrany, wybrany)
            selector.setCurrentIndex(selector.findData(wybrany))
        indeks = self.silnik_ocr.findData(self._stan.get("ocr_engine", DEFAULTS["ocr_engine"]))
        self.silnik_ocr.setCurrentIndex(max(indeks, 0))
        model_ocr = self._stan.get("ocr_model", "")
        if self.model_ocr.findData(model_ocr) < 0:
            self.model_ocr.addItem(model_ocr, model_ocr)
        self.model_ocr.setCurrentIndex(self.model_ocr.findData(model_ocr))
        try:
            self.limit_czasu.setValue(int(self._stan.get("ai_timeout_s", DEFAULTS["ai_timeout_s"])))
        except ValueError:
            self.limit_czasu.setValue(int(DEFAULTS["ai_timeout_s"]))

    def _ustaw_status(self, klucz, **pola):
        self._status = (klucz, pola)
        self.status.setText(t(klucz, **pola))

    def odswiez_modele(self):
        if self._zadanie is not None:
            return
        self._ustaw_status("settings.models_loading")
        self._zadanie = ZadanieListyOllama()
        self._zadanie.sygnaly.gotowe.connect(self._modele_gotowe)
        QThreadPool.globalInstance().start(self._zadanie)

    def anuluj_odswiezanie(self):
        if self._zadanie is not None:
            self._zadanie.przerwij.set()
            self._zadanie = None

    def _dodaj_modele(self, names):
        selected = self.model.currentText()
        unique = {}
        existing = [self.model.itemText(i) for i in range(self.model.count())]
        for name in [selected, *existing, *names]:
            if isinstance(name, str) and 0 < len(name.strip()) <= 120:
                unique.setdefault(name.strip().casefold(), name.strip())
        self.model.clear()
        self.model.addItems(list(unique.values()))
        self.model.setCurrentText(selected)
        for selector in (*self.wybor_roli.values(), self.model_ocr):
            for name in names:
                if isinstance(name, str) and 0 < len(name.strip()) <= 120:
                    if selector.findData(name.strip()) < 0:
                        selector.addItem(name.strip(), name.strip())

    @Slot(object, str)
    def _modele_gotowe(self, names, error):
        self._zadanie = None
        self._dodaj_modele(names)
        self._odswiez_wizje()
        if error:
            self._ustaw_status("settings.models_unavailable")
        elif names:
            self._ustaw_status("settings.models_found", count=len(names))
        else:
            self._ustaw_status("settings.models_empty")

    def _wybierz_model(self):
        picker = DialogModeleLokalne(self, katalog_uzytkownika=self.katalog_modeli.text())
        result = picker.exec()
        self.katalog_modeli.setText(picker.katalog_uzytkownika)
        self._dodaj_modele(picker.dostepne_modele)
        name = picker.wybrany_model
        if result == QDialog.DialogCode.Accepted and name:
            self._dodaj_modele([name])
            self.model.setCurrentText(name)
            self._ustaw_status("settings.models_found", count=self.model.count())
        picker.deleteLater()

    def _zastosuj(self):
        name = self.model.currentText().strip()
        if not name or len(name) > 120:
            QMessageBox.warning(self, t("settings.title"), t("settings.invalid"))
            return
        zmiany = {"ollama_model": name, "model_scan_dir": self.katalog_modeli.text()}
        zmiany.update({"model_" + r: c.currentData() or "" for r, c in self.wybor_roli.items()})
        zmiany.update({
            "ocr_engine": self.silnik_ocr.currentData() or DEFAULTS["ocr_engine"],
            "ocr_model": self.model_ocr.currentData() or "",
            "ai_timeout_s": str(self.limit_czasu.value()),
        })
        if self.zapisz(zmiany):
            self.wczytaj(zmiany, name)
            self._ustaw_status("settings.saved")
