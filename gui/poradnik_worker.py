# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Zapytania do lokalnej Ollamy dla poradnika modeli — poza wątkiem GUI."""
from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Signal, Slot


class SygnalyWizjiModelu(QObject):
    gotowe = Signal(str, object)  # nazwa modelu, True/False/None


class ZadanieWizjiModelu(QRunnable):
    """Czy wskazany model przyjmie obraz faktury (znacznik w Ustawieniach)."""

    def __init__(self, model: str):
        super().__init__()
        self.model = model
        self.sygnaly = SygnalyWizjiModelu()

    @Slot()
    def run(self) -> None:
        from ai_core.ollama import OllamaProvider

        wynik = None
        try:
            wynik = OllamaProvider(timeout=3).supports_vision(self.model, timeout=2.5)
        except Exception:  # noqa: BLE001 - znacznik ma charakter informacyjny
            wynik = None
        self.sygnaly.gotowe.emit(self.model, wynik)


class SygnalyListyWizji(QObject):
    gotowe = Signal(object)  # lista nazw modeli z obsługą obrazów


class ZadanieListyWizji(QRunnable):
    """Zainstalowane modele, które widzą obrazy (przycisk w Ustawieniach)."""

    def __init__(self):
        super().__init__()
        self.sygnaly = SygnalyListyWizji()

    @Slot()
    def run(self) -> None:
        from uslugi.modele_wizji import zainstalowane_z_wizja

        try:
            wynik = zainstalowane_z_wizja()
        except Exception:  # noqa: BLE001 - poradnik działa także bez Ollamy
            wynik = []
        self.sygnaly.gotowe.emit(wynik)
