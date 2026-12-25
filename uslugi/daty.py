# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Jeden format daty na ekranie (DD.MM.RRRR), ISO (RRRR-MM-DD) w bazie.

Polskie faktury używają DD.MM.RRRR, więc tak pokazujemy i przyjmujemy daty
w interfejsie. Baza i walidacja nadal pracują na ISO.
"""
from __future__ import annotations

import re
from datetime import date

_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
_PL = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")


def data_na_ekran(tekst: str | None) -> str:
    """ISO → DD.MM.RRRR; inne napisy bez zmian (np. błędna wartość do poprawy)."""
    tekst = (tekst or "").strip()
    if _ISO.fullmatch(tekst):
        try:
            return date.fromisoformat(tekst).strftime("%d.%m.%Y")
        except ValueError:
            return tekst
    return tekst


def data_do_zapisu(tekst: str | None) -> str:
    """DD.MM.RRRR (także D.M.RRRR) → ISO; ISO i inne napisy bez zmian.

    Niepoprawna data zostaje jak jest — walidacja zapisu pokaże komunikat.
    """
    tekst = (tekst or "").strip()
    dopasowanie = _PL.fullmatch(tekst)
    if dopasowanie:
        dzien, miesiac, rok = map(int, dopasowanie.groups())
        try:
            return date(rok, miesiac, dzien).isoformat()
        except ValueError:
            return tekst
    return tekst
