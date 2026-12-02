# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Składniki faktury: usługa, kontrola sum, zapis, ekstrakcja i karta GUI.

Dane wyłącznie zmyślone (fikcyjny dostawca energii, wymyślone stawki).
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QPainter, QPdfWriter
from PySide6.QtWidgets import QApplication, QMessageBox

import ustawienia
from ai_core.errors import InvalidResponse
from ai_core.ollama import OllamaProvider
from testy.pomoc_qt import zamknij_widget
from uslugi.analiza_ai_core import analizuj_przez_ai_core
from uslugi.analiza_llm import POLA, AnalizaModelu, OcenaPola
from uslugi.analiza_skladnikow import AnalizaSkladnikow, ocen_skladniki, ocen_wiersz
from uslugi.rachunki import DaneRachunku, RejestrRachunkow
from uslugi.skladniki import kontrola_sum, kwota_ze_znakiem, utworz_skladnik

TEKST = """=== STRONA 1 (metoda: tekst) ===
Sprzedawca: Syntetyczna Energia sp. z o.o.
Faktura VAT nr E/77/2026 z dnia 05.03.2026
=== STRONA 2 (metoda: tekst) ===
Opłata abonamentowa T-1 01.01.2026 28.02.2026 2,0000 mc 5,00000 23 10,00
Energia czynna G11 01.01.2026 28.02.2026 100 R 400 R 300 kWh 0,50000 23 150,00
Opłata stała T-1 01.01.2026 28.02.2026 2,0000 mc 20,00000 23 40,00
Sprzedaż ogółem 200,00 46,00 246,00
Do zapłaty: 246,00 zł"""
# Bez podsumowania „Sprzedaż ogółem”: odczytu tabeli nie da się potwierdzić
# sumą, więc składniki odczytuje model.
TEKST_BEZ_SUMY = TEKST.replace("Sprzedaż ogółem 200,00 46,00 246,00\n", "")


def wiersz(nazwa, netto, dowod, **inne):
    dane = {"nazwa": nazwa, "okres_od": "01.01.2026", "okres_do": "28.02.2026",
            "ilosc": None, "jednostka": None, "cena_netto": None, "stawka_vat": "23",
            "wartosc_netto": netto, "dowod": dowod}
    dane.update(inne)
    return dane


def odpowiedz(netto_trzeci="40,00"):
    return {
        "skladniki": [
            wiersz("Opłata abonamentowa", "10,00",
                   "Opłata abonamentowa T-1 01.01.2026 28.02.2026 2,0000 mc 5,00000 23 10,00",
                   ilosc="2,0000", jednostka="mc", cena_netto="5,00000"),
            wiersz("Energia czynna", "150,00",
                   "Energia czynna G11 01.01.2026 28.02.2026 100 R 400 R 300 kWh 0,50000 23 150,00",
                   ilosc="300", jednostka="kWh", cena_netto="0,50000"),
            wiersz("Opłata stała", netto_trzeci,
                   "Opłata stała T-1 01.01.2026 28.02.2026 2,0000 mc 20,00000 23 40,00"),
        ],
        "razem_netto": "200,00", "razem_vat": "46,00", "razem_brutto": "246,00",
        "dowod_razem": "Sprzedaż ogółem 200,00 46,00 246,00",
    }


class TestUslugaSkladnikow(unittest.TestCase):
    def test_skladnik_i_kwoty_ze_znakiem(self):
        s = utworz_skladnik(nazwa="  Korekta  zużycia ", netto="-12,50", okres_od="01.01.2026",
                            okres_do="2026-01-31", stawka_vat="23%")
        self.assertEqual((s.nazwa, s.netto_grosze, s.okres_od, s.stawka_vat),
                         ("Korekta zużycia", -1250, "2026-01-01", "23"))
        self.assertEqual(kwota_ze_znakiem("−3,00 zł"), -300)
        for zle in ({"nazwa": "", "netto": "1,00"}, {"nazwa": "X", "netto": "abc"},
                    {"nazwa": "X", "netto": "1,00", "okres_od": "31.12.2026",
                     "okres_do": "01.01.2026"}):
            with self.subTest(zle=zle), self.assertRaises(ValueError):
                utworz_skladnik(**zle)

    def test_kontrola_sum(self):
        lista = [utworz_skladnik(nazwa="A", netto="10,00"), utworz_skladnik(nazwa="B", netto="190,00")]
        ok = kontrola_sum(lista, razem_netto=20000, razem_vat=4600, razem_brutto=24600,
                          kwota_do_zaplaty=24600)
        self.assertTrue(ok.zgodna)
        self.assertEqual(ok.uwagi, ())
        zle = kontrola_sum(lista, razem_netto=20100)
        self.assertFalse(zle.zgodna)
        self.assertIn("różni się", zle.uwagi[0])
        nadplata = kontrola_sum(lista, razem_netto=20000, razem_vat=4600,
                                razem_brutto=24600, kwota_do_zaplaty=10000)
        self.assertTrue(nadplata.zgodna)  # informacja, nie błąd sumy
        self.assertIn("nadpłata", nadplata.uwagi[0])
        self.assertIsNone(kontrola_sum(lista).zgodna)


class TestOcenaSkladnikow(unittest.TestCase):
    def test_poprawne_wiersze_i_suma(self):
        wynik = ocen_skladniki(odpowiedz(), TEKST, kwota_do_zaplaty=24600)
        self.assertTrue(wynik.wszystkie_poprawne)
        self.assertEqual([s.netto_grosze for s in wynik.skladniki], [1000, 15000, 4000])
        self.assertEqual((wynik.razem_netto, wynik.razem_vat, wynik.razem_brutto),
                         (20000, 4600, 24600))
        self.assertTrue(wynik.kontrola.zgodna)

    def test_bledna_wartosc_wiersza_i_sumy(self):
        wynik = ocen_skladniki(odpowiedz("41,00"), TEKST)
        self.assertFalse(wynik.wiersze[2].poprawny)
        self.assertIn("netto", wynik.wiersze[2].komunikat.casefold())
        self.assertFalse(wynik.kontrola.zgodna)

    def test_wiersz_spoza_tekstu_i_suma_bez_dowodu(self):
        dane = odpowiedz()
        dane["skladniki"][0]["dowod"] = "Opłata wymyślona 99,00"
        dane["dowod_razem"] = "Razem 123,00"
        wynik = ocen_skladniki(dane, TEKST)
        self.assertFalse(wynik.wiersze[0].poprawny)
        self.assertIsNone(wynik.razem_netto)  # suma bez dowodu nie jest używana
        self.assertIsNone(wynik.kontrola.zgodna)

    def test_wiersz_uzytkownika_sprawdza_tylko_format(self):
        w = ocen_wiersz({"nazwa": "Opłata dodatkowa", "wartosc_netto": "7,00"}, TEKST,
                        bez_dowodu=True)
        self.assertTrue(w.poprawny)
        self.assertIn("Ciebie", w.komunikat)
        self.assertFalse(ocen_wiersz({"nazwa": "", "wartosc_netto": "7,00"}, TEKST,
                                     bez_dowodu=True).poprawny)


class TestZapisSkladnikow(unittest.TestCase):
    def test_zapis_z_faktura_zachowanie_i_czyszczenie(self):
        with tempfile.TemporaryDirectory() as folder:
            rejestr = RejestrRachunkow(Path(folder) / "dane")
            try:
                pdf = Path(folder) / "demo.pdf"
                pdf.write_bytes(b"%PDF-1.4\n% syntetyczny\n")
                dokument_id, _ = rejestr.importuj_pdf(pdf)
                kategoria = int(rejestr.kategorie()[0]["id"])
                dane = DaneRachunku(dokument_id=dokument_id, dostawca="Syntetyczna Energia",
                                    numer="E/77/2026", kwota="246,00", kategoria_id=kategoria,
                                    data_wystawienia="2026-03-05")
                skladniki = ocen_skladniki(odpowiedz(), TEKST).skladniki
                ident = rejestr.zapisz_rachunek(dane, skladniki=skladniki)
                zapisane = rejestr.skladniki(dokument_id)
                self.assertEqual([s.nazwa for s in zapisane],
                                 ["Opłata abonamentowa", "Energia czynna", "Opłata stała"])
                self.assertEqual(zapisane[1].ilosc, "300")
                wersja = int(rejestr.rachunek(dokument_id)["wersja_rekordu"])
                rejestr.zapisz_rachunek(dane, nadpisz_id=ident, expected_version=wersja)
                self.assertEqual(len(rejestr.skladniki(dokument_id)), 3)  # None = bez zmian
                wersja = int(rejestr.rachunek(dokument_id)["wersja_rekordu"])
                rejestr.zapisz_rachunek(dane, nadpisz_id=ident, expected_version=wersja,
                                        skladniki=[])
                self.assertEqual(rejestr.skladniki(dokument_id), [])
            finally:
                rejestr.zamknij()


def pola_modelu():
    import json
    wynik = {p: {"wartosc": None, "dowod": None} for p in POLA}
    wynik["kwota_do_zaplaty"] = {"wartosc": "246,00", "dowod": "Do zapłaty: 246,00 zł"}
    wynik["waluta"] = {"wartosc": "PLN", "dowod": "Do zapłaty: 246,00 zł"}
    return {"message": {"content": json.dumps(wynik)}, "prompt_eval_count": 500}


class TestEkstrakcjaSkladnikow(unittest.TestCase):
    def test_drugie_zapytanie_tylko_tekstowe(self):
        provider = OllamaProvider(timeout=5)
        import json
        caps = {"model_info": {"general.architecture": "gemma3"},
                "capabilities": ["completion", "vision"]}
        skladniki = {"message": {"content": json.dumps(odpowiedz())}, "prompt_eval_count": 500}
        with patch("uslugi.analiza_ai_core.przygotuj_obrazy_faktury", return_value=["ZmFrZQ=="]), \
                patch.object(provider, "_request",
                             side_effect=[caps, pola_modelu(), caps, skladniki]) as request:
            wynik = analizuj_przez_ai_core(TEKST_BEZ_SUMY, ["Energia"], provider=provider,
                                           sciezka_pdf=Path("/syntetyczny.pdf"), skladniki=True)
        drugie = request.call_args_list[3].args[1]
        self.assertNotIn("images", drugie["messages"][-1])
        self.assertIn("składników", drugie["messages"][0]["content"])
        # Wiersze z dowodem w tekście; „Razem” bez dowodu w tym tekście — pominięte.
        self.assertTrue(wynik.skladniki.wszystkie_poprawne)
        self.assertIsNone(wynik.skladniki.razem_netto)

    def test_tabela_pdf_z_suma_nie_wymaga_modelu(self):
        provider = OllamaProvider(timeout=5)
        import json
        with patch.object(provider, "generate_structured",
                          return_value=json.loads(pola_modelu()["message"]["content"])) as gen:
            wynik = analizuj_przez_ai_core(TEKST, ["Energia"], provider=provider, skladniki=True)
        self.assertEqual(gen.call_count, 1)  # tylko pola główne
        self.assertTrue(wynik.skladniki.kontrola.zgodna)
        self.assertEqual([s.nazwa for s in wynik.skladniki.skladniki],
                         ["Opłata abonamentowa", "Energia czynna", "Opłata stała"])
        self.assertEqual(wynik.skladniki.wiersze[0].komunikat, "Odczytane z tabeli PDF — sprawdź")

    def test_blad_skladnikow_nie_psuje_analizy(self):
        provider = OllamaProvider(timeout=5)

        def generuj(**kwargs):
            if kwargs["task_id"].startswith("components:"):
                raise InvalidResponse("Model zwrócił niepoprawną składnię JSON pól")
            import json
            return json.loads(pola_modelu()["message"]["content"])

        with patch.object(provider, "generate_structured", side_effect=generuj):
            wynik = analizuj_przez_ai_core(TEKST_BEZ_SUMY, ["Energia"], provider=provider,
                                           skladniki=True)
        self.assertTrue(wynik.oceny["kwota_do_zaplaty"].poprawne)
        self.assertIn("JSON", wynik.skladniki.blad)
        self.assertEqual(wynik.skladniki.wiersze, ())

    def test_bez_flagi_brak_drugiego_zapytania(self):
        provider = OllamaProvider(timeout=5)
        import json
        with patch.object(provider, "generate_structured",
                          return_value=json.loads(pola_modelu()["message"]["content"])) as gen:
            wynik = analizuj_przez_ai_core(TEKST, ["Energia"], provider=provider)
        self.assertEqual(gen.call_count, 1)
        self.assertIsNone(wynik.skladniki)


TABELA_GAZ = """=== STRONA 2 (metoda: tekst) ===
Grupa Data Wskazanie/typ odczytu Wsp. Cena VAT Wartość
taryfowa od do od do konw. netto [zł] [%] netto [zł]
Opłata abonamentowa T-1.1 01.01.2026 28.02.2026 2,0000 mc 5,00000 23 10,00
Paliwo gazowe G9 T-1.1 31.12.2025 28.02.2026 1000 R 1100 R 100 m³ 11,000 1100 kWh 0,20000 23 220,00
Dystrybucyjna stała T-1.1_XX 01.01.2026 28.02.2026 2,0000 mc 50,00000 23 100,00
A. Razem sprzedaż w okresie rozliczeniowym od 31.12.2025 do 28.02.2026 330,00
Sprzedaż VAT 23% 330,00 75,90 405,90
Sprzedaż ogółem 330,00 75,90 405,90
Do zapłaty: 405,90 zł"""


class TestTabelaZWarstwyPDF(unittest.TestCase):
    def test_wiersze_kolumny_i_suma(self):
        from uslugi.tabela_rozliczenia import odczytaj_tabele_rozliczenia

        wynik = odczytaj_tabele_rozliczenia(TABELA_GAZ, kwota_do_zaplaty=40590)
        nazwy = [s.nazwa for s in wynik.skladniki]
        self.assertEqual(nazwy, ["Opłata abonamentowa", "Paliwo gazowe", "Dystrybucyjna stała"])
        paliwo = wynik.skladniki[1]
        self.assertEqual((paliwo.ilosc, paliwo.jednostka, paliwo.cena_netto, paliwo.stawka_vat),
                         ("1100", "kWh", "0,20000", "23"))
        self.assertEqual((paliwo.okres_od, paliwo.okres_do), ("2025-12-31", "2026-02-28"))
        self.assertIn("odczyt 1000 R → 1100 R", paliwo.szczegoly)
        self.assertNotIn(" T", paliwo.szczegoly)  # kod taryfy to nie jednostka
        self.assertEqual((wynik.razem_netto, wynik.razem_vat, wynik.razem_brutto),
                         (33000, 7590, 40590))
        self.assertTrue(wynik.kontrola.zgodna)

    def test_bez_zgodnej_sumy_nie_ufa_regule(self):
        from uslugi.tabela_rozliczenia import odczytaj_tabele_rozliczenia

        self.assertIsNone(odczytaj_tabele_rozliczenia(TABELA_GAZ.replace("100,00", "101,00")))
        self.assertIsNone(odczytaj_tabele_rozliczenia(
            TABELA_GAZ.replace("A. Razem", "Suma częściowa").replace("Sprzedaż ogółem", "X")))

    def test_ocr_nie_jest_zrodlem_reguly(self):
        from uslugi.tabela_rozliczenia import odczytaj_tabele_rozliczenia

        self.assertIsNone(odczytaj_tabele_rozliczenia(TABELA_GAZ.replace("metoda: tekst",
                                                                         "metoda: ocr")))

    def test_dowod_z_kilku_linii(self):
        from uslugi.analiza_llm import POLA as P, ocena_json

        tekst = ("Bank wystawcy: Testowy Bank S.A.\n20.03.2026\n" + "opis " * 200
                 + "\nNumer konta: 61 1090 1014 0000 0712 1981 2874")
        dane = {x: {"wartosc": None, "dowod": None} for x in P}
        dane["numer_konta_bankowego"] = {
            "wartosc": "61109010140000071219812874",
            "dowod": "Bank wystawcy: Testowy Bank S.A.\nNumer konta: 61 1090 1014 0000 0712 1981 2874"}
        ocena = ocena_json(dane, tekst, ["Gaz"], obraz=True)["numer_konta_bankowego"]
        self.assertTrue(ocena.poprawne)
        # Mocniejszy dowód: suma kontrolna + ten sam numer w tekście dokumentu.
        self.assertIn("w dokumencie", ocena.komunikat)


class TestKartaSkladnikow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.katalog = tempfile.TemporaryDirectory()
        root = Path(self.katalog.name)
        self.prefs = patch.object(ustawienia, "path_settings", return_value=root / "p.json")
        self.prefs.start()
        ustawienia.save({"language": "pl", "ollama_model": "gemma3:4b"})
        pdf = root / "syntetyczna.pdf"
        writer = QPdfWriter(str(pdf))
        painter = QPainter(writer)
        painter.drawText(100, 100, "Syntetyczna faktura")
        painter.end()
        self.rejestr = RejestrRachunkow(root / "dane")
        from gui.okno_glowne import OknoGlowne

        self.okno = OknoGlowne(self.rejestr)
        self.kreator = self.okno.kreator
        self.kreator.otworz_pdf(pdf)
        self.analiza = self.kreator.analiza
        self.analiza._tekst = TEKST

    def tearDown(self):
        zamknij_widget(self.okno)
        self.rejestr.zamknij()
        self.prefs.stop()
        self.katalog.cleanup()

    def _wynik(self, netto_trzeci="40,00"):
        oceny = {p: OcenaPola(None, None, False, "Brak danych — uzupełnij ręcznie") for p in POLA}
        oceny["dostawca"] = OcenaPola("Syntetyczna Energia sp. z o.o.", "x", True,
                                      "Format poprawny — zweryfikuj z PDF")
        oceny["kwota_do_zaplaty"] = OcenaPola("246,00", "Do zapłaty: 246,00 zł", True,
                                              "Format poprawny — zweryfikuj z PDF")
        skladniki = ocen_skladniki(odpowiedz(netto_trzeci), TEKST, kwota_do_zaplaty=24600)
        dok = self.kreator.aktualny_dokument_id
        with patch("gui.dialog_przypisz_kategorie.DialogPrzypiszKategorie.open"):
            self.analiza._analiza_gotowa(dok, AnalizaModelu("demo", oceny, "obraz",
                                                             skladniki=skladniki))

    def test_karta_pokazuje_wiersze_i_zgodna_sume(self):
        self._wynik()
        tabela = self.analiza.tabela_skladnikow
        self.assertEqual(tabela.rowCount(), 3)
        self.assertEqual(tabela.item(0, 0).text(), "Opłata abonamentowa")
        self.assertEqual(tabela.item(0, 1).text(), "01.01.2026")
        self.assertIn("✓", tabela.item(2, 8).text())
        indeks = self.analiza.zakladki_ai.indexOf(self.analiza.karta_ai_skladniki)
        self.assertEqual(self.analiza.zakladki_ai.tabText(indeks), "SKŁADNIKI (3)")
        self.assertIn("zgadza się", self.analiza.info_skladnikow.text())

    def test_blad_w_wierszu_ostrzega_i_blokuje_przeniesienie_skladnikow(self):
        self._wynik("41,00")
        indeks = self.analiza.zakladki_ai.indexOf(self.analiza.karta_ai_skladniki)
        self.assertIn("⚠", self.analiza.zakladki_ai.tabText(indeks))
        with patch.object(QMessageBox, "information") as info:
            self.assertEqual(self.analiza._skladniki_do_przeniesienia(), [])
        info.assert_called_once()

    def test_poprawka_uzytkownika_i_zapis_z_faktura(self):
        self._wynik("41,00")
        tabela = self.analiza.tabela_skladnikow
        tabela.item(2, 7).setText("40,00")  # użytkownik poprawia wiersz
        self.assertIn("Ciebie", tabela.item(2, 8).text())
        self.assertTrue(self.analiza._skladniki_analiza.kontrola.zgodna)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.analiza.btn_przenies.click()
        formularz = self.kreator.formularz
        self.assertEqual(len(formularz.skladniki), 3)
        self.assertIn("Energia czynna", formularz.podsumowanie_wartosci["skladniki"].text())
        from ai_core.hybrid import today_warsaw
        from uslugi.daty import data_na_ekran

        # Bieżąca faktura: bez pytania o dawną płatność (osobny test niżej).
        formularz.ed_wystawiono.setText(data_na_ekran(today_warsaw()))
        formularz.ed_kwota.setText("246,00")
        formularz.wybor_kategoria.setCurrentIndex(1)
        self.kreator._zapisz_rachunek()
        dok = self.kreator.aktualny_dokument_id
        self.assertEqual([s.netto_grosze for s in self.rejestr.skladniki(dok)], [1000, 15000, 4000])

    def test_dodanie_i_usuniecie_wiersza(self):
        self._wynik()
        self.analiza._dodaj_skladnik()
        tabela = self.analiza.tabela_skladnikow
        self.assertEqual(tabela.rowCount(), 4)
        self.assertIn("⚠", tabela.item(3, 8).text())  # pusty wiersz: brak nazwy
        tabela.setCurrentCell(3, 0)
        self.analiza._usun_skladnik()
        self.assertEqual(tabela.rowCount(), 3)


if __name__ == "__main__":
    unittest.main()


class TestOknoWyniku(TestKartaSkladnikow):
    """Okno „Wynik analizy”: Faktura i Składniki w dużym, osobnym oknie."""

    def _po_analizie(self):
        self._wynik()
        with patch("gui.dialog_przypisz_kategorie.DialogPrzypiszKategorie.open"):
            self.app.processEvents()

    def test_okno_otwiera_sie_po_analizie_i_przenosi_karty(self):
        self._po_analizie()
        a = self.analiza
        self.assertTrue(a.okno_wyniku_otwarte)
        zakladki = a.okno_wyniku.zakladki
        self.assertEqual([zakladki.tabText(i) for i in range(zakladki.count())],
                         ["FAKTURA", "SKŁADNIKI (3)"])
        self.assertIs(zakladki.widget(0), a.karta_ai_dane)
        self.assertIs(a.zakladki_ai.widget(0), a.karta_ai_wynik_w_oknie)
        self.assertIn("osobnym oknie", a.info_okna_wyniku.text())
        self.assertIn("Składniki: 3 ✓", a.info_okna_wyniku.text())
        # Okno kategorii pojawia się nad oknem wyniku.
        self.assertIs(a._okno_kategorii.parentWidget(), a.okno_wyniku)

    def test_zamkniecie_przywraca_karty_a_przycisk_otwiera_ponownie(self):
        self._po_analizie()
        a = self.analiza
        a._okno_kategorii.reject()
        a.okno_wyniku.close()
        self.assertFalse(a.okno_wyniku_otwarte)
        self.assertIs(a.zakladki_ai.widget(0), a.karta_ai_dane)
        self.assertIs(a.zakladki_ai.widget(1), a.karta_ai_skladniki)
        self.assertEqual(a.zakladki_ai.indexOf(a.karta_ai_wynik_w_oknie), -1)
        self.assertTrue(a.btn_otworz_okno.isEnabled())
        a.btn_otworz_okno.click()
        self.assertTrue(a.okno_wyniku_otwarte)
        self.assertEqual(a.tabela_skladnikow.rowCount(), 3)  # dane zachowane

    def test_przeniesienie_danych_zamyka_okno(self):
        self._po_analizie()
        a = self.analiza
        a._okno_kategorii.reject()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            a.btn_przenies.click()
        self.assertFalse(a.okno_wyniku_otwarte)
        self.assertEqual(self.kreator.karty.currentIndex(), self.kreator.ETAP_EDYCJA)

    def test_nowa_analiza_zamyka_okno(self):
        self._po_analizie()
        self.analiza._okno_kategorii.reject()
        self.analiza.wyczysc_wynik()
        self.assertFalse(self.analiza.okno_wyniku_otwarte)
        self.assertIs(self.analiza.zakladki_ai.widget(0), self.analiza.karta_ai_dane)


class TestNumerKontaWGrupach(unittest.TestCase):
    KONTO = "61109010140000071219812874"  # przykładowy poprawny NRB

    def test_format_i_obecnosc_w_tekscie(self):
        from uslugi.walidacja import formatuj_numer_konta, konto_w_tekscie

        self.assertEqual(formatuj_numer_konta(self.KONTO), "61 1090 1014 0000 0712 1981 2874")
        self.assertEqual(formatuj_numer_konta("PL" + self.KONTO),
                         "PL61 1090 1014 0000 0712 1981 2874")
        self.assertEqual(formatuj_numer_konta("12 3"), "12 3")
        self.assertTrue(konto_w_tekscie(self.KONTO, "Konto: 61 1090 1014 0000 0712 1981 2874."))
        self.assertFalse(konto_w_tekscie(self.KONTO, "Konto: 9" + self.KONTO))

    def test_konto_w_dokumencie_mimo_dziwnego_cytatu(self):
        from uslugi.analiza_llm import POLA as P, ocena_json

        tekst = "Rachunek odbiorcy: 61 1090 1014 0000 0712 1981 2874"
        dane = {x: {"wartosc": None, "dowod": None} for x in P}
        dane["numer_konta_bankowego"] = {"wartosc": self.KONTO, "dowod": "Konto banku PKO"}
        ocena = ocena_json(dane, tekst, ["Gaz"], obraz=True)["numer_konta_bankowego"]
        self.assertTrue(ocena.poprawne)
        zly = dict(dane)
        zly["numer_konta_bankowego"] = {"wartosc": "61109010140000071219812875",
                                        "dowod": "Konto banku PKO"}
        self.assertFalse(ocena_json(zly, tekst, ["Gaz"], obraz=True)
                         ["numer_konta_bankowego"].poprawne)

    def test_formularz_pokazuje_grupy_a_zapisuje_cyfry(self):
        from gui.formularz_faktury import FormularzFaktury

        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            rejestr = RejestrRachunkow(Path(folder) / "dane")
            try:
                formularz = FormularzFaktury(rejestr, None)
                formularz.przetlumacz()
                formularz.wypelnij_z_analizy({"numer_konta_bankowego": self.KONTO})
                self.assertEqual(formularz.ed_konto.text(), "61 1090 1014 0000 0712 1981 2874")
                self.assertEqual(formularz.stan().numer_konta, self.KONTO)
                formularz.ed_konto.setText(self.KONTO)
                formularz.ed_konto.editingFinished.emit()
                self.assertEqual(formularz.ed_konto.text(), "61 1090 1014 0000 0712 1981 2874")
            finally:
                rejestr.zamknij()


class TestKolumnyDoPrzeciagania(TestKartaSkladnikow):
    def test_kolumny_skladnikow_mozna_poszerzac(self):
        from PySide6.QtWidgets import QHeaderView

        self._wynik()
        tabela = self.analiza.tabela_skladnikow
        naglowek = tabela.horizontalHeader()
        for kolumna in range(tabela.columnCount()):
            self.assertEqual(naglowek.sectionResizeMode(kolumna),
                             QHeaderView.ResizeMode.Interactive)
        naglowek.resizeSection(0, 333)  # jak przeciągnięcie myszą
        self.assertEqual(naglowek.sectionSize(0), 333)
        # Szerokość zostaje po ponownym wypełnieniu tabeli (np. po poprawce).
        tabela.item(2, 7).setText("40,00")
        self.assertEqual(naglowek.sectionSize(0), 333)


class TestDawnaFaktura(TestKartaSkladnikow):
    """Faktura sprzed lat nie powinna „beztrosko” wisieć jako do zapłaty."""

    def _wypelnij(self, termin_iso):
        from uslugi.daty import data_na_ekran

        formularz = self.kreator.formularz
        formularz.ed_dostawca.setText("Syntetyczna Energia")
        formularz.ed_kwota.setText("246,00")
        formularz.ed_wystawiono.setText(data_na_ekran(termin_iso))
        formularz.ed_termin.setText(data_na_ekran(termin_iso))
        formularz.wybor_kategoria.setCurrentIndex(1)
        return formularz

    def _odpowiedz(self, przycisk_klucz):
        from i18n import t

        def kliknij(okno):
            for przycisk in okno.buttons():
                if przycisk.text() == t(przycisk_klucz):
                    okno._kliknieto = przycisk
            return 0
        return kliknij

    def test_stara_faktura_pytanie_i_oznaczenie_opłaconej(self):
        from i18n import t

        self._wypelnij("2025-06-10")
        kliknieto = {}

        def exec_(okno):
            kliknieto["tak"] = next(b for b in okno.buttons() if b.text() == t("payment.old_paid"))
            return 0

        with patch.object(QMessageBox, "exec", exec_), \
                patch.object(QMessageBox, "clickedButton", lambda okno: kliknieto["tak"]), \
                patch("gui.kreator_faktury.QInputDialog.getText", return_value=("12.06.2025", True)):
            self.kreator._zapisz_rachunek()
        zapis = self.rejestr.rachunek(self.kreator.aktualny_dokument_id)
        self.assertEqual(zapis["status"], "oplacony")
        self.assertEqual(zapis["data_oplacenia"], "2025-06-12")

    def test_stara_faktura_nadal_do_zaplaty(self):
        from i18n import t

        self._wypelnij("2025-06-10")
        kliknieto = {}

        def exec_(okno):
            kliknieto["nie"] = next(b for b in okno.buttons() if b.text() == t("payment.old_unpaid"))
            return 0

        with patch.object(QMessageBox, "exec", exec_), \
                patch.object(QMessageBox, "clickedButton", lambda okno: kliknieto["nie"]):
            self.kreator._zapisz_rachunek()
        self.assertEqual(self.rejestr.rachunek(self.kreator.aktualny_dokument_id)["status"],
                         "do_zaplaty")

    def test_anulowanie_pytania_nie_zapisuje(self):
        self._wypelnij("2025-06-10")
        with patch.object(QMessageBox, "exec", lambda okno: 0), \
                patch.object(QMessageBox, "clickedButton", lambda okno: None):
            self.kreator._zapisz_rachunek()
        self.assertIsNone(self.rejestr.rachunek(self.kreator.aktualny_dokument_id))

    def test_biezaca_faktura_bez_pytania(self):
        from ai_core.hybrid import today_warsaw

        self._wypelnij(today_warsaw())
        with patch.object(QMessageBox, "exec", side_effect=AssertionError("nie pytaj")):
            self.kreator._zapisz_rachunek()
        self.assertEqual(self.rejestr.rachunek(self.kreator.aktualny_dokument_id)["status"],
                         "do_zaplaty")

    def test_pulpit_podpowiada_dawne_zaleglosci(self):
        from datetime import date
        from uslugi.finanse import Finanse

        self._wypelnij("2025-06-10")
        with patch.object(QMessageBox, "exec", lambda okno: 0), \
                patch.object(QMessageBox, "clickedButton",
                             lambda okno: next(b for b in okno.buttons()
                                               if b.text().startswith("Nie"))):
            self.kreator._zapisz_rachunek()
        sumy = Finanse(self.rejestr.db).podsumowanie_terminow(date(2026, 12, 2))
        self.assertEqual(sumy["old_overdue_count"], 1)
        self.okno.pulpit.odswiez()
        self.assertIn("ponad 90 dni po terminie: 1", self.okno.pulpit.opisy["overdue"].text())


class TestKoloryPilnosci(unittest.TestCase):
    def test_granice_jak_na_pulpicie(self):
        from uslugi.finanse import pilnosc_platnosci as p

        dzis = "2026-03-10"
        self.assertEqual(p("do_zaplaty", "2026-03-09", dzis), "po_terminie")
        self.assertEqual(p("do_zaplaty", "2026-03-10", dzis), "wkrotce")
        self.assertEqual(p("do_zaplaty", "2026-03-17", dzis), "wkrotce")
        self.assertEqual(p("do_zaplaty", "2026-03-18", dzis), "pozniej")
        self.assertIsNone(p("oplacony", "2026-03-01", dzis))
        self.assertIsNone(p("do_zaplaty", None, dzis))

    def test_moje_faktury_kolory_i_opis_statusu(self):
        from datetime import date, timedelta

        from ai_core.hybrid import today_warsaw
        from gui.tabela_faktur import KOLORY_PILNOSCI, PILNOSC_ROLE, TabelaFaktur
        from i18n import set_language

        QApplication.instance() or QApplication([])
        set_language("pl")
        dzis = date.fromisoformat(today_warsaw())
        with tempfile.TemporaryDirectory() as folder:
            rejestr = RejestrRachunkow(Path(folder) / "dane")
            try:
                kategoria = int(rejestr.kategorie()[0]["id"])
                for numer, przesuniecie in (("A/1", -5), ("B/2", 3), ("C/3", 20)):
                    pdf = Path(folder) / f"{numer.replace('/', '_')}.pdf"
                    pdf.write_bytes(b"%PDF-1.4\n% " + numer.encode() + b"\n")
                    dok, _ = rejestr.importuj_pdf(pdf)
                    rejestr.zapisz_rachunek(DaneRachunku(
                        dokument_id=dok, dostawca="Syntetyczny Dostawca", numer=numer,
                        kwota="10,00", kategoria_id=kategoria,
                        data_wystawienia=(dzis - timedelta(days=30)).isoformat(),
                        termin_platnosci=(dzis + timedelta(days=przesuniecie)).isoformat()))
                widok = TabelaFaktur(rejestr)
                widok.przetlumacz()
                widok.odswiez()
                wiersze = {}
                for r in range(widok.tabela.rowCount()):
                    wiersze[widok.tabela.item(r, 1).text()] = r
                oczekiwane = {"A/1": ("po_terminie", "5 dni po terminie"),
                              "B/2": ("wkrotce", "za 3 dni"),
                              "C/3": ("pozniej", "za 20 dni")}
                for numer, (pilnosc, opis) in oczekiwane.items():
                    r = wiersze[numer]
                    self.assertEqual(widok.tabela.item(r, 0).data(PILNOSC_ROLE), pilnosc)
                    self.assertEqual(widok.tabela.item(r, 4).background().color(),
                                     KOLORY_PILNOSCI[pilnosc])
                    self.assertIn(opis, widok.tabela.item(r, 6).text())
                    # Daty jak na fakturze.
                    self.assertRegex(widok.tabela.item(r, 3).text(), r"^\d{2}\.\d{2}\.\d{4}$")
                self.assertIn("po terminie", widok.legenda.text())
                widok.deleteLater()
            finally:
                rejestr.zamknij()
