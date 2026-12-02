# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Deterministyczna kontrola IBAN/NRB i NIP, niezależna od lokalnego LLM."""
from __future__ import annotations

import re


def normalizuj_iban(wartosc: str) -> str:
    """Usuń wyłącznie odstępy, nie zmieniaj cyfr ani liter rachunku."""
    return re.sub(r"\s+", "", wartosc).upper()


def poprawny_iban(wartosc: str) -> bool:
    """Kontrola sumy modulo 97; obsługuje polski NRB i zapis IBAN."""
    numer = normalizuj_iban(wartosc)
    if re.fullmatch(r"[0-9]{26}", numer):
        numer = "PL" + numer
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", numer):
        return False
    if numer.startswith("PL") and len(numer) != 28:
        return False
    if not (15 <= len(numer) <= 34):
        return False
    przestawiony = numer[4:] + numer[:4]
    reszta = 0
    for znak in przestawiony:
        zawartosc = znak if znak.isdigit() else str(ord(znak) - ord("A") + 10)
        for cyfra in zawartosc:
            reszta = (reszta * 10 + int(cyfra)) % 97
    return reszta == 1


def zweryfikuj_numer_konta(wartosc: str) -> str:
    """Pusty numer jest dopuszczalny; niepusty wymaga poprawnej sumy."""
    numer = normalizuj_iban(wartosc)
    if not numer:
        return ""
    if not poprawny_iban(numer):
        raise ValueError(
            "Niepoprawny numer konta (NRB/IBAN lub suma kontrolna). "
            "Sprawdź go z oryginalnym rachunkiem."
        )
    return numer


def formatuj_numer_konta(wartosc: str | None) -> str:
    """Numer konta do wyświetlenia w grupach, jak w bankach i na fakturach.

    NRB: „61 1090 1014 0000 0712 1981 2874”; IBAN: „PL61 1090 1014 …”.
    Inny napis (np. błędny numer w trakcie poprawiania) zostaje bez zmian.
    """
    numer = normalizuj_iban(wartosc or "")
    if re.fullmatch(r"[0-9]{26}", numer):
        return numer[:2] + " " + " ".join(numer[i:i + 4] for i in range(2, 26, 4))
    if re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", numer):
        return " ".join(numer[i:i + 4] for i in range(0, len(numer), 4))
    return (wartosc or "").strip()


def konto_w_tekscie(wartosc: str, tekst: str) -> bool:
    """Czy ten sam ciąg cyfr rachunku występuje w tekście dokumentu."""
    cyfry = re.sub(r"\D", "", normalizuj_iban(wartosc or "")[-26:])
    if len(cyfry) != 26:
        return False
    zlaczony = re.sub(r"(?<=\d)[ \u00a0-](?=\d)", "", tekst or "")
    return re.search(rf"(?<!\d){cyfry}(?!\d)", zlaczony) is not None


def normalizuj_nip(value: str) -> str | None:
    """Zwróć 10 cyfr tylko dla NIP-u z poprawną sumą kontrolną."""
    digits = re.sub(r"[\s-]", "", value)
    if not re.fullmatch(r"[0-9]{10}", digits) or digits == "0000000000":
        return None
    factors = (6, 5, 7, 2, 3, 4, 5, 6, 7)
    check = sum(int(a) * w for a, w in zip(digits, factors)) % 11
    return digits if check == int(digits[-1]) else None
