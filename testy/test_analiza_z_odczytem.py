# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Analiza AI sama wykonuje odczyt tekstu (OCR jest wymagany).

Dane wyłącznie syntetyczne: zmyślony dostawca, kwoty i daty.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide6.QtGui import QPainter, QPdfWriter
from PySide6.QtWidgets import QApplication, QMessageBox

import ustawienia
from testy.pomoc_qt import zamknij_widget
from uslugi.analiza_llm import POLA, AnalizaModelu, OcenaPola, ocena_json, przygotuj_zapytanie
from uslugi.geometria import Zaznaczenie
from uslugi.odczyt_pdf import TekstStrony, WynikOdczytu
from uslugi.rachunki import RejestrRachunkow
from gui.analiza_worker import ZadanieAnalizy
from gui.odczyt_worker import ZadanieOdczytu

TEKST = ("Sprzedawca: Syntetyczna Energia sp. z o.o.\n"
         "ul. Przykładowa 1, 00-001 Miasto\n"
         "Faktura VAT nr S/1234/2026 z dnia 05.03.2026\n"
         "Data sprzedaży: 28.02.2026\n"
         "Razem do zapłaty: 87,40 zł\nTermin płatności: 20.03.2026")


class TestAnalizaZAutomatycznymOdczytem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.katalog = tempfile.TemporaryDirectory()
        root = Path(self.katalog.name)
        self.patch_prefs = patch.object(ustawienia, "path_settings",
                                        return_value=root / "prefs.json")
        self.patch_prefs.start()
        ustawienia.save({"language": "pl", "ollama_model": "gemma3:4b"})
        pdf = root / "syntetyczna.pdf"
        writer = QPdfWriter(str(pdf))
        painter = QPainter(writer)
        painter.drawText(100, 100, "Syntetyczna faktura DEMO")
        painter.end()
        self.rejestr = RejestrRachunkow(root / "dane")
        from gui.okno_glowne import OknoGlowne

        self.okno = OknoGlowne(self.rejestr)
        self.kreator = self.okno.kreator
        self.kreator.otworz_pdf(pdf)
        self.assertIsNotNone(self.kreator.aktualny_dokument_id)

    def tearDown(self):
        zamknij_widget(self.okno)
        self.rejestr.zamknij()
        self.patch_prefs.stop()
        self.katalog.cleanup()

    def _pula(self):
        """Jedna wspólna pula Qt; zadania rozróżniamy po typie."""
        return patch("PySide6.QtCore.QThreadPool.globalInstance")

    @staticmethod
    def _zadania(pula, typ):
        return [c.args[0] for c in pula.return_value.start.call_args_list
                if isinstance(c.args[0], typ)]

    def _zakoncz_odczyt(self, tekst: str) -> None:
        odczyt = self.kreator.odczyt
        odczyt._odczyt_gotowy(WynikOdczytu((TekstStrony(0, tekst, "tekst"),)))

    def test_analiza_najpierw_odczytuje_tekst_potem_wysyla_obrazy_i_tekst(self):
        analiza = self.kreator.analiza
        with self._pula() as pula:
            analiza.btn_analizuj.click()
            odczyty = self._zadania(pula, ZadanieOdczytu)
            self.assertEqual(len(odczyty), 1)
            self.assertIsNone(odczyty[0].obszar)
            self.assertEqual(self._zadania(pula, ZadanieAnalizy), [])
            self.assertEqual(analiza.postep_ai.maximum(), 0)  # animacja trwa
            self.assertIn("odczyt", analiza.info_ai.text().casefold())
            self._zakoncz_odczyt(TEKST)
            analizy = self._zadania(pula, ZadanieAnalizy)
        self.assertEqual(len(analizy), 1)
        self.assertIn("87,40", analizy[0].tekst)
        self.assertIsNotNone(analizy[0].sciezka_pdf)  # obrazy + tekst
        self.assertEqual(self.kreator.karty.currentIndex(), self.kreator.ETAP_ANALIZA)

    def test_kolejna_analiza_nie_czyta_pdf_ponownie(self):
        analiza = self.kreator.analiza
        with self._pula():
            analiza.btn_analizuj.click()
            self._zakoncz_odczyt(TEKST)
        analiza._zadanie_ai = None
        analiza._aktualizuj_ai()
        with self._pula() as pula:
            analiza.btn_analizuj.click()
        self.assertEqual(self._zadania(pula, ZadanieOdczytu), [])
        self.assertEqual(len(self._zadania(pula, ZadanieAnalizy)), 1)

    def test_brak_tekstu_blokuje_analize_i_pokazuje_poradnik(self):
        analiza = self.kreator.analiza
        with self._pula() as pula, \
                patch("gui.dialog_brak_wizji.DialogBrakTekstu") as poradnik:
            poradnik.return_value.akcja = None
            analiza.btn_analizuj.click()
            self._zakoncz_odczyt("")
        self.assertEqual(self._zadania(pula, ZadanieAnalizy), [])
        poradnik.assert_called_once()
        self.assertIn("OCR", analiza.info_ai.text())

    def test_blad_odczytu_w_analizie_daje_poradnik_zamiast_ostrzezenia(self):
        analiza = self.kreator.analiza
        with self._pula() as pula, \
                patch("gui.dialog_brak_wizji.DialogBrakTekstu") as poradnik, \
                patch.object(QMessageBox, "warning") as ostrzezenie:
            poradnik.return_value.akcja = "ustawienia"
            analiza.btn_analizuj.click()
            self.kreator.odczyt._odczyt_blad("Nie znaleziono programu Tesseract OCR.")
        ostrzezenie.assert_not_called()
        self.assertEqual(self._zadania(pula, ZadanieAnalizy), [])
        self.assertIn("Tesseract", poradnik.call_args.args[1])
        self.assertIs(self.okno.moduly.currentWidget(), self.okno.ustawienia)

    def test_analiza_zaznaczonego_fragmentu_bez_obrazow(self):
        analiza = self.kreator.analiza
        self.assertFalse(analiza.btn_analizuj_zaznaczenie.isEnabled())
        self.kreator._zaznaczenie(Zaznaczenie(0, 0.1, 0.1, 0.6, 0.4))
        self.assertTrue(analiza.btn_analizuj_zaznaczenie.isEnabled())
        with self._pula() as pula:
            analiza.btn_analizuj_zaznaczenie.click()
            self.assertIsNotNone(self._zadania(pula, ZadanieOdczytu)[0].obszar)
            self._zakoncz_odczyt("Razem do zapłaty: 87,40 zł")
            analizy = self._zadania(pula, ZadanieAnalizy)
        self.assertIsNone(analizy[0].sciezka_pdf)
        # Fragment nie zastępuje pełnego odczytu przy zwykłej analizie.
        self.assertEqual(self.kreator._odczyt_zakres, "obszar")

    def test_qr_w_karcie_dane(self):
        with patch.object(self.kreator, "_otworz_qr") as qr:
            self.kreator.analiza.qr_zadany.disconnect()
            self.kreator.analiza.qr_zadany.connect(qr)
            self.kreator.analiza.btn_qr.click()
        qr.assert_called_once()

    def test_krotka_ocena_z_pelnym_opisem_w_dymku(self):
        analiza = self.kreator.analiza
        oceny = {p: OcenaPola(None, None, False, "Brak danych — uzupełnij ręcznie") for p in POLA}
        oceny["data_wystawienia"] = OcenaPola(
            "2026-02-28", "Data sprzedaży: 28.02.2026", False,
            "Dowód dotyczy daty sprzedaży, nie wystawienia",
        )
        analiza._dokument_id = self.kreator.aktualny_dokument_id
        analiza._analiza_gotowa(self.kreator.aktualny_dokument_id,
                                AnalizaModelu("demo", oceny, "obraz"))
        komorka = analiza.tabela_ai.item(POLA.index("data_wystawienia"), 3)
        self.assertEqual(komorka.text(), "⚠ To data sprzedaży")
        self.assertIn("nagłówek faktury", komorka.toolTip())


    def _wynik_z_kategoria(self, kategoria):
        oceny = {p: OcenaPola(None, None, False, "Brak danych — uzupełnij ręcznie") for p in POLA}
        oceny["kategoria_sugerowana"] = OcenaPola(kategoria, None, bool(kategoria),
                                                  "Format poprawny — zweryfikuj z PDF")
        analiza = self.kreator.analiza
        analiza._dokument_id = self.kreator.aktualny_dokument_id
        analiza._analiza_gotowa(self.kreator.aktualny_dokument_id,
                                AnalizaModelu("demo", oceny, "obraz"))
        return analiza

    def test_kategoria_wymaga_wyboru_uzytkownika(self):
        analiza = self._wynik_z_kategoria("Gaz")
        ocena = analiza._analiza.oceny["kategoria_sugerowana"]
        self.assertFalse(ocena.poprawne)
        self.assertIn("wybierz", ocena.komunikat.casefold())
        lista = analiza.wybor_kategorii_ai
        nazwy = [lista.itemText(i) for i in range(lista.count())]
        self.assertIn("Gaz", nazwy)
        self.assertIn("Dodaj nową", nazwy[-1])
        self.assertEqual(lista.currentData(), "Gaz")
        analiza._wybrano_kategorie(lista.findData("Prąd") if lista.findData("Prąd") >= 0
                                   else lista.findData("Gaz"))
        ocena = analiza._analiza.oceny["kategoria_sugerowana"]
        self.assertTrue(ocena.poprawne)
        self.assertEqual(ocena.komunikat, "Kategoria wybrana przez Ciebie")

    def test_brak_propozycji_pokazuje_pusty_wybor(self):
        analiza = self._wynik_z_kategoria(None)
        self.assertEqual(analiza.wybor_kategorii_ai.currentIndex(), 0)
        self.assertEqual(analiza._analiza.oceny["kategoria_sugerowana"].komunikat,
                         "Wybierz kategorię z listy")

    def test_dodaj_nowa_otwiera_okno_kategorii(self):
        analiza = self._wynik_z_kategoria("Gaz")
        with patch.object(self.kreator, "_dodaj_kategorie") as okno:
            analiza.wybor_kategorii.disconnect()
            analiza.wybor_kategorii.connect(okno)
            lista = analiza.wybor_kategorii_ai
            analiza._wybrano_kategorie(lista.count() - 1)
        okno.assert_called_once()
        self.assertFalse(analiza._analiza.oceny["kategoria_sugerowana"].poprawne)

    def test_kategoria_z_zatwierdzonego_wzorca(self):
        self.kreator.analiza._aktywny_wzorzec = {"category": "Gaz"}
        analiza = self._wynik_z_kategoria("Inne")
        ocena = analiza._analiza.oceny["kategoria_sugerowana"]
        self.assertTrue(ocena.poprawne)
        self.assertEqual(ocena.wartosc, "Gaz")
        self.assertIn("wzorca", ocena.komunikat)


    def test_nowa_faktura_bez_kategorii_otwiera_okno(self):
        from gui.dialog_przypisz_kategorie import DialogPrzypiszKategorie

        analiza = self._wynik_z_kategoria("Gaz")
        with patch.object(DialogPrzypiszKategorie, "open") as otworz:
            self.app.processEvents()  # okno pojawia się po pokazaniu wyników
        otworz.assert_called_once()
        okno = analiza._okno_kategorii
        self.assertIsInstance(okno, DialogPrzypiszKategorie)
        self.assertEqual(okno.lista.currentData(), "Gaz")
        self.assertIn("propozycja AI", okno.lista.currentText())
        okno.btn_przypisz.click()
        self.assertIsNone(analiza._okno_kategorii)
        ocena = analiza._analiza.oceny["kategoria_sugerowana"]
        self.assertTrue(ocena.poprawne)
        self.assertEqual(ocena.wartosc, "Gaz")

    def test_okno_bez_propozycji_wymaga_wyboru(self):
        from gui.dialog_przypisz_kategorie import DialogPrzypiszKategorie

        analiza = self._wynik_z_kategoria(None)
        with patch.object(DialogPrzypiszKategorie, "open"):
            self.app.processEvents()
        okno = analiza._okno_kategorii
        self.assertFalse(okno.btn_przypisz.isEnabled())
        with patch.object(self.kreator, "_dodaj_kategorie") as dodaj:
            analiza.wybor_kategorii.disconnect()
            analiza.wybor_kategorii.connect(dodaj)
            okno.btn_dodaj.click()
        dodaj.assert_called_once()

    def test_okno_nie_pojawia_sie_przy_kategorii_z_wzorca(self):
        from gui.dialog_przypisz_kategorie import DialogPrzypiszKategorie

        self.kreator.analiza._aktywny_wzorzec = {"category": "Gaz"}
        analiza = self._wynik_z_kategoria("Inne")
        with patch.object(DialogPrzypiszKategorie, "open") as otworz:
            self.app.processEvents()
        otworz.assert_not_called()
        self.assertIsNone(analiza._okno_kategorii)


class TestWarstwaTekstowaIDowodRozdzielony(unittest.TestCase):
    SMIECI = ("Numer klienta: 12345\n"
              + "(cid:101)(cid:102) " * 300 + "\n"
              + "O P ul G d . b J N a io iG n r a c O a K : b a r z \n"
              + "Termin płatności: 20.03.2026")

    def test_czyszczenie_cid_i_rozbitych_wierszy(self):
        from uslugi.odczyt_pdf import PROG_SMIECI, oczysc_warstwe_tekstowa

        czysty, udzial = oczysc_warstwe_tekstowa(self.SMIECI)
        self.assertNotIn("cid:", czysty)
        self.assertNotIn("O P ul G", czysty)
        self.assertIn("Numer klienta: 12345", czysty)
        self.assertIn("Termin płatności: 20.03.2026", czysty)
        self.assertGreater(udzial, PROG_SMIECI)
        self.assertEqual(oczysc_warstwe_tekstowa("Zwykły czytelny tekst faktury")[1], 0.0)

    def test_sklejone_daty_z_tabeli_sa_rozdzielane(self):
        from uslugi.analiza_llm import jedyna_data_w_dowodzie
        from uslugi.odczyt_pdf import oczysc_warstwe_tekstowa

        czysty, _ = oczysc_warstwe_tekstowa("Opłata stała 01.02.202628.02.2026 2,0000 mc")
        self.assertIn("01.02.2026 28.02.2026", czysty)
        self.assertIsNone(jedyna_data_w_dowodzie(czysty))  # dwie daty, nie jedna

    def test_nieczytelna_warstwa_idzie_do_ocr(self):
        from PIL import Image
        from uslugi.odczyt_pdf import odczytaj_pdf

        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / "syntetyczny.pdf"
            Image.new("RGB", (300, 400), "white").save(pdf)
            with patch("pdfplumber.page.Page.extract_text", return_value=self.SMIECI), \
                    patch("uslugi.odczyt_pdf._uruchom_ocr",
                          return_value="Wartość do zapłaty: 87,40 zł (OCR)") as ocr:
                wynik = odczytaj_pdf(pdf)
            ocr.assert_called_once()
            # Czytelne wiersze warstwy PDF zostają; OCR to oznaczone uzupełnienie.
            self.assertEqual(wynik.strony[0].metoda, "tekst_ocr")
            self.assertIn("Numer klienta: 12345", wynik.tekst_dla_llm)
            self.assertIn("UZUPEŁNIENIE OCR", wynik.tekst_dla_llm)
            self.assertIn("87,40 zł (OCR)", wynik.tekst_dla_llm)
            self.assertNotIn("cid:", wynik.tekst_dla_llm)
            # Dowód z warstwy PDF ma pierwszeństwo przed OCR.
            from uslugi.analiza_llm import znajdz_dowod
            self.assertEqual(znajdz_dowod("Numer klienta: 12345",
                                          wynik.tekst_dla_llm).metoda, "tekst")
            self.assertEqual(znajdz_dowod("Wartość do zapłaty: 87,40 zł",
                                          wynik.tekst_dla_llm).metoda, "ocr")
            # Bez działającego OCR zostaje oczyszczony tekst, a nie śmieci.
            with patch("pdfplumber.page.Page.extract_text", return_value=self.SMIECI), \
                    patch("uslugi.odczyt_pdf._uruchom_ocr", return_value=""):
                wynik = odczytaj_pdf(pdf)
            self.assertEqual(wynik.strony[0].metoda, "tekst")
            self.assertNotIn("cid:", wynik.tekst_dla_llm)

    def test_strona_calkiem_nieczytelna_bierze_sam_ocr(self):
        from PIL import Image
        from uslugi.odczyt_pdf import odczytaj_pdf

        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / "syntetyczny.pdf"
            Image.new("RGB", (300, 400), "white").save(pdf)
            with patch("pdfplumber.page.Page.extract_text",
                       return_value="(cid:1)(cid:2) " * 400 + "\nab"), \
                    patch("uslugi.odczyt_pdf._uruchom_ocr",
                          return_value="Do zapłaty: 87,40 zł"):
                wynik = odczytaj_pdf(pdf)
        self.assertEqual(wynik.strony[0].metoda, "ocr")
        self.assertNotIn("UZUPEŁNIENIE", wynik.tekst_dla_llm)

    def test_polecenie_kaze_brac_cyfry_z_warstwy_pdf(self):
        system = przygotuj_zapytanie("=== STRONA 1 (metoda: tekst) ===\nx", ["Gaz"],
                                     "demo", obraz=True)["messages"][-1]["content"]
        self.assertIn("DOKŁADNA warstwa PDF", system)
        self.assertNotIn("przepisz dowód tak jak w OCR", system)

    def test_kwota_rozdzielona_od_etykiety(self):
        from uslugi.analiza_llm import znajdz_dowod

        tekst = ("Łącznie do zapłaty:\nBieżąca faktura 87,40 zł\nOdsetki 0,00 zł\n"
                 "87,40 zł\nTermin płatności: 20.03.2026")
        wynik = {p: {"wartosc": None, "dowod": None} for p in POLA}
        wynik["kwota_do_zaplaty"] = {"wartosc": "87,40", "dowod": "Łącznie do zapłaty: 87,40 zł"}
        wynik["waluta"] = {"wartosc": "PLN", "dowod": "87,40 zł"}
        ocena = ocena_json(wynik, tekst, ["Gaz"], obraz=True)["kwota_do_zaplaty"]
        self.assertTrue(ocena.poprawne)
        self.assertIn("w częściach", ocena.komunikat)
        self.assertIsNone(znajdz_dowod("Łącznie do zapłaty: 87,49 zł", tekst))
        self.assertIsNone(znajdz_dowod("Razem do zapłaty: 87,40 zł", "Wpłata 87,40 zł"))

    def test_kategoria_nie_wymaga_dowodu_w_tekscie(self):
        wynik = {p: {"wartosc": None, "dowod": None} for p in POLA}
        wynik["kategoria_sugerowana"] = {"wartosc": "Gaz", "dowod": None}
        self.assertTrue(ocena_json(wynik, "", ["Gaz"])["kategoria_sugerowana"].poprawne)
        wynik["kategoria_sugerowana"] = {"wartosc": "Kosmos", "dowod": None}
        self.assertFalse(ocena_json(wynik, "", ["Gaz"])["kategoria_sugerowana"].poprawne)


class TestWalidacjaPolskichFaktur(unittest.TestCase):
    def ocen(self, **pola):
        wynik = {p: {"wartosc": None, "dowod": None} for p in POLA}
        for nazwa, (wartosc, dowod) in pola.items():
            wynik[nazwa] = {"wartosc": wartosc, "dowod": dowod}
        return ocena_json(wynik, TEKST, ["Energia"], obraz=True, z_modelu=True)

    def test_zl_potwierdza_pln(self):
        oceny = self.ocen(kwota_do_zaplaty=("87,40", "Razem do zapłaty: 87,40 zł"),
                          waluta=("PLN", "Razem do zapłaty: 87,40 zł"))
        self.assertTrue(oceny["waluta"].poprawne)
        self.assertTrue(oceny["kwota_do_zaplaty"].poprawne)

    def test_dostawca_nie_moze_byc_kwota(self):
        oceny = self.ocen(dostawca=("87,40", "Razem do zapłaty: 87,40 zł"))
        self.assertFalse(oceny["dostawca"].poprawne)
        self.assertIn("kwotę", oceny["dostawca"].komunikat)
        dobre = self.ocen(dostawca=("Syntetyczna Energia sp. z o.o.",
                                    "Sprzedawca: Syntetyczna Energia sp. z o.o."))
        self.assertTrue(dobre["dostawca"].poprawne)

    def test_data_sprzedazy_to_nie_data_wystawienia(self):
        zle = self.ocen(data_wystawienia=("2026-02-28", "Data sprzedaży: 28.02.2026"))
        self.assertFalse(zle["data_wystawienia"].poprawne)
        self.assertIn("sprzedaży", zle["data_wystawienia"].komunikat)
        dobre = self.ocen(data_wystawienia=(
            "2026-03-05", "Faktura VAT nr S/1234/2026 z dnia 05.03.2026"))
        self.assertTrue(dobre["data_wystawienia"].poprawne)

    def test_termin_z_innym_polem_jest_oznaczony(self):
        zle = self.ocen(termin_platnosci=("2026-02-28", "Data sprzedaży: 28.02.2026"))
        self.assertFalse(zle["termin_platnosci"].poprawne)
        dobre = self.ocen(termin_platnosci=("2026-03-20", "Termin płatności: 20.03.2026"))
        self.assertTrue(dobre["termin_platnosci"].poprawne)

    def test_numer_faktury_bez_ukosnika_nie_przechodzi(self):
        oceny = self.ocen(numer_faktury=(
            "S1234/2026", "Faktura VAT nr S1234/2026 z dnia 05.03.2026"))
        self.assertFalse(oceny["numer_faktury"].poprawne)

    def test_kwota_z_dopisanym_zl(self):
        oceny = self.ocen(kwota_do_zaplaty=("87,40 zł", "Razem do zapłaty: 87,40 zł"),
                          waluta=("PLN", "Razem do zapłaty: 87,40 zł"))
        self.assertTrue(oceny["kwota_do_zaplaty"].poprawne)
        self.assertEqual(oceny["kwota_do_zaplaty"].wartosc, "87,40")

    def test_pelna_nazwa_firmy_z_dowodu_zamiast_logo(self):
        oceny = self.ocen(dostawca=(
            "Syntetyczna GRUPA",
            "Syntetyczna Energia sp. z o.o.\nul. Przykładowa 1, 00-001 Miasto"))
        self.assertTrue(oceny["dostawca"].poprawne)
        self.assertEqual(oceny["dostawca"].wartosc, "Syntetyczna Energia sp. z o.o.")
        self.assertIn("z dowodu", oceny["dostawca"].komunikat)

    def test_nazwa_bez_zwiazku_z_dowodem_nie_jest_podmieniana(self):
        oceny = self.ocen(dostawca=("Jan Nabywca", "Syntetyczna Energia sp. z o.o."))
        self.assertFalse(oceny["dostawca"].poprawne)
        self.assertEqual(oceny["dostawca"].wartosc, "Jan Nabywca")

    def test_data_z_dowodu_tylko_dla_odpowiedzi_modelu(self):
        dane = {p: {"wartosc": None, "dowod": None} for p in POLA}
        dane["termin_platnosci"] = {"wartosc": "2026-02-20",
                                    "dowod": "Termin płatności: 20.03.2026"}
        model = ocena_json(dane, TEKST, ["Energia"], obraz=True, z_modelu=True)
        self.assertEqual(model["termin_platnosci"].wartosc, "2026-03-20")
        self.assertTrue(model["termin_platnosci"].poprawne)
        self.assertIn("z dowodu", model["termin_platnosci"].komunikat)
        # Zmiana wpisana przez użytkownika nigdy nie jest nadpisywana.
        uzytkownik = ocena_json(dane, TEKST, ["Energia"], obraz=True)
        self.assertEqual(uzytkownik["termin_platnosci"].wartosc, "2026-02-20")
        self.assertFalse(uzytkownik["termin_platnosci"].poprawne)

    def test_data_sprzedazy_to_nie_koniec_okresu(self):
        oceny = self.ocen(okres_do=("2026-02-28", "Data sprzedaży: 28.02.2026"))
        self.assertFalse(oceny["okres_do"].poprawne)
        self.assertIn("okresu", oceny["okres_do"].komunikat)

    def test_polecenie_zawiera_slownictwo_polskich_faktur(self):
        system = przygotuj_zapytanie(TEKST, ["Energia"], "demo", obraz=True)["messages"][0]["content"]
        for fraza in ("Sprzedawca", "z dnia", "Data sprzedaży", "zł", "sp. z o.o.", "logo",
                      "Okres rozliczeniowy"):
            self.assertIn(fraza, system)


class TestFormatDat(unittest.TestCase):
    def test_ekran_i_zapis(self):
        from uslugi.daty import data_do_zapisu, data_na_ekran

        self.assertEqual(data_na_ekran("2026-03-05"), "05.03.2026")
        self.assertEqual(data_na_ekran(None), "")
        self.assertEqual(data_na_ekran("zła"), "zła")
        self.assertEqual(data_do_zapisu("05.03.2026"), "2026-03-05")
        self.assertEqual(data_do_zapisu("5.3.2026"), "2026-03-05")
        self.assertEqual(data_do_zapisu("2026-03-05"), "2026-03-05")
        self.assertEqual(data_do_zapisu("31.02.2026"), "31.02.2026")  # walidacja zgłosi błąd

    def test_formularz_pokazuje_dd_mm_rrrr_a_zapisuje_iso(self):
        from gui.formularz_faktury import FormularzFaktury
        from i18n import set_language

        QApplication.instance() or QApplication([])
        set_language("pl")
        with tempfile.TemporaryDirectory() as folder:
            rejestr = RejestrRachunkow(Path(folder) / "dane")
            try:
                formularz = FormularzFaktury(rejestr, None)
                formularz.przetlumacz()
                formularz.wypelnij_z_analizy({"termin_platnosci": "2026-03-20"})
                self.assertEqual(formularz.ed_termin.text(), "20.03.2026")
                formularz.ed_wystawiono.setText("05.03.2026")
                stan = formularz.stan()
                self.assertEqual(stan.termin, "2026-03-20")
                self.assertEqual(stan.wystawiono, "2026-03-05")
                self.assertEqual(formularz.ed_termin.placeholderText(), "DD.MM.RRRR (opcjonalnie)")
            finally:
                rejestr.zamknij()


class TestPoradnikBrakuTekstu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_okno_z_przyczyna_i_ustawieniami(self):
        from gui.dialog_brak_wizji import POLECENIE_TESSERACT_LINUX, DialogBrakTekstu
        from i18n import set_language

        set_language("pl")
        dialog = DialogBrakTekstu(None, "", problem_tesseracta="Brak danych językowych: pol",
                                  sprawdz_tesseract=False)
        try:
            self.assertIn("pol", dialog.przyczyna.text())
            if hasattr(dialog, "btn_kopiuj"):
                dialog.btn_kopiuj.click()
                self.assertEqual(QApplication.clipboard().text(), POLECENIE_TESSERACT_LINUX)
            dialog.btn_ustawienia.click()
            self.assertEqual(dialog.akcja, "ustawienia")
        finally:
            zamknij_widget(dialog)


if __name__ == "__main__":
    unittest.main()
