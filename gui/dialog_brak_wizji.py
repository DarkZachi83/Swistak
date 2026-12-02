# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Poradnik: wybrany model nie widzi obrazów faktury — co zrobić dalej.

Pisany dla osób, które nie znają się na modelach AI: proponuje model
już zainstalowany (jedno kliknięcie) albo gotowe polecenie instalacji.
Okno niczego nie pobiera i nie wysyła poza komputer.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from i18n import current_language, t
from uslugi.modele_wizji import ZalecanyModel

WSTEPY = {
    "analiza_zablokowana": "vision.intro_blocked",
    "analiza_tekst": "vision.intro_text",
    "ocr": "vision.intro_ocr",
    "informacja": "vision.intro_info",
}
TRYBY = tuple(WSTEPY)


class DialogBrakWizji(QDialog):
    """Wynik: ``akcja`` ∈ {"uzyj", "odczytaj", "ustawienia", None}."""

    def __init__(self, parent, model: str, *, tryb: str,
                 zainstalowane: list[str], zalecane: list[ZalecanyModel],
                 ram_gb: float | None):
        super().__init__(parent)
        if tryb not in TRYBY:
            raise ValueError("Nieznany tryb poradnika")
        self.setObjectName("dialogBrakWizji")
        self.setWindowTitle(t("vision.title"))
        self.setMinimumWidth(560)
        self.akcja: str | None = None
        self.wybrany_model: str | None = None
        self.przyciski_kopiowania: dict[str, QPushButton] = {}
        self.przyciski_uzycia: dict[str, QPushButton] = {}

        uklad = QVBoxLayout(self)
        tytul = QLabel(t("vision.title"))
        tytul.setObjectName("pulpitTytul")
        uklad.addWidget(tytul)
        wstep = QLabel(t(WSTEPY[tryb], model=model))
        wstep.setObjectName("poradnikWstep")
        wstep.setWordWrap(True)
        uklad.addWidget(wstep)

        tresc = QWidget()
        lista = QVBoxLayout(tresc)
        lista.setContentsMargins(0, 0, 0, 0)
        if zainstalowane:
            lista.addWidget(self._naglowek("vision.installed"))
            siatka = QGridLayout()
            for wiersz, nazwa in enumerate(zainstalowane):
                siatka.addWidget(QLabel("✔ " + nazwa), wiersz, 0)
                przycisk = QPushButton(t("vision.use"))
                przycisk.setObjectName("poradnikUzyj")
                przycisk.clicked.connect(lambda _=False, n=nazwa: self._uzyj(n))
                siatka.addWidget(przycisk, wiersz, 1)
                self.przyciski_uzycia[nazwa] = przycisk
            lista.addLayout(siatka)
        if zalecane:
            lista.addWidget(self._naglowek(
                "vision.install_title_more" if zainstalowane else "vision.install_title"
            ))
            pamiec = QLabel(t("vision.ram", ram=f"{ram_gb:g}") if ram_gb
                            else t("vision.ram_unknown"))
            pamiec.setWordWrap(True)
            pamiec.setObjectName("podpowiedz")
            lista.addWidget(pamiec)
            siatka = QGridLayout()
            jezyk = current_language()
            for wiersz, pozycja in enumerate(zalecane):
                opis = [t("vision.size", size=f"{pozycja.rozmiar_gb:g}"),
                        pozycja.opis_w_jezyku(jezyk)]
                if pozycja.polecany:
                    opis.insert(0, t("vision.recommended"))
                if pozycja.min_ollama and pozycja.min_ollama not in ("0.6",):
                    opis.append(t("vision.needs_ollama", version=pozycja.min_ollama))
                etykieta = QLabel(f"• <b>{pozycja.nazwa}</b> — " + ", ".join(o for o in opis if o))
                etykieta.setWordWrap(True)
                siatka.addWidget(etykieta, wiersz, 0)
                kopiuj = QPushButton(t("vision.copy"))
                kopiuj.setObjectName("poradnikKopiuj")
                kopiuj.setToolTip(pozycja.polecenie)
                kopiuj.clicked.connect(lambda _=False, p=pozycja: self._kopiuj(p))
                siatka.addWidget(kopiuj, wiersz, 1)
                self.przyciski_kopiowania[pozycja.nazwa] = kopiuj
            siatka.setColumnStretch(0, 1)
            lista.addLayout(siatka)
            jak = QLabel(t("vision.install_how"))
            jak.setWordWrap(True)
            jak.setObjectName("podpowiedz")
            lista.addWidget(jak)
        lista.addStretch()
        przewijanie = QScrollArea()
        przewijanie.setFrameShape(QFrame.Shape.NoFrame)
        przewijanie.setWidgetResizable(True)
        przewijanie.setWidget(tresc)
        uklad.addWidget(przewijanie, 1)

        dol = QHBoxLayout()
        if tryb == "analiza_zablokowana":
            self.btn_odczytaj = QPushButton(t("vision.read_text"))
            self.btn_odczytaj.clicked.connect(lambda: self._zakoncz("odczytaj"))
            dol.addWidget(self.btn_odczytaj)
        self.btn_ustawienia = QPushButton(t("vision.settings"))
        self.btn_ustawienia.clicked.connect(lambda: self._zakoncz("ustawienia"))
        dol.addWidget(self.btn_ustawienia)
        dol.addStretch()
        self.btn_zamknij = QPushButton(
            t("vision.keep_text") if tryb == "analiza_tekst" else t("vision.close")
        )
        self.btn_zamknij.clicked.connect(self.reject)
        dol.addWidget(self.btn_zamknij)
        uklad.addLayout(dol)

    @staticmethod
    def _naglowek(klucz: str) -> QLabel:
        etykieta = QLabel(t(klucz))
        etykieta.setWordWrap(True)
        etykieta.setStyleSheet("font-weight: bold; margin-top: 8px;")
        return etykieta

    def _kopiuj(self, pozycja: ZalecanyModel) -> None:
        QApplication.clipboard().setText(pozycja.polecenie)
        for nazwa, przycisk in self.przyciski_kopiowania.items():
            przycisk.setText(t("vision.copied") if nazwa == pozycja.nazwa else t("vision.copy"))

    def _uzyj(self, nazwa: str) -> None:
        self.wybrany_model = nazwa
        self._zakoncz("uzyj")

    def _zakoncz(self, akcja: str) -> None:
        self.akcja = akcja
        self.accept()


def otworz_poradnik(parent, model: str, tryb: str, zainstalowane: list[str]) -> DialogBrakWizji:
    """Zbuduj i pokaż poradnik; zwraca okno z wynikiem (akcja, wybrany_model)."""
    from uslugi.modele_wizji import pamiec_ram_gb, zalecane_dla_komputera

    ram = pamiec_ram_gb()
    juz_sa = {nazwa.casefold() for nazwa in zainstalowane}
    zalecane = [m for m in zalecane_dla_komputera(ram) if m.nazwa.casefold() not in juz_sa]
    dialog = DialogBrakWizji(parent, model, tryb=tryb, zainstalowane=zainstalowane,
                             zalecane=zalecane, ram_gb=ram)
    dialog.exec()
    return dialog


POLECENIE_TESSERACT_LINUX = "sudo apt install tesseract-ocr tesseract-ocr-pol tesseract-ocr-eng"


class DialogBrakTekstu(QDialog):
    """Analiza AI wymaga odczytu tekstu (OCR) — co zrobić, gdy go brak.

    Wynik: ``akcja`` ∈ {"ustawienia", None}.
    """

    def __init__(self, parent, szczegoly: str = "", *, problem_tesseracta: str | None = None,
                 sprawdz_tesseract: bool = True):
        super().__init__(parent)
        import sys

        self.setObjectName("dialogBrakTekstu")
        self.setWindowTitle(t("ocr_required.title"))
        self.setMinimumWidth(540)
        self.akcja: str | None = None
        if problem_tesseracta is None and sprawdz_tesseract:
            from uslugi.odczyt_pdf import problem_tesseracta as diagnoza

            problem_tesseracta = diagnoza()
        uklad = QVBoxLayout(self)
        tytul = QLabel(t("ocr_required.title"))
        tytul.setObjectName("pulpitTytul")
        uklad.addWidget(tytul)
        for klucz in ("ocr_required.intro",):
            etykieta = QLabel(t(klucz))
            etykieta.setWordWrap(True)
            uklad.addWidget(etykieta)
        przyczyna = szczegoly.strip() or (
            problem_tesseracta if problem_tesseracta else t("ocr_required.blank_scan")
        )
        self.przyczyna = QLabel(t("ocr_required.reason", reason=przyczyna))
        self.przyczyna.setObjectName("podpowiedz")
        self.przyczyna.setWordWrap(True)
        uklad.addWidget(self.przyczyna)

        uklad.addWidget(DialogBrakWizji._naglowek("ocr_required.option_tesseract"))
        if sys.platform.startswith("linux"):
            wiersz = QHBoxLayout()
            polecenie = QLabel(f"<code>{POLECENIE_TESSERACT_LINUX}</code>")
            polecenie.setWordWrap(True)
            wiersz.addWidget(polecenie, 1)
            self.btn_kopiuj = QPushButton(t("vision.copy"))
            self.btn_kopiuj.clicked.connect(self._kopiuj)
            wiersz.addWidget(self.btn_kopiuj)
            uklad.addLayout(wiersz)
            jak = QLabel(t("ocr_required.linux_how"))
        else:
            jak = QLabel(t("ocr_required.windows_how"))
        jak.setWordWrap(True)
        jak.setObjectName("podpowiedz")
        uklad.addWidget(jak)
        uklad.addWidget(DialogBrakWizji._naglowek("ocr_required.option_model"))
        model = QLabel(t("ocr_required.model_how"))
        model.setWordWrap(True)
        model.setObjectName("podpowiedz")
        uklad.addWidget(model)

        dol = QHBoxLayout()
        self.btn_ustawienia = QPushButton(t("vision.settings"))
        self.btn_ustawienia.clicked.connect(self._ustawienia)
        dol.addWidget(self.btn_ustawienia)
        dol.addStretch()
        zamknij = QPushButton(t("vision.close"))
        zamknij.clicked.connect(self.reject)
        dol.addWidget(zamknij)
        uklad.addLayout(dol)

    def _kopiuj(self) -> None:
        QApplication.clipboard().setText(POLECENIE_TESSERACT_LINUX)
        self.btn_kopiuj.setText(t("vision.copied"))

    def _ustawienia(self) -> None:
        self.akcja = "ustawienia"
        self.accept()
