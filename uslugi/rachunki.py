# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Obsługa importu PDF i formularza rachunku (bez OCR)."""
from __future__ import annotations

import re
import sqlite3
import os
import tempfile
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from baza.migracje import zastosuj_migracje
from baza.polaczenie import polacz, transakcja
from konfiguracja import katalog_danych
from uslugi.archiwum import MagazynDokumentow
from uslugi.kategorie import PODSTAWOWE_KATEGORIE, klucz_kategorii, podobne_kategorie
from uslugi.walidacja import zweryfikuj_numer_konta
from uslugi.finanse import (
    Finanse, cykl_faktury, _faktura_pola, sprawdz_date_platnosci, zdarzenie, uniewaznij_kompletnosc,
)


@dataclass(frozen=True)
class DaneRachunku:
    dokument_id: int
    dostawca: str
    numer: str
    kwota: str
    kategoria_id: int
    data_wystawienia: str = ""
    termin_platnosci: str = ""
    okres_od: str = ""
    okres_do: str = ""
    status: str = "do_zaplaty"
    uwagi: str = ""
    numer_konta: str = ""
    data_oplacenia: str = ""


class BrakDatyWystawienia(ValueError):
    """Faktura musi mieć datę wystawienia, aby można ją było rozliczyć."""


class BrakDatyOplacenia(ValueError):
    """Potwierdzenie płatności wymaga daty."""


class FakturaJuzIstnieje(ValueError):
    """Zapis wymaga osobnej zgody na nadpisanie już istniejącej faktury."""

    def __init__(self, rachunek_id: int):
        self.rachunek_id = rachunek_id
        super().__init__("Faktura jest już w bazie — wymagane potwierdzenie nadpisania")


def _klucz_faktury(wartosc: str) -> str:
    """Ujednolica spacje i wielkość liter bez modyfikowania numeru w SQLite."""
    return " ".join(wartosc.split()).casefold()


_WALUTA_KWOTY = re.compile(
    r"^(?:pln|zł|zl)\s*|\s*(?:pln|zł\.?|zl\.?|złotych|złote|złoty)$", re.IGNORECASE,
)


def kwota_na_grosze(tekst: str) -> int:
    """Kwota w groszach; dopuszcza oznaczenie waluty PLN/zł przed lub po liczbie."""
    znormalizowana = tekst.strip().replace("\u00a0", " ")
    znormalizowana = _WALUTA_KWOTY.sub("", znormalizowana).strip()
    znormalizowana = znormalizowana.replace(" ", "")
    if not re.fullmatch(r"\d{1,12}(?:[,.]\d{1,2})?", znormalizowana):
        raise ValueError("Kwota musi mieć postać np. 123,45 (maksymalnie 2 miejsca po przecinku)")
    return int(Decimal(znormalizowana.replace(",", ".")) * 100)


def grosze_na_kwote(grosze: int) -> str:
    return f"{grosze // 100},{grosze % 100:02d}"


def _data(tekst: str) -> str | None:
    tekst = tekst.strip()
    if not tekst:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", tekst):
        raise ValueError("Daty należy podawać w formacie RRRR-MM-DD")
    try:
        date.fromisoformat(tekst)
    except ValueError as blad:
        raise ValueError(f"Nieprawidłowa data: {tekst}") from blad
    return tekst


class RejestrRachunkow:
    def __init__(self, katalog: Path | None = None):
        self.katalog = Path(katalog if katalog is not None else katalog_danych()).resolve()
        self._otworz()

    def otworz_ponownie(self) -> None:
        """Otwórz bazę z tego samego katalogu po podmianie lub jej cofnięciu."""
        self.zamknij()
        self._otworz()

    def _zapisz_skladniki(self, rachunek_id: int, skladniki: list) -> None:
        """Wewnątrz transakcji: zastąp składniki faktury."""
        self.db.execute("DELETE FROM skladniki_rachunku WHERE rachunek_id = ?", (rachunek_id,))
        for lp, s in enumerate(skladniki, 1):
            self.db.execute(
                "INSERT INTO skladniki_rachunku(rachunek_id, lp, nazwa, okres_od, okres_do, "
                "ilosc, jednostka, cena_netto, stawka_vat, netto_grosze, szczegoly) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rachunek_id, lp, s.nazwa, s.okres_od, s.okres_do, s.ilosc, s.jednostka,
                 s.cena_netto, s.stawka_vat, int(s.netto_grosze), s.szczegoly),
            )

    def skladniki(self, dokument_id: int) -> list:
        """Zapisane składniki faktury dokumentu (puste, gdy brak)."""
        from uslugi.skladniki import Skladnik

        wiersze = self.db.execute(
            "SELECT s.* FROM skladniki_rachunku s JOIN rachunki r ON r.id = s.rachunek_id "
            "WHERE r.dokument_id = ? ORDER BY s.lp", (dokument_id,),
        ).fetchall()
        return [Skladnik(nazwa=w["nazwa"], netto_grosze=w["netto_grosze"],
                         okres_od=w["okres_od"], okres_do=w["okres_do"], ilosc=w["ilosc"],
                         jednostka=w["jednostka"], cena_netto=w["cena_netto"],
                         stawka_vat=w["stawka_vat"], szczegoly=w["szczegoly"])
                for w in wiersze]

    def _otworz(self) -> None:
        # Awaria między zmianą nazw przy przywracaniu mogłaby sprawić, że
        # brakujący katalog zostałby pomylony z pierwszym uruchomieniem.
        # Nie twórz pustej bazy, gdy obok leży zachowany stary katalog.
        if not self.katalog.exists() and any(
            list(self.katalog.parent.glob(self.katalog.name + suffix))
            for suffix in ("-przed-przywroceniem-*", "-przed-wyczyszczeniem-*")
        ):
            raise RuntimeError(
                "Wykryto przerwane przywracanie lub czyszczenie bazy. "
                "Nie utworzono pustej bazy. Sprawdź sąsiedni katalog "
                "'przed-przywroceniem' albo 'przed-wyczyszczeniem' i odzyskaj dane."
            )
        self.katalog.mkdir(parents=True, exist_ok=True, mode=0o700)
        sciezka_bazy = self.katalog / "swistak.sqlite3"
        byla_baza = sciezka_bazy.is_file() and sciezka_bazy.stat().st_size > 0
        self.db = polacz(sciezka_bazy)
        try:
            # Przy KAŻDEJ przyszłej migracji istniejącej bazy zrób spójny
            # snapshot SQLite; brak miejsca lub błąd kopii blokuje migrację.
            migracje = Path(__file__).resolve().parents[1] / "baza" / "schemat"
            if byla_baza and self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='migracje'"
            ).fetchone():
                zastosowane = {
                    row["nazwa"] for row in self.db.execute("SELECT nazwa FROM migracje")
                }
                wymagane = {p.name for p in migracje.glob("[0-9][0-9][0-9]_*.sql")}
                if wymagane - zastosowane:
                    self._kopia_bazy_przed_migracja()
            zastosuj_migracje(self.db)
            if self.db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("Kontrola SQLite po migracji nie powiodła się")
            if self.db.execute("PRAGMA foreign_key_check").fetchall():
                raise RuntimeError("Baza zawiera niespójne klucze obce")
            self.magazyn = MagazynDokumentow(self.katalog)
        except BaseException:
            self.db.close()
            raise

    def _kopia_bazy_przed_migracja(self) -> Path:
        """Spójna kopia SQLite sprzed migracji, zapisana atomowo.

        Nie obejmuje plików PDF: do pełnego backupu potrzebny będzie etap 4.
        Nie pomijaj błędu wykonania kopii przed zmianą schematu.
        """
        katalog = self.katalog / "kopie_migracji"
        katalog.mkdir(parents=True, exist_ok=True, mode=0o700)
        nazwa = (
            "swistak-przed-migracja-"
            + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            + "-" + uuid.uuid4().hex[:8] + ".sqlite3"
        )
        cel = katalog / nazwa
        deskryptor, tmp = tempfile.mkstemp(prefix=".przygotuj-", suffix=".tmp", dir=katalog)
        os.close(deskryptor)
        try:
            kopia = sqlite3.connect(tmp)
            try:
                self.db.backup(kopia)
            finally:
                kopia.close()
            os.replace(tmp, cel)
            os.chmod(cel, 0o600)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return cel

    def zamknij(self) -> None:
        self.db.close()

    def importuj_pdf(self, sciezka: str | Path) -> tuple[int, bool]:
        """Zwraca (id_dokumentu, czy_nowy); duplikaty rozpoznaje SHA-256."""
        with transakcja(self.db):
            # Na dyskach bez hardlinków zapis odbywa się bezpośrednio do
            # pliku docelowego. Inny import zaczeka na zakończenie kopiowania.
            plik = self.magazyn.kopiuj(sciezka, jest_w_bazie=self._czy_pdf_w_bazie)
            wiersz = self.db.execute(
                "SELECT id FROM dokumenty WHERE sha256 = ?", (plik.sha256,)
            ).fetchone()
            if wiersz:
                return int(wiersz["id"]), False
            kursor = self.db.execute(
                "INSERT INTO dokumenty "
                "(nazwa_zrodlowa, sha256, sciezka_wzgledna, rozmiar_bajtow) "
                "VALUES (?, ?, ?, ?)",
                (plik.nazwa_zrodlowa, plik.sha256, plik.sciezka_wzgledna, plik.rozmiar_bajtow),
            )
            return int(kursor.lastrowid), True

    def _czy_pdf_w_bazie(self, skrot: str, sciezka: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM dokumenty WHERE sha256=? OR sciezka_wzgledna=?",
            (skrot, sciezka),
        ).fetchone() is not None

    def dokumenty(self) -> list[sqlite3.Row]:
        return list(self.db.execute(
            "SELECT d.id, d.nazwa_zrodlowa, d.sha256, d.sciezka_wzgledna, "
            "d.dodano_utc, r.dostawca, r.kwota_grosze, r.status "
            "FROM dokumenty d LEFT JOIN rachunki r ON r.dokument_id = d.id "
            "ORDER BY d.id DESC"
        ))

    def faktury(self) -> list[sqlite3.Row]:
        """Zapisane faktury wraz z PDF i kategorią, wyłącznie odczyt SQLite.

        W obecnej wersji każda faktura ma jedną pozycję. Kategorię czytamy
        osobnym podzapytaniem, aby jeden rachunek zawsze dawał jeden wiersz.
        Nie obejmuje dokumentów PDF, dla których nie zapisano faktury.
        """
        return list(self.db.execute(
            "SELECT r.id, r.dokument_id, r.dostawca, r.numer, "
            "r.data_wystawienia, r.termin_platnosci, r.kwota_grosze, r.status, "
            "r.data_oplacenia, r.okres_do, r.wersja_rekordu, "
            "d.nazwa_zrodlowa, "
            "COALESCE((SELECT k.nazwa FROM pozycje_rachunku p "
            "JOIN kategorie k ON k.id = p.kategoria_id "
            "WHERE p.rachunek_id = r.id ORDER BY p.id LIMIT 1), '') AS kategoria "
            "FROM rachunki r "
            "JOIN dokumenty d ON d.id = r.dokument_id "
            "WHERE r.wycofano_utc IS NULL "
            "ORDER BY r.id DESC"
        ))

    def dokument(self, dokument_id: int) -> sqlite3.Row:
        wiersz = self.db.execute("SELECT * FROM dokumenty WHERE id = ?", (dokument_id,)).fetchone()
        if wiersz is None:
            raise ValueError("Nie znaleziono dokumentu")
        return wiersz

    def sciezka_pdf(self, dokument_id: int) -> Path:
        wiersz = self.dokument(dokument_id)
        return self.magazyn.sciezka(wiersz["sciezka_wzgledna"], wiersz["sha256"])

    def kategorie(self) -> list[sqlite3.Row]:
        return list(self.db.execute(
            "SELECT id, nazwa FROM kategorie WHERE aktywna = 1 ORDER BY nazwa COLLATE NOCASE"
        ))

    def kategorie_z_uzyciem(self) -> list[sqlite3.Row]:
        """Liczba przypisanych pozycji — tylko aktywne kategorie."""
        return list(self.db.execute(
            "SELECT k.id, k.nazwa, COUNT(p.id) AS liczba_faktur "
            "FROM kategorie k LEFT JOIN pozycje_rachunku p ON p.kategoria_id = k.id "
            "WHERE k.aktywna = 1 GROUP BY k.id, k.nazwa "
            "ORDER BY k.nazwa COLLATE NOCASE"
        ))

    def dodaj_kategorie(self, nazwa: str, *, zezwol_na_podobna: bool = False) -> int:
        """Chroni też API bazy przed przypadkowymi literówkami.

        Podobne, lecz świadomie rozróżnione kategorie wymagają jawnej flagi
        (GUI uzyskuje ją dopiero po potwierdzeniu). Nazwy równoważne
        po usunięciu diakrytyków są zawsze odrzucane.
        """
        nazwa = " ".join(nazwa.split())
        if not (1 <= len(nazwa) <= 80):
            raise ValueError("Nazwa kategorii musi mieć od 1 do 80 znaków")
        with transakcja(self.db):
            rows = self.db.execute(
                "SELECT nazwa FROM kategorie WHERE aktywna = 1"
            ).fetchall()
            labels = [row["nazwa"] for row in rows]
            equal = next(
                (original for original in labels
                 if klucz_kategorii(original) == klucz_kategorii(nazwa)),
                None,
            )
            if equal:
                raise ValueError(f"Kategoria „{equal}” już istnieje. Wybierz ją z listy.")
            close = podobne_kategorie(nazwa, labels)
            if close and not zezwol_na_podobna:
                raise ValueError(
                    "Istnieją podobne kategorie: " + ", ".join(close)
                    + ". Wybierz istniejącą lub świadomie zatwierdź nową."
                )
            try:
                cursor = self.db.execute(
                    "INSERT INTO kategorie(nazwa) VALUES (?)", (nazwa,)
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("Kategoria o tej nazwie już istnieje") from exc
            return int(cursor.lastrowid)

    def scal_kategorie(self, zrodlo_id: int, cel_id: int) -> int:
        """Świadome scalenie: przenieś przypisania, ukryj błędną kategorię.

        Nie modyfikuje rachunków, kwot, dokumentów ani wzorców. Kategorie
        fabryczne są chronione przed wycofaniem. Operacja atomowa; wywołujący
        musi uprzednio upewnić się, że żaden wzorzec nie używa nazwy źródła.
        """
        if (type(zrodlo_id) is not int or type(cel_id) is not int
                or zrodlo_id == cel_id):
            raise ValueError("Wybierz dwie różne kategorie")
        with transakcja(self.db):
            rows = self.db.execute(
                "SELECT id, nazwa FROM kategorie "
                "WHERE id IN (?, ?) AND aktywna = 1", (zrodlo_id, cel_id)
            ).fetchall()
            found = {int(row["id"]): row["nazwa"] for row in rows}
            if len(found) != 2:
                raise ValueError("Kategorie muszą istnieć i być aktywne")
            if found[zrodlo_id] in PODSTAWOWE_KATEGORIE:
                raise ValueError("Nie można wycofać kategorii podstawowej")
            count = int(self.db.execute(
                "SELECT COUNT(*) FROM pozycje_rachunku WHERE kategoria_id = ?",
                (zrodlo_id,)
            ).fetchone()[0])
            dotkniete = [int(r["rachunek_id"]) for r in self.db.execute(
                "SELECT DISTINCT rachunek_id FROM pozycje_rachunku "
                "WHERE kategoria_id=?", (zrodlo_id,)
            ).fetchall()]
            self.db.execute(
                "UPDATE pozycje_rachunku SET kategoria_id = ? WHERE kategoria_id = ?",
                (cel_id, zrodlo_id)
            )
            self.db.execute(
                "UPDATE kategorie SET aktywna = 0 WHERE id = ?", (zrodlo_id,)
            )
            for rachunek_id in dotkniete:
                self.db.execute(
                    "UPDATE rachunki SET wersja_rekordu=wersja_rekordu+1, "
                    "zmieniono_utc=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                    (rachunek_id,)
                )
                zdarzenie(
                    self.db,"invoice",rachunek_id,"scalenie_kategorii",
                    przed={"kategoria_id":zrodlo_id},
                    po={"kategoria_id":cel_id},
                    powod="Świadome scalenie kategorii"
                )
            return count

    def rachunek(self, dokument_id: int) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT r.*, p.kategoria_id "
            "FROM rachunki r LEFT JOIN pozycje_rachunku p ON p.rachunek_id = r.id "
            "WHERE r.dokument_id = ? ORDER BY p.id LIMIT 1", (dokument_id,)
        ).fetchone()

    def _pasujace_faktury(self, dane: DaneRachunku) -> list[sqlite3.Row]:
        """Rozpoznaje ten sam PDF lub dostawcę + numer faktury.

        Sam dostawca bez numeru nie wystarcza — miesięczne faktury tego
        samego operatora nie mogą być uznane za duplikaty.
        """
        firma = _klucz_faktury(dane.dostawca)
        numer = _klucz_faktury(dane.numer)
        rows = self.db.execute(
            "SELECT r.id, r.dokument_id, r.dostawca, r.numer, r.status, r.data_oplacenia, "
            "r.kwota_grosze, r.wycofano_utc, r.wersja_rekordu, d.nazwa_zrodlowa "
            "FROM rachunki r JOIN dokumenty d ON d.id = r.dokument_id "
            "WHERE r.wycofano_utc IS NULL OR r.dokument_id=? ORDER BY r.id",
            (dane.dokument_id,),
        ).fetchall()
        # Wycofana faktura zachowuje swój PDF. Zastąpić ją można innym
        # dokumentem, a ten sam PDF wymaga świadomego przywrócenia.
        if any(row["wycofano_utc"] is not None for row in rows):
            raise ValueError("Faktura dla tego PDF jest wycofana — najpierw ją przywróć")
        return [
            row for row in rows
            if row["dokument_id"] == dane.dokument_id
            or (firma and numer and
                _klucz_faktury(row["dostawca"]) == firma and
                _klucz_faktury(row["numer"]) == numer)
        ]

    def znajdz_duplikat(self, dane: DaneRachunku) -> sqlite3.Row | None:
        """Do wyświetlenia potwierdzenia; metoda nie zmienia bazy."""
        rows = self._pasujace_faktury(dane)
        if len(rows) > 1:
            raise ValueError(
                "Znaleziono kilka pasujących zapisów. "
                "Rozstrzygnij duplikaty przed nadpisaniem faktury."
            )
        return rows[0] if rows else None

    def zapisz_rachunek(self, dane: DaneRachunku, *,
                        nadpisz_id: int | None = None,
                        expected_version: int | None = None,
                        potwierdz_korekte_oplaconej: bool = False,
                        skladniki: list | None = None) -> int:
        """Nowy zapis bez zgody; zastąpienie tylko wskazanego ID po potwierdzeniu.

        ``skladniki``: lista ``uslugi.skladniki.Skladnik`` zapisywana w tej samej
        transakcji (zastępuje poprzednie). ``None`` — składniki bez zmian.
        """
        if skladniki is not None and len(skladniki) > 60:
            raise ValueError("Za dużo składników faktury (maks. 60)")
        dostawca = " ".join(dane.dostawca.split())
        if not dostawca or len(dostawca) > 200:
            raise ValueError("Dostawca jest wymagany (maks. 200 znaków)")
        if len(dane.numer.strip()) > 120 or len(dane.uwagi) > 2000:
            raise ValueError("Za długi numer rachunku lub uwagi")
        if dane.status not in ("do_zaplaty", "oplacony"):
            raise ValueError("Nieprawidłowy status rachunku")
        numer_konta = zweryfikuj_numer_konta(dane.numer_konta)
        kwota = kwota_na_grosze(dane.kwota)
        wystawiono = _data(dane.data_wystawienia)
        if wystawiono is None:
            raise BrakDatyWystawienia("Wpisz datę wystawienia faktury")
        dzien_platnosci = _data(dane.data_oplacenia) if dane.status == "oplacony" else None
        termin = _data(dane.termin_platnosci)
        od = _data(dane.okres_od)
        do = _data(dane.okres_do)
        if od and do and od > do:
            raise ValueError("Początek okresu nie może być późniejszy niż koniec")
        with transakcja(self.db):
            if not self.db.execute("SELECT 1 FROM dokumenty WHERE id = ?", (dane.dokument_id,)).fetchone():
                raise ValueError("Nie znaleziono dokumentu")
            if not self.db.execute(
                "SELECT 1 FROM kategorie WHERE id = ? AND aktywna = 1", (dane.kategoria_id,)
            ).fetchone():
                raise ValueError("Wybierz istniejącą kategorię")
            # Sprawdź identyfikację ponownie W TRANSAKCJI, aby warstwa
            # GUI lub inny kod nie mógł zapisać duplikatu bez zgody.
            dopasowania = self._pasujace_faktury(dane)
            if len(dopasowania) > 1:
                raise ValueError(
                    "Znaleziono kilka pasujących faktur. "
                    "Nie można bezpiecznie zdecydować, którą nadpisać."
                )
            istnieje = dopasowania[0] if dopasowania else None
            if istnieje and nadpisz_id is None:
                raise FakturaJuzIstnieje(int(istnieje["id"]))
            if nadpisz_id is not None and (
                type(nadpisz_id) is not int or not istnieje
                or int(istnieje["id"]) != nadpisz_id
            ):
                raise ValueError(
                    "Potwierdzenie dotyczy innej faktury. "
                    "Odśwież dane przed zapisem."
                )
            poprzedni = None
            status = "do_zaplaty"
            if istnieje:
                rachunek_id = int(istnieje["id"])
                poprzedni = self.db.execute(
                    "SELECT * FROM rachunki WHERE id=?", (rachunek_id,)
                ).fetchone()
                Finanse._wersja(poprzedni, expected_version)
                if poprzedni["status"] == "oplacony":
                    # Stary formularz potrafi wczytać domyślny status 'do zapłaty'.
                    # Nigdy nie cofaj istniejącej płatności przez nadpisanie OCR.
                    status = "oplacony"
                    if kwota != poprzedni["kwota_grosze"] and not potwierdz_korekte_oplaconej:
                        raise ValueError(
                            "Zmiana kwoty opłaconej faktury wymaga osobnego potwierdzenia"
                        )
            if (dane.status == "oplacony" and dzien_platnosci is None
                    and (poprzedni is None or not poprzedni["data_oplacenia"])):
                raise BrakDatyOplacenia("Wpisz datę opłacenia faktury")

            if (dzien_platnosci is None and poprzedni is not None
                    and poprzedni["status"] == "oplacony" and poprzedni["data_oplacenia"]):
                sprawdz_date_platnosci(poprzedni["data_oplacenia"], wystawiono)

            wartosci = (dostawca, dane.numer.strip(), wystawiono, termin, od, do,
                       kwota, status, dane.uwagi.strip(), numer_konta)
            if istnieje:
                self.db.execute(
                    "UPDATE rachunki SET dokument_id=?, dostawca=?, numer=?, data_wystawienia=?, "
                    "termin_platnosci=?, okres_od=?, okres_do=?, kwota_grosze=?, "
                    "status=?, uwagi=?, numer_konta=?, wersja_rekordu=wersja_rekordu+1, "
                    "zmieniono_utc=strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
                    "WHERE id=?", (dane.dokument_id, *wartosci, rachunek_id)
                )
                self.db.execute("DELETE FROM pozycje_rachunku WHERE rachunek_id = ?", (rachunek_id,))
            else:
                kursor = self.db.execute(
                    "INSERT INTO rachunki (dokument_id, dostawca, numer, data_wystawienia, "
                    "termin_platnosci, okres_od, okres_do, kwota_grosze, status, uwagi, numer_konta) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (dane.dokument_id, *wartosci),
                )
                rachunek_id = int(kursor.lastrowid)
            # Etap 1: jedna pozycja obejmuje całą kwotę. Późniejszy podział na wiele
            # kategorii będzie wymagał osobnego edytora i weryfikacji sumy pozycji.
            self.db.execute(
                "INSERT INTO pozycje_rachunku(rachunek_id, kategoria_id, kwota_grosze) "
                "VALUES (?, ?, ?)", (rachunek_id, dane.kategoria_id, kwota),
            )
            if skladniki is not None:
                self._zapisz_skladniki(rachunek_id, skladniki)
            aktualny = self.db.execute(
                "SELECT * FROM rachunki WHERE id=?", (rachunek_id,)
            ).fetchone()
            zdarzenie(self.db, "invoice", rachunek_id,
                      "edycja" if poprzedni else "dodanie",
                      przed=_faktura_pola(poprzedni),
                      po=_faktura_pola(aktualny),
                      powod="Potwierdzony zapis formularza" if poprzedni else "")
            if dzien_platnosci is not None:
                Finanse(self.db)._ustaw_oplacona_w_transakcji(aktualny, dzien_platnosci)
            stare_cykl = cykl_faktury(poprzedni) if poprzedni else None
            nowe_cykl = cykl_faktury(aktualny)
            if poprzedni is None or (poprzedni["okres_do"] != aktualny["okres_do"] or
                                    poprzedni["data_wystawienia"] != aktualny["data_wystawienia"]
                                    or poprzedni["dokument_id"] != aktualny["dokument_id"]):
                for cykl in {stare_cykl, nowe_cykl}:
                    uniewaznij_kompletnosc(
                        self.db, cykl, "Zmiana zestawu dokumentów faktury " + str(rachunek_id)
                    )
        return rachunek_id
