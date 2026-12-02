# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Zakładka analizy AI i pracy ze wzorcami faktur."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)

from ai_core.errors import ExtractionContextExceeded
from gui.analiza_worker import ZadanieAnalizy
from gui.dialog_wzorca import zaakceptuj_wzorzec
from gui.uklad import Siatka
from i18n import t
from uslugi.analiza_llm import DATY, AnalizaModelu, ETYKIETY, OcenaPola, POLA, ocena_json
from uslugi.daty import data_na_ekran
from uslugi.dopasowanie_wzorca import Dopasowanie, dopasuj, zaproponuj_wzorzec
from uslugi.propozycja_wzorca import zaproponuj_aktualizacje
from uslugi.rachunki import RejestrRachunkow
from uslugi.wzorce import MagazynWzorcow


class ZakladkaAnalizy(QWidget):
    """Konfiguracja analizy, postęp, sprawdzanie wyników i wzorce faktur."""

    pokaz_agenta = Signal()
    wybor_modelu = Signal()
    model_zmieniony = Signal(str)
    wybor_kategorii = Signal()
    analiza_zadana = Signal()
    rozpoczeto = Signal()
    stan_pracy_zmieniony = Signal()
    limit_kontekstu = Signal()
    sugestie_zatwierdzone = Signal(dict)
    wzorzec_odswiezony = Signal()
    status_zmieniony = Signal(str, dict)
    # Poradnik modeli: (klucz ustawień, nazwa modelu)
    model_wizji_wybrany = Signal(str, str)
    odczyt_tekstu_zadany = Signal()
    otworz_ustawienia = Signal()
    # Analiza wymaga odczytu tekstu (OCR): kreator czyta PDF i ponawia analizę.
    odczyt_potrzebny = Signal()
    analiza_zaznaczenia_zadana = Signal()
    qr_zadany = Signal()

    _VALIDATION_KEYS = {
        "Brak danych — uzupełnij ręcznie": "validation.missing",
        "Brak potwierdzenia w tekście": "validation.evidence",
        "Dowód z obrazu niepotwierdzony przez OCR — sprawdź w PDF": "validation.image_unverified",
        "Format poprawny — zweryfikuj z PDF": "validation.valid",
        "Potwierdzone tylko przez OCR modelu AI — sprawdź w PDF": "validation.ocr_ai_only",
        "Dowód zgodny z OCR w przybliżeniu — sprawdź w PDF": "validation.approximate",
        "Potwierdzone ręcznie z PDF — sprawdź przed zapisem": "validation.manual",
        "Wartość niezgodna z fragmentem źródłowym": "validation.value_mismatch",
        "Okres niezgodny z miesiącem rozliczeniowym w PDF": "validation.billing_month",
        "Okres wyliczony z miesiąca rozliczeniowego w PDF — sprawdź": "validation.billing_derived",
        "Niepoprawny numer konta (NRB/IBAN lub suma kontrolna). Sprawdź go z oryginalnym rachunkiem.": "validation.account",
        "Kategoria spoza listy Świstaka": "validation.category",
        "Wymagana data RRRR-MM-DD": "validation.date",
        "Obsługiwana waluta rachunku: PLN": "validation.currency",
        "Waluta niepotwierdzona jako PLN": "validation.currency_missing",
        "Początek okresu późniejszy niż koniec": "validation.period",
        "Numer faktury identyczny z kontem": "validation.invoice_account",
        "Numer konta identyczny z fakturą": "validation.account_invoice",
        "Za długa nazwa dostawcy": "validation.supplier_length",
        "Za długi numer faktury": "validation.invoice_length",
        "Nazwa dostawcy wygląda na kwotę lub liczbę": "validation.supplier_number",
        "Dowód dotyczy daty sprzedaży, nie wystawienia": "validation.sale_date",
        "Dowód wskazuje inne pole niż to": "validation.wrong_label",
        "Pełna nazwa firmy przepisana z dowodu — sprawdź": "validation.name_from_evidence",
        "Dowód znaleziony w tekście w częściach — sprawdź w PDF": "validation.split",
        "Data przepisana z dowodu — sprawdź": "validation.date_from_evidence",
        "Data sprzedaży nie jest granicą okresu rozliczeniowego": "validation.period_sale_date",
        "Wymagana data RRRR-MM-DD lub DD.MM.RRRR": "validation.date",
        "Propozycja AI — wybierz kategorię z listy": "validation.category_choose",
        "Wybierz kategorię z listy": "validation.category_missing",
        "Kategoria wybrana przez Ciebie": "validation.category_user",
        "Kategoria z zatwierdzonego wzorca — sprawdź": "validation.category_template",
        "Kwota musi mieć postać np. 123,45 (maksymalnie 2 miejsca po przecinku)": "validation.amount_format",
    }
    _AI_FIELDS = {
        "dostawca": "ai.label.supplier",
        "numer_faktury": "ai.label.invoice",
        "kwota_do_zaplaty": "ai.label.amount",
        "waluta": "ai.label.currency",
        "data_wystawienia": "ai.label.issued",
        "termin_platnosci": "ai.label.due",
        "okres_od": "ai.label.from",
        "okres_do": "ai.label.to",
        "numer_konta_bankowego": "ai.label.account",
        "kategoria_sugerowana": "ai.label.category",
    }

    def __init__(self, rejestr: RejestrRachunkow, magazyn_wzorcow: MagazynWzorcow, prefs: dict):
        super().__init__()
        self.rejestr = rejestr
        self.magazyn_wzorcow = magazyn_wzorcow
        self._dokument_id: int | None = None
        self._tekst = ""
        self._tekst_kompletny = False
        self._obszar = False
        self._odczyt_trwa = False
        self._dopasowanie_wzorca: Dopasowanie | None = None
        self._aktywny_wzorzec: dict | None = None
        self._wzorzec_pominiety = False
        self._tekst_dopasowania = ""
        self._wzorzec_dokument_id: int | None = None
        self._komentarze_wzorca: dict[str, str] = {}
        self._zadanie_ai: ZadanieAnalizy | None = None
        self._analiza: AnalizaModelu | None = None
        self._analiza_dokument_id: int | None = None
        self._aktualizuje_tabele_ai = False
        self._pola_potwierdzone_recznie: set[str] = set()
        # Kategoria: wybiera użytkownik (lista w tabeli) albo zatwierdzony wzorzec.
        self._kategoria_z_wzorca = False
        self.wybor_kategorii_ai: QComboBox | None = None
        self._okno_kategorii = None  # okno „przypisz kategorię” po analizie
        uklad = QVBoxLayout(self)
        uklad.setContentsMargins(10, 8, 10, 8)
        uklad.setSpacing(4)
        self.zakladki_ai = QTabWidget()
        self.zakladki_ai.setObjectName("zakladkiAnalizyAI")
        uklad.addWidget(self.zakladki_ai, 1)

        # DANE: tabela na całej dostępnej wysokości, przyciski na dole.
        self.karta_ai_dane = QWidget()
        dane_uklad = QVBoxLayout(self.karta_ai_dane)
        dane_uklad.setContentsMargins(6, 8, 6, 6)
        dane_uklad.setSpacing(6)

        self.tabela_ai = QTableWidget(len(POLA), 5)
        self.tabela_ai.setObjectName("tabelaAnalizyAI")
        self.tabela_ai.setHorizontalHeaderLabels([
            "Pole", "Sugestia / korekta", "Dowód z tekstu", "Ocena", "Komentarz",
        ])
        self.tabela_ai.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.tabela_ai.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tabela_ai.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tabela_ai.setWordWrap(True)
        self.tabela_ai.setAlternatingRowColors(True)
        self.tabela_ai.verticalHeader().setVisible(False)
        self.tabela_ai.setColumnWidth(0, 120)
        self.tabela_ai.setColumnWidth(1, 160)
        self.tabela_ai.setColumnWidth(3, 175)
        self.tabela_ai.setColumnWidth(4, 145)
        self.tabela_ai.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        for n, pole in enumerate(POLA):
            self.tabela_ai.setItem(n, 0, self._element_tabeli_ai(ETYKIETY[pole]))
            self.tabela_ai.setItem(n, 4, self._element_tabeli_ai("—"))
        self.tabela_ai.itemChanged.connect(self._edytowano_sugestie_ai)
        self.tabela_ai.itemDoubleClicked.connect(self._podwojny_klik_ai)
        dane_uklad.addWidget(self.tabela_ai, 1)

        status_uklad = QHBoxLayout()
        self.info_ai = QLabel()
        self.info_ai.setObjectName("podpowiedz")
        self.info_ai.setWordWrap(True)
        status_uklad.addWidget(self.info_ai, 1)
        self.btn_info_ai = QPushButton("ⓘ")
        self.btn_info_ai.setObjectName("informacjeAnalizaAI")
        self.btn_info_ai.setFixedWidth(38)
        self.btn_info_ai.clicked.connect(self._pokaz_info_ai)
        status_uklad.addWidget(self.btn_info_ai)
        dane_uklad.addLayout(status_uklad)

        # Pasek pod tabelą, nad przyciskami. Ollama (stream=False) nie
        # podaje procentów; nie symulujemy ich zegarem ani animowanym licznikiem.
        self.postep_ai = QProgressBar()
        self.postep_ai.setObjectName("postepPracyAgenta")
        self.postep_ai.setRange(0, 100)
        self.postep_ai.setValue(0)
        self.postep_ai.setTextVisible(False)
        self.postep_ai.setFixedHeight(14)
        self.postep_ai.setStyleSheet(
            "QProgressBar { border: 1px solid #45484b; border-radius: 5px;"
            " background: #2b3035; }"
            "QProgressBar::chunk { background: #3fa66b; border-radius: 4px; }"
        )
        self.postep_ai.hide()
        dane_uklad.addWidget(self.postep_ai)

        analiza_akcje = Siatka(2)
        self.btn_analizuj = QPushButton()
        self.btn_analizuj.clicked.connect(self.uruchom)
        analiza_akcje.dodaj(self.btn_analizuj)
        self.btn_anuluj_ai = QPushButton()
        self.btn_anuluj_ai.clicked.connect(self._anuluj_analize)
        analiza_akcje.dodaj(self.btn_anuluj_ai)
        dane_uklad.addWidget(analiza_akcje)

        korekty = Siatka(2)
        self.btn_potwierdz_recznie = QPushButton()
        self.btn_potwierdz_recznie.clicked.connect(self._potwierdz_pole_ai)
        korekty.dodaj(self.btn_potwierdz_recznie)
        self.btn_dodaj_kategorie_ai = QPushButton()
        self.btn_dodaj_kategorie_ai.clicked.connect(self.wybor_kategorii)
        korekty.dodaj(self.btn_dodaj_kategorie_ai)
        self.btn_analizuj_zaznaczenie = QPushButton()
        self.btn_analizuj_zaznaczenie.setObjectName("analizujZaznaczenie")
        self.btn_analizuj_zaznaczenie.clicked.connect(self.analiza_zaznaczenia_zadana)
        korekty.dodaj(self.btn_analizuj_zaznaczenie)
        self.btn_qr = QPushButton()
        self.btn_qr.setObjectName("odczytajQR")
        self.btn_qr.clicked.connect(self.qr_zadany)
        korekty.dodaj(self.btn_qr)
        dane_uklad.addWidget(korekty)

        self.btn_przenies = QPushButton()
        self.btn_przenies.setObjectName("przeniesSugestieAI")
        self.btn_przenies.clicked.connect(self._przenies_sugestie)
        dane_uklad.addWidget(self.btn_przenies)

        # AGENT: wszystkie ustawienia modelu, wzorce i wskazówki razem.
        self.karta_ai_agent = QWidget()
        agent_uklad = QVBoxLayout(self.karta_ai_agent)
        agent_uklad.setContentsMargins(10, 14, 10, 12)
        agent_uklad.setSpacing(12)

        self.etykieta_modelu = QLabel()
        agent_uklad.addWidget(self.etykieta_modelu)
        self.ed_model = QLineEdit()
        self.ed_model.setObjectName("modelOllamaAgent")
        self.ed_model.textChanged.connect(self.model_zmieniony)
        model_wiersz = QHBoxLayout()
        model_wiersz.addWidget(self.ed_model, 1)
        self.btn_szukaj_modeli = QPushButton()
        self.btn_szukaj_modeli.setObjectName("szukajModeliLokalnych")
        self.btn_szukaj_modeli.clicked.connect(self.wybor_modelu)
        model_wiersz.addWidget(self.btn_szukaj_modeli)
        agent_uklad.addLayout(model_wiersz)

        wzorce_uklad = QHBoxLayout()
        self.info_wzorca = QLabel()
        self.info_wzorca.setObjectName("podpowiedz")
        self.info_wzorca.setWordWrap(True)
        wzorce_uklad.addWidget(self.info_wzorca, 1)
        self.btn_wybierz_wzorzec = QPushButton()
        self.btn_wybierz_wzorzec.clicked.connect(self._wybierz_wzorzec_recznie)
        wzorce_uklad.addWidget(self.btn_wybierz_wzorzec)
        agent_uklad.addLayout(wzorce_uklad)

        self.etykieta_notatek_wzorca = QLabel()
        self.etykieta_notatek_wzorca.setWordWrap(True)
        agent_uklad.addWidget(self.etykieta_notatek_wzorca)
        self.notatki_wzorca = QPlainTextEdit()
        self.notatki_wzorca.setObjectName("wskazowkiWzorca")
        self.notatki_wzorca.setMinimumHeight(140)
        agent_uklad.addWidget(self.notatki_wzorca, 1)
        self.info_notatek_agenta = QLabel()
        self.info_notatek_agenta.setObjectName("podpowiedz")
        self.info_notatek_agenta.setWordWrap(True)
        agent_uklad.addWidget(self.info_notatek_agenta)

        self.btn_panel_agenta = QPushButton()
        self.btn_panel_agenta.setObjectName("panelAgentaWAnalizie")
        self.btn_panel_agenta.clicked.connect(self.pokaz_agenta)
        agent_uklad.addWidget(self.btn_panel_agenta)

        self.zakladki_ai.addTab(self.karta_ai_dane, "")
        self.zakladki_ai.addTab(self.karta_ai_agent, "")
        self._message("ai.start")
        self._poradnik_pokazany: set[str] = set()  # modele, dla których był poradnik
        self.wczytaj_ustawienia(prefs)

    @property
    def pracuje(self) -> bool:
        return self._zadanie_ai is not None

    @property
    def model(self) -> str:
        return self.ed_model.text()

    @property
    def ma_aktywny_wzorzec(self) -> bool:
        return self._aktywny_wzorzec is not None

    def wczytaj_ustawienia(self, prefs: dict) -> None:
        self.ed_model.setText(prefs.get("ollama_model", "gemma3:4b"))
        self._model_ekstrakcji = prefs.get("model_extractor") or None
        from ustawienia import limit_czasu_ai

        self._limit_czasu = limit_czasu_ai(prefs)

    def ustaw_wejscie(self, dokument_id: int | None, tekst: str, *, odczyt_trwa: bool,
                      tekst_kompletny: bool = True, obszar: bool = False) -> None:
        """``tekst_kompletny``: odczyt całego bieżącego dokumentu (nie fragmentu)."""
        self._dokument_id = dokument_id
        self._tekst = tekst
        self._tekst_kompletny = tekst_kompletny
        self._obszar = obszar
        self._odczyt_trwa = odczyt_trwa
        self._aktualizuj_ai()

    def dodaj_karte_tekstu(self, widget: QWidget) -> None:
        """Karta TEKST: odczyt dokumentu (OCR) widoczny obok DANE i AGENT."""
        self.karta_ai_tekst = widget
        self.zakladki_ai.addTab(widget, t("ai.tab_text"))

    def zamknij(self) -> None:
        if self._zadanie_ai is not None:
            self._zadanie_ai.anuluj()

    def _message(self, klucz: str, **wartosci) -> None:
        self._komunikat = (klucz, wartosci)
        self.info_ai.setText(t(klucz, **wartosci))

    def przetlumacz(self) -> None:
        self.zakladki_ai.setTabText(0, t("ai.tab_data"))
        self.zakladki_ai.setTabText(1, t("ai.tab_agent"))
        if self.zakladki_ai.count() > 2:
            self.zakladki_ai.setTabText(2, t("ai.tab_text"))
        self.btn_analizuj_zaznaczenie.setText(t("button.analyze_selection"))
        self.btn_analizuj_zaznaczenie.setToolTip(t("button.analyze_selection_tip"))
        self.btn_qr.setText(t("qr.read"))
        self.btn_info_ai.setToolTip(t("ai.info_title"))
        self.postep_ai.setAccessibleName(t("ai.progress.accessible"))
        self.btn_wybierz_wzorzec.setText(t("patterns.choose"))
        self.etykieta_notatek_wzorca.setText(t("patterns.notes"))
        self.notatki_wzorca.setPlaceholderText(t("patterns.notes_placeholder"))
        self.info_notatek_agenta.setText(t("ai.notes_scope"))
        self.etykieta_modelu.setText(t("ai.model"))
        self.ed_model.setToolTip(t("ai.model_tip"))
        self.btn_szukaj_modeli.setText(t("models.search"))
        self.btn_szukaj_modeli.setToolTip(t("models.search_hint"))
        self.btn_analizuj.setText(t("button.analyze"))
        self.btn_anuluj_ai.setText(t("button.cancel"))
        self.btn_przenies.setText(t("button.apply"))
        self.btn_przenies.setToolTip(t("ai.apply_tip"))
        self.btn_potwierdz_recznie.setText(t("ai.confirm_row"))
        self.btn_potwierdz_recznie.setToolTip(t("ai.confirm_row_tip"))
        self.btn_dodaj_kategorie_ai.setText(t("categories.open"))
        self.tabela_ai.setHorizontalHeaderLabels([
            t("ai.table.field"), t("ai.table.suggestion_edit"),
            t("ai.table.evidence"), t("ai.table.verdict"), t("ai.table.comment"),
        ])
        self._odswiez_komentarze_ai()
        for row, field in enumerate(POLA):
            self.tabela_ai.setItem(row, 0, QTableWidgetItem(t(self._AI_FIELDS[field])))
            if self._analiza is not None and field in self._analiza.oceny:
                verdict = self._analiza.oceny[field]
                if self.tabela_ai.item(row, 3) is not None:
                    self.tabela_ai.setItem(row, 3, self._element_oceny(verdict))
        self._aktualizuj_info_wzorca()
        klucz, wartosci = self._komunikat
        self.info_ai.setText(t(klucz, **wartosci))

    def _element_oceny(self, ocena) -> QTableWidgetItem:
        """Krótka ocena w tabeli; pełny opis w dymku (najechanie myszą)."""
        znak = "✓ " if ocena.poprawne else "⚠ "
        klucz = self._VALIDATION_KEYS.get(ocena.komunikat)
        krotka = t(klucz + ".short") if klucz else ""
        if not krotka or krotka == klucz + ".short":
            krotka = self._validation_message(ocena.komunikat)
        element = self._element_tabeli_ai(znak + krotka)
        element.setToolTip(znak + self._validation_message(ocena.komunikat))
        return element

    def _validation_message(self, value: str) -> str:
        key = self._VALIDATION_KEYS.get(value)
        return t(key) if key else value

    def _pokaz_info_ai(self) -> None:
        """Pełna instrukcja dostępna pod INFO, bez zabierania miejsca tabeli."""
        QMessageBox.information(
            self.window(), t("ai.info_title"),
            "\n\n".join((t("ai.hint"), t("ai.edit_hint"), t("ai.next_step"))),
        )

    def _podwojny_klik_ai(self, element: QTableWidgetItem) -> None:
        """Kolumna komentarza jest edytowana w wygodnym oknie tekstowym."""
        if element.column() == 4:
            self.tabela_ai.setCurrentCell(element.row(), 4)
            self._dodaj_komentarz_wzorca()

    def _odswiez_komentarze_ai(self) -> None:
        """Komentarze są przypisane do pola, nie do numeru wiersza ani OCR."""
        self._aktualizuje_tabele_ai = True
        try:
            for row, field in enumerate(POLA):
                note = self._komentarze_wzorca.get(field, "")
                element = self._element_tabeli_ai(note or "—")
                element.setToolTip(note or t("patterns.no_field_note"))
                self.tabela_ai.setItem(row, 4, element)
        finally:
            self._aktualizuje_tabele_ai = False

    @staticmethod
    def _element_tabeli_ai(tekst: str, edytowalny: bool = False) -> QTableWidgetItem:
        element = QTableWidgetItem(tekst)
        if not edytowalny:
            element.setFlags(element.flags() & ~Qt.ItemFlag.ItemIsEditable)
        element.setToolTip(tekst)
        return element

    def _start_postep_ai(self) -> None:
        """Nieznany czas odpowiedzi Ollamy: animacja bez fikcyjnego procentu."""
        self.postep_ai.setRange(0, 0)
        self.postep_ai.show()

    @Slot(int, str)
    def _etap_postepu_ai(self, dokument_id: int, etap: str) -> None:
        """Etapy pochodzą z pracującego wątku; GUI aktualizuje wyłącznie Qt."""
        if (self._zadanie_ai is None or
                dokument_id != self._dokument_id or
                self._zadanie_ai.przerwij.is_set()):
            return
        if etap in ("prepare", "ollama", "validate"):
            self._message("ai.progress." + etap,
                          model=self._zadanie_ai.model)

    def _koniec_postepu_ai(self, sukces: bool) -> None:
        self.postep_ai.setRange(0, 100)
        self.postep_ai.setValue(100 if sukces else 0)
        self.postep_ai.setVisible(sukces)

    def pokaz_odczyt(self) -> None:
        """Etap 1 analizy: automatyczny odczyt tekstu (warstwa PDF / OCR)."""
        self.zakladki_ai.setCurrentIndex(0)
        self._message("ai.progress.reading")
        self._start_postep_ai()

    def zakoncz_odczyt(self, klucz: str = "ai.start") -> None:
        self._koniec_postepu_ai(False)
        self._message(klucz)

    def wyczysc_wynik(self) -> None:
        self._koniec_postepu_ai(False)
        self._analiza = None
        self._analiza_dokument_id = None
        self._pola_potwierdzone_recznie.clear()
        self._kategoria_z_wzorca = False
        self._usun_wybor_kategorii()
        if self._okno_kategorii is not None:
            self._okno_kategorii.reject()  # wynik dotyczył poprzedniej analizy
        self._aktualizuje_tabele_ai = True
        try:
            for r in range(len(POLA)):
                for c in range(1, 4):
                    self.tabela_ai.setItem(r, c, self._element_tabeli_ai(""))
        finally:
            self._aktualizuje_tabele_ai = False
        self._message("ai.none")

    def _przelicz_sugestie_ai(self) -> None:
        """Zastosuj te same walidacje co po odpowiedzi Ollamy, ale bez żądania AI."""
        if self._analiza is None or self._analiza_dokument_id != self._dokument_id:
            return
        dane = {}
        for r, pole in enumerate(POLA):
            element = self.tabela_ai.item(r, 1)
            wartosc = element.text().strip() if element is not None else ""
            dane[pole] = {
                "wartosc": wartosc if wartosc and wartosc != "—" else None,
                "dowod": self._analiza.oceny[pole].dowod,
            }
        oceny = ocena_json(
            dane, self._tekst,
            [wiersz["nazwa"] for wiersz in self.rejestr.kategorie()],
            potwierdzone_recznie=self._pola_potwierdzone_recznie,
            obraz=self._analiza.z_obrazu,
        )
        oceny = self._ocena_kategorii(oceny)
        self._analiza = replace(self._analiza, oceny=oceny)
        self._aktualizuje_tabele_ai = True
        try:
            for r, pole in enumerate(POLA):
                ocena = oceny[pole]
                element = self.tabela_ai.item(r, 1)
                if element is not None and ocena.poprawne and ocena.wartosc is not None:
                    tekst = data_na_ekran(ocena.wartosc) if pole in DATY else ocena.wartosc
                    element.setText(tekst)
                    element.setToolTip(tekst)
                self.tabela_ai.setItem(r, 3, self._element_oceny(ocena))
            self.tabela_ai.resizeRowsToContents()
        finally:
            self._aktualizuje_tabele_ai = False
        self._aktualizuj_ai()

    def _edytowano_sugestie_ai(self, element: QTableWidgetItem) -> None:
        if self._aktualizuje_tabele_ai or element.column() != 1 or self._analiza is None:
            return
        pole = POLA[element.row()]
        # Zmiana wartości unieważnia wcześniejsze ręczne potwierdzenie.
        self._pola_potwierdzone_recznie.discard(pole)
        self._przelicz_sugestie_ai()

    def _potwierdz_pole_ai(self) -> None:
        """Ręcznie potwierdź wskazaną wartość po porównaniu z PDF.

        Dowód OCR może być uszkodzony, ale poprawność daty, kwoty,
        numeru konta, waluty i kategorii nadal jest weryfikowana.
        """
        if self._analiza is None or self._analiza_dokument_id != self._dokument_id:
            return
        r = self.tabela_ai.currentRow()
        if not 0 <= r < len(POLA):
            return
        pole = POLA[r]
        odp = QMessageBox.question(
            self.window(), t("ai.manual_title"),
            t("ai.manual_confirm", field=t(self._AI_FIELDS[pole])),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if odp != QMessageBox.StandardButton.Yes:
            return
        self._pola_potwierdzone_recznie.add(pole)
        self._przelicz_sugestie_ai()
        if not self._analiza.oceny[pole].poprawne:
            self._pola_potwierdzone_recznie.discard(pole)
            self._przelicz_sugestie_ai()
            QMessageBox.warning(
                self.window(), t("ai.manual_title"),
                self._validation_message(self._analiza.oceny[pole].komunikat)
            )

    def _aktualizuj_ai(self) -> None:
        zajete = self._zadanie_ai is not None or self._odczyt_trwa
        dokument = self._dokument_id is not None
        mozna = dokument and not zajete
        self.btn_analizuj.setEnabled(mozna)
        self.btn_anuluj_ai.setEnabled(self._zadanie_ai is not None)
        analiza_dokumentu = (
            self._analiza is not None
            and self._analiza_dokument_id == self._dokument_id
        )
        self.btn_przenies.setEnabled(
            not zajete and analiza_dokumentu
            and any(x.poprawne for x in self._analiza.oceny.values())
        )
        self.btn_potwierdz_recznie.setEnabled(not zajete and analiza_dokumentu)
        self.btn_dodaj_kategorie_ai.setEnabled(not zajete and analiza_dokumentu)
        self.btn_analizuj_zaznaczenie.setEnabled(mozna and self._obszar)
        self.btn_qr.setEnabled(mozna)

    @Slot()
    def uruchom(self, *, bez_obrazow: bool = False, po_odczycie: bool = False) -> None:
        """Analiza AI. Bez odczytu tekstu najpierw prosi kreator o OCR.

        ``bez_obrazow``: analiza samego tekstu (zaznaczony fragment PDF).
        ``po_odczycie``: wywołanie po zakończonym odczycie — bez ponownej prośby.
        """
        if self._zadanie_ai is not None or self._odczyt_trwa:
            return
        if self._dokument_id is None:
            QMessageBox.information(self.window(), t("tab.ai"), t("msg.no_pdf"))
            return
        tekst = self._tekst
        model = self.ed_model.text().strip()
        if not model:
            QMessageBox.warning(self.window(), t("tab.ai"), t("msg.model_required"))
            return
        if not po_odczycie and (not tekst.strip() or not self._tekst_kompletny):
            # OCR jest wymagany: model dostaje tekst do porównania z obrazem.
            self.zakladki_ai.setCurrentIndex(0)
            self.odczyt_potrzebny.emit()
            return
        # Analiza żądana przez użytkownika ma pierwszeństwo nad monitorem
        # uruchomionym automatycznie w tle.
        self.analiza_zadana.emit()
        if (self._wzorzec_dokument_id != self._dokument_id
                or self._tekst_dopasowania != tekst):
            self.wykryj_wzorzec()
        if (self._dopasowanie_wzorca is not None
                and self._dopasowanie_wzorca.poziom == "suggest"
                and self._aktywny_wzorzec is None and not self._wzorzec_pominiety):
            decyzja = QMessageBox.question(
                self.window(), t("patterns.match_title"),
                t("patterns.match_confirm",
                  name=self._dopasowanie_wzorca.wzorzec["name"],
                  score=self._dopasowanie_wzorca.punkty),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if decyzja == QMessageBox.StandardButton.Yes:
                self._aktywny_wzorzec = self._dopasowanie_wzorca.wzorzec
            else:
                self._wzorzec_pominiety = True
            self._aktualizuj_info_wzorca()
        try:
            sciezka = self.rejestr.sciezka_pdf(self._dokument_id)
        except (ValueError, OSError) as blad:
            QMessageBox.warning(self.window(), t("msg.ai_error"), str(blad))
            return
        kategorie = [wiersz["nazwa"] for wiersz in self.rejestr.kategorie()]
        zadanie = ZadanieAnalizy(
            self._dokument_id, tekst, kategorie, model,
            wzorzec=self._aktywny_wzorzec,
            model_ekstrakcji=self._model_ekstrakcji,
            sciezka_pdf=None if bez_obrazow else sciezka,
            limit_czasu=self._limit_czasu,
        )
        self.wyczysc_wynik()
        self._zadanie_ai = zadanie
        self.rozpoczeto.emit()
        self.zakladki_ai.setCurrentIndex(0)
        self._message("ai.progress.prepare", model=model)
        self._start_postep_ai()
        zadanie.sygnaly.etap.connect(self._etap_postepu_ai)
        zadanie.sygnaly.gotowe.connect(self._analiza_gotowa)
        zadanie.sygnaly.blad.connect(self._analiza_blad)
        zadanie.sygnaly.anulowano.connect(self._analiza_anulowana)
        zadanie.sygnaly.brak_wizji.connect(self._brak_wizji)
        self.stan_pracy_zmieniony.emit()
        QThreadPool.globalInstance().start(zadanie)

    @Slot(int, object)
    def _analiza_gotowa(self, dokument_id: int, wynik: AnalizaModelu) -> None:
        self._zadanie_ai = None
        if dokument_id != self._dokument_id:
            self._koniec_postepu_ai(False)
            self.stan_pracy_zmieniony.emit()
            return
        self._koniec_postepu_ai(True)
        self._analiza_dokument_id = dokument_id
        self._pola_potwierdzone_recznie.clear()
        self._kategoria_z_wzorca = False
        oceny = dict(wynik.oceny)
        kategoria_wzorca = (self._aktywny_wzorzec or {}).get("category")
        if kategoria_wzorca and kategoria_wzorca in self._nazwy_kategorii():
            # Zatwierdzony wzorzec dostawcy zna kategorię — nie pytamy ponownie.
            self._kategoria_z_wzorca = True
            self._pola_potwierdzone_recznie.add("kategoria_sugerowana")
            oceny["kategoria_sugerowana"] = OcenaPola(kategoria_wzorca, None, True, "")
        wynik = replace(wynik, oceny=self._ocena_kategorii(oceny))
        self._analiza = wynik
        ile = 0
        self._aktualizuje_tabele_ai = True
        try:
            for r, pole in enumerate(POLA):
                ocena = wynik.oceny[pole]
                if ocena.poprawne:
                    ile += 1
                wartosc = ocena.wartosc
                if wartosc is not None and pole in DATY:
                    wartosc = data_na_ekran(wartosc)  # jak na fakturze: DD.MM.RRRR
                tresci = (
                    wartosc if wartosc is not None else "—",
                    ocena.dowod or "—",
                )
                for c, napis in enumerate(tresci, 1):
                    self.tabela_ai.setItem(
                        r, c, self._element_tabeli_ai(napis, edytowalny=(c == 1))
                    )
                self.tabela_ai.setItem(r, 3, self._element_oceny(ocena))
            self.tabela_ai.resizeRowsToContents()
        finally:
            self._aktualizuje_tabele_ai = False
        self._message(
            "ai.done_text_fallback" if wynik.zrodlo == "tekst_awaryjny" else "ai.done",
            model=wynik.model, count=ile, total=len(POLA),
        )
        self._ustaw_wybor_kategorii()
        self.zakladki_ai.setCurrentIndex(0)
        self.stan_pracy_zmieniony.emit()
        if not self._analiza.oceny["kategoria_sugerowana"].poprawne:
            # Nowa faktura bez kategorii z wzorca: wyraźne okno po pokazaniu wyników.
            # Kontekst `self`: zamknięcie okna anuluje oczekujące wywołanie.
            QTimer.singleShot(0, self, lambda d=dokument_id: self.zapytaj_o_kategorie(d))

    def zapytaj_o_kategorie(self, dokument_id: int | None = None) -> None:
        """„Wykryto nową fakturę bez kategorii — przypisz kategorię”."""
        if (self._analiza is None or self._analiza_dokument_id != self._dokument_id
                or (dokument_id is not None and dokument_id != self._dokument_id)
                or self._analiza.oceny["kategoria_sugerowana"].poprawne
                or self._okno_kategorii is not None):
            return
        from gui.dialog_przypisz_kategorie import DialogPrzypiszKategorie

        oceny = self._analiza.oceny
        dostawca = oceny["dostawca"].wartosc if oceny["dostawca"].poprawne else None
        okno = DialogPrzypiszKategorie(
            self.window(), self._nazwy_kategorii(),
            propozycja=oceny["kategoria_sugerowana"].wartosc, dostawca=dostawca,
        )
        self._okno_kategorii = okno
        okno.finished.connect(lambda _wynik, o=okno: self._kategoria_z_okna(o))
        okno.open()

    def _kategoria_z_okna(self, okno) -> None:
        self._okno_kategorii = None
        if okno.akcja == "przypisz" and okno.wybrana:
            self._kategoria_z_wzorca = False
            self.wprowadz_kategorie(okno.wybrana)
        elif okno.akcja == "dodaj":
            self.wybor_kategorii.emit()
        okno.deleteLater()

    # --- kategoria wybierana przez użytkownika -------------------------
    _DODAJ_KATEGORIE = "__dodaj__"

    def _nazwy_kategorii(self) -> list[str]:
        return [wiersz["nazwa"] for wiersz in self.rejestr.kategorie()]

    def _ocena_kategorii(self, oceny: dict) -> dict:
        """Kategoria to decyzja człowieka: propozycja AI wymaga wyboru z listy."""
        pole = "kategoria_sugerowana"
        ocena = oceny[pole]
        if ocena.poprawne and self._kategoria_z_wzorca and pole in self._pola_potwierdzone_recznie:
            komunikat, poprawne = "Kategoria z zatwierdzonego wzorca — sprawdź", True
        elif ocena.poprawne and pole in self._pola_potwierdzone_recznie:
            komunikat, poprawne = "Kategoria wybrana przez Ciebie", True
        elif ocena.wartosc and ocena.poprawne:
            komunikat, poprawne = "Propozycja AI — wybierz kategorię z listy", False
        elif not ocena.wartosc:
            komunikat, poprawne = "Wybierz kategorię z listy", False
        else:
            return oceny  # np. kategoria spoza listy — zostaw opis walidacji
        return {**oceny, pole: OcenaPola(ocena.wartosc, ocena.dowod, poprawne, komunikat)}

    def _usun_wybor_kategorii(self) -> None:
        if self.wybor_kategorii_ai is not None:
            self.tabela_ai.removeCellWidget(POLA.index("kategoria_sugerowana"), 1)
            self.wybor_kategorii_ai = None

    def _ustaw_wybor_kategorii(self) -> None:
        """Lista rozwijana w wierszu Kategoria: domyślne i własne + „Dodaj nową…”."""
        if self._analiza is None or self._analiza_dokument_id != self._dokument_id:
            self._usun_wybor_kategorii()
            return
        wiersz = POLA.index("kategoria_sugerowana")
        element = self.tabela_ai.item(wiersz, 1)
        biezaca = element.text().strip() if element is not None else ""
        lista = self.wybor_kategorii_ai
        if lista is None:
            lista = QComboBox()
            lista.setObjectName("wyborKategoriiAI")
            lista.activated.connect(self._wybrano_kategorie)
            self.tabela_ai.setCellWidget(wiersz, 1, lista)
            self.wybor_kategorii_ai = lista
        lista.blockSignals(True)
        try:
            lista.clear()
            lista.addItem(t("ai.category_placeholder"), "")
            for nazwa in self._nazwy_kategorii():
                lista.addItem(nazwa, nazwa)
            lista.addItem(t("ai.category_add"), self._DODAJ_KATEGORIE)
            indeks = lista.findData(biezaca) if biezaca and biezaca != "—" else 0
            lista.setCurrentIndex(max(indeks, 0))
            ocena = self._analiza.oceny["kategoria_sugerowana"]
            lista.setToolTip(t("ai.category_tip") if not ocena.poprawne else biezaca)
        finally:
            lista.blockSignals(False)

    @Slot(int)
    def _wybrano_kategorie(self, indeks: int) -> None:
        lista = self.wybor_kategorii_ai
        if lista is None:
            return
        dane = lista.itemData(indeks)
        if dane == self._DODAJ_KATEGORIE:
            self.wybor_kategorii.emit()  # okno kategorii: wybór lub dodanie nowej
            self._ustaw_wybor_kategorii()
            return
        if dane:
            self._kategoria_z_wzorca = False
            self.wprowadz_kategorie(dane)

    @Slot(int, str, object, bool)
    def _brak_wizji(self, dokument_id: int, model: str, zainstalowane, zablokowano: bool) -> None:
        """Poradnik dla początkujących zamiast technicznego błędu Ollamy."""
        if dokument_id != self._dokument_id:
            return
        if zablokowano:
            self._koniec_postepu_ai(False)
            self._zadanie_ai = None
            self._message("ai.no_vision", model=model)
            self.stan_pracy_zmieniony.emit()
        elif model in self._poradnik_pokazany:
            return  # wynik z tekstu jest gotowy; nie powtarzaj okna w tej sesji
        self._poradnik_pokazany.add(model)
        from gui.dialog_brak_wizji import otworz_poradnik

        dialog = otworz_poradnik(
            self.window(), model,
            "analiza_zablokowana" if zablokowano else "analiza_tekst",
            list(zainstalowane or []),
        )
        if dialog.akcja == "uzyj" and dialog.wybrany_model:
            klucz = ("model_extractor" if model == self._model_ekstrakcji
                     else "ollama_model")
            self.model_wizji_wybrany.emit(klucz, dialog.wybrany_model)
            if not self.pracuje and (
                (klucz == "ollama_model" and self.model == dialog.wybrany_model)
                or (klucz == "model_extractor"
                    and self._model_ekstrakcji == dialog.wybrany_model)
            ):
                self.uruchom()
        elif dialog.akcja == "odczytaj":
            self.odczyt_tekstu_zadany.emit()
        elif dialog.akcja == "ustawienia":
            self.otworz_ustawienia.emit()

    @Slot(int, str)
    def _analiza_blad(self, dokument_id: int, komunikat: str) -> None:
        self._koniec_postepu_ai(False)
        self._zadanie_ai = None
        za_dlugi = komunikat == ExtractionContextExceeded.code
        klucz = "ai.context_exceeded" if za_dlugi else "ai.failed"
        self._message(klucz)
        self.stan_pracy_zmieniony.emit()
        if dokument_id == self._dokument_id:
            QMessageBox.warning(self.window(), t("msg.ai_error"), t(klucz) if za_dlugi else komunikat)
            if za_dlugi:
                self.limit_kontekstu.emit()

    @Slot(int)
    def _analiza_anulowana(self, dokument_id: int) -> None:
        self._koniec_postepu_ai(False)
        self._zadanie_ai = None
        self._message("ai.cancelled")
        self.stan_pracy_zmieniony.emit()

    def _anuluj_analize(self) -> None:
        if self._zadanie_ai is not None:
            self._zadanie_ai.anuluj()
            self._message("ai.cancelling")

    def _przenies_sugestie(self) -> None:
        if self._analiza is None or self._analiza_dokument_id != self._dokument_id:
            return
        oceny = self._analiza.oceny
        sugestie = {
            pole: oceny[pole].wartosc for pole in POLA
            if pole != "waluta" and oceny[pole].poprawne
        }
        if not sugestie:
            return
        odp = QMessageBox.question(
            self.window(), t("ai.confirm_title"),
            t("ai.confirm_body", count=len(sugestie)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if odp != QMessageBox.StandardButton.Yes:
            return
        self._analiza = None  # nie pozwól ponownie użyć nieaktualnej propozycji
        self._pola_potwierdzone_recznie.clear()
        self._aktualizuj_ai()
        self.sugestie_zatwierdzone.emit(sugestie)

    def wprowadz_kategorie(self, nazwa: str) -> None:
        if self._analiza is None or self._analiza_dokument_id != self._dokument_id:
            return
        pole = "kategoria_sugerowana"
        element = self.tabela_ai.item(POLA.index(pole), 1)
        if element is None:
            return
        self._aktualizuje_tabele_ai = True
        try:
            element.setText(nazwa)
        finally:
            self._aktualizuje_tabele_ai = False
        self._pola_potwierdzone_recznie.add(pole)
        self._przelicz_sugestie_ai()
        self._ustaw_wybor_kategorii()

    def resetuj_dokument(self) -> None:
        self.wyczysc_wynik()
        self._komentarze_wzorca.clear()
        self._odswiez_komentarze_ai()
        self.notatki_wzorca.clear()
        self._dopasowanie_wzorca = None
        self._aktywny_wzorzec = None
        self._wzorzec_pominiety = False
        self._wzorzec_dokument_id = None
        self._tekst_dopasowania = ""
        self._aktualizuj_info_wzorca()

    def _aktualizuj_info_wzorca(self) -> None:
        if self._aktywny_wzorzec is not None:
            self.info_wzorca.setText(t(
                "patterns.active", name=self._aktywny_wzorzec["name"]
            ))
        elif self._dopasowanie_wzorca is not None:
            match = self._dopasowanie_wzorca
            key = "patterns.skipped" if self._wzorzec_pominiety else "patterns.suggest"
            self.info_wzorca.setText(t(
                key, name=match.wzorzec["name"], score=match.punkty
            ))
        else:
            self.info_wzorca.setText(t("patterns.none"))
        self.wzorzec_odswiezony.emit()

    def wykryj_wzorzec(self) -> None:
        """Rozpoznanie tylko po wstępnym OCR; żadnego zapisu i żadnego LLM."""
        tekst = self._tekst
        self._wzorzec_dokument_id = self._dokument_id
        self._tekst_dopasowania = tekst
        self._dopasowanie_wzorca = None
        self._aktywny_wzorzec = None
        self._wzorzec_pominiety = False
        if tekst.strip() and self._dokument_id is not None:
            try:
                self._dopasowanie_wzorca = dopasuj(
                    tekst, self.magazyn_wzorcow.lista(tylko_aktywne=True)
                )
                if (self._dopasowanie_wzorca is not None
                        and self._dopasowanie_wzorca.poziom == "automatic"):
                    self._aktywny_wzorzec = self._dopasowanie_wzorca.wzorzec
            except (OSError, ValueError):
                self.info_wzorca.setText(t("patterns.load_error"))
                self.wzorzec_odswiezony.emit()
                self.status_zmieniony.emit("patterns.load_error", {})
                return
        self._aktualizuj_info_wzorca()

    def _wybierz_wzorzec_recznie(self) -> None:
        """Użytkownik może pominąć dopasowanie lub wskazać inne zatwierdzone reguły."""
        try:
            templates = self.magazyn_wzorcow.lista(tylko_aktywne=True)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.window(), t("patterns.title"), str(error))
            return
        choices = [t("patterns.no_template")] + [
            f"{item['name']} ({item['template_id'][-8:]}, r{item['revision']})"
            for item in templates
        ]
        choice, accepted = QInputDialog.getItem(
            self.window(), t("patterns.choose"), t("patterns.select"), choices, 0, False
        )
        if not accepted:
            return
        index = choices.index(choice)
        self._aktywny_wzorzec = templates[index - 1] if index else None
        self._wzorzec_pominiety = (index == 0)
        self._aktualizuj_info_wzorca()

    def _dodaj_komentarz_wzorca(self) -> None:
        # Komentarze można przygotować jeszcze przed analizą; zapis wzorca
        # następuje dopiero po świadomej decyzji użytkownika.
        if self._dokument_id is None:
            return
        row = self.tabela_ai.currentRow()
        if not 0 <= row < len(POLA):
            QMessageBox.information(self.window(), t("patterns.title"), t("patterns.select_field"))
            return
        pole = POLA[row]
        text, accepted = QInputDialog.getMultiLineText(
            self.window(), t("patterns.field_note"), t("patterns.field_note_help"),
            self._komentarze_wzorca.get(pole, ""),
        )
        if accepted:
            if len(text.strip()) > 450:
                QMessageBox.warning(self.window(), t("patterns.title"), t("patterns.note_too_long"))
                return
            if text.strip():
                self._komentarze_wzorca[pole] = text.strip()
            else:
                self._komentarze_wzorca.pop(pole, None)
            self._odswiez_komentarze_ai()

    def zaproponuj_zapis_wzorca(self, dostawca: str, kategoria: str | None) -> None:
        """Pokaż osobny przegląd wzorca przed zapisaniem zatwierdzonych reguł."""
        tekst = self._tekst
        if not tekst.strip():
            QMessageBox.information(
                self.window(), t("patterns.title"), t("patterns.read_first")
            )
            return
        try:
            candidate = zaproponuj_wzorzec(
                tekst, dostawca, kategoria,
                self._komentarze_wzorca, self.notatki_wzorca.toPlainText(),
            )
            original = self._aktywny_wzorzec
            if original is not None:
                proposal = zaproponuj_aktualizacje(original, candidate)
            else:
                proposal = candidate
            # Dialog nie zapisuje niczego; anulowanie pozostawia pliki bez zmian.
            approved = zaakceptuj_wzorzec(
                self.window(), proposal, aktualizacja=original is not None
            )
            if approved is None:
                return
            if original is not None:
                saved = self.magazyn_wzorcow.aktualizuj(
                    original["template_id"], approved,
                    expected_revision=original["revision"],
                )
            else:
                saved = self.magazyn_wzorcow.utworz(approved)
            self._aktywny_wzorzec = saved
            self._wzorzec_pominiety = False
            self._aktualizuj_info_wzorca()
            self.status_zmieniony.emit("patterns.saved", {"name": saved["name"]})
        except (ValueError, OSError, TypeError) as error:
            QMessageBox.warning(self.window(), t("patterns.title"), str(error))
