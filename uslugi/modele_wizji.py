# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Poradnik modeli „widzących” obrazy faktur — dla osób bez wiedzy o modelach.

Lista zalecanych modeli jest w pliku danych ``modele_wizji.json`` (łatwa
aktualizacja bez zmiany kodu). Moduł nie pobiera modeli ani nie łączy się
z internetem: sprawdza tylko lokalną Ollamę i pamięć komputera.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

PLIK_DANYCH = Path(__file__).with_name("modele_wizji.json")
MAKS_SPRAWDZANYCH_MODELI = 40


@dataclass(frozen=True)
class ZalecanyModel:
    nazwa: str
    rozmiar_gb: float
    min_ram_gb: float
    min_ollama: str
    polecany: bool
    opis: dict[str, str]

    @property
    def polecenie(self) -> str:
        return polecenie_instalacji(self.nazwa)

    def opis_w_jezyku(self, jezyk: str) -> str:
        return self.opis.get(jezyk) or self.opis.get("pl") or ""


def czy_chmurowy(nazwa: str) -> bool:
    tag = nazwa.casefold().rpartition(":")[2]
    return tag == "cloud" or tag.endswith("-cloud")


def polecenie_instalacji(nazwa: str) -> str:
    return f"ollama pull {nazwa}"


def wczytaj_zalecane(sciezka: Path | None = None) -> list[ZalecanyModel]:
    """Lista z pliku danych; uszkodzony plik daje pustą listę, nie awarię GUI."""
    try:
        dane = json.loads((sciezka or PLIK_DANYCH).read_text(encoding="utf-8"))
        wynik = []
        for pozycja in dane["modele"]:
            nazwa = str(pozycja["nazwa"]).strip()
            if not nazwa or len(nazwa) > 120 or any(z.isspace() for z in nazwa):
                continue
            wynik.append(ZalecanyModel(
                nazwa=nazwa,
                rozmiar_gb=float(pozycja["rozmiar_gb"]),
                min_ram_gb=float(pozycja.get("min_ram_gb", 0)),
                min_ollama=str(pozycja.get("min_ollama", "")),
                polecany=bool(pozycja.get("polecany", False)),
                opis={k: str(v) for k, v in dict(pozycja.get("opis", {})).items()},
            ))
        return wynik
    except (OSError, ValueError, KeyError, TypeError):
        return []


def pamiec_ram_gb() -> float | None:
    """Całkowita pamięć RAM komputera w GB albo None, gdy nie da się ustalić."""
    try:
        if sys.platform == "win32":
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = _Status()
            status.dwLength = ctypes.sizeof(_Status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None
            bajty = status.ullTotalPhys
        else:
            bajty = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return None
    return round(bajty / 1024 ** 3, 1) if bajty > 0 else None


def zalecane_dla_komputera(
    ram_gb: float | None, modele: list[ZalecanyModel] | None = None,
) -> list[ZalecanyModel]:
    """Modele mieszczące się w pamięci; polecany na początku, potem od najmniejszych.

    Przy nieznanej pamięci pokazujemy modele dla 8 GB — bezpieczny wybór.
    """
    lista = wczytaj_zalecane() if modele is None else modele
    limit = ram_gb if ram_gb is not None else 8
    pasujace = [m for m in lista if m.min_ram_gb <= limit]
    if not pasujace:  # bardzo mało pamięci: pokaż choć najmniejszy
        pasujace = sorted(lista, key=lambda m: m.rozmiar_gb)[:1]
    return sorted(pasujace, key=lambda m: (not m.polecany, m.rozmiar_gb, m.nazwa))


def zainstalowane_z_wizja(provider=None, *, timeout: float = 2.5) -> list[str]:
    """Modele w lokalnej Ollamie, które na pewno przyjmą obraz faktury."""
    from ai_core.errors import AICoreError
    from ai_core.ollama import OllamaProvider

    adapter = provider or OllamaProvider(timeout=timeout)
    try:
        nazwy = adapter.list_models(timeout=timeout)
    except AICoreError:
        return []
    wynik = []
    for nazwa in nazwy[:MAKS_SPRAWDZANYCH_MODELI]:
        # Modele „-cloud” działają na serwerach Ollamy — faktura opuściłaby komputer.
        if czy_chmurowy(nazwa):
            continue
        if adapter.supports_vision(nazwa, timeout=timeout) is True:
            wynik.append(nazwa)
    return wynik
