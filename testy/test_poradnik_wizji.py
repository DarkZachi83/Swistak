# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Model bez obsługi obrazów: wykrycie, przejście na tekst i poradnik.

Scenariusz z odbioru: qwen3:8b (tylko tekst) dostawał obrazy faktury,
a Ollama zrywała połączenie. Dane wyłącznie syntetyczne.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image
from PySide6.QtWidgets import QApplication

import ustawienia
from ai_core.errors import ModelWithoutVision, VisionRejected
from ai_core.ollama import OllamaProvider, _thinking_switch, vision_support
from uslugi.analiza_ai_core import analizuj_przez_ai_core
from uslugi.analiza_llm import POLA
from uslugi.modele_wizji import (
    PLIK_DANYCH, czy_chmurowy, pamiec_ram_gb, wczytaj_zalecane,
    zainstalowane_z_wizja, zalecane_dla_komputera,
)
from uslugi.ocr_llm import BrakWizjiOCR, OcrModelem
from uslugi.odczyt_pdf import odczytaj_pdf

QWEN3_SHOW = {"model_info": {"general.architecture": "qwen3", "qwen3.context_length": 40960},
              "capabilities": ["completion", "tools", "thinking"]}
TEKST = "Sprzedawca: Syntetyczna Energia\nKwota do zapłaty: 124,50 PLN"


def pola():
    wynik = {name: {"wartosc": None, "dowod": None} for name in POLA}
    wynik["kwota_do_zaplaty"] = {"wartosc": "124,50", "dowod": "Kwota do zapłaty: 124,50 PLN"}
    wynik["waluta"] = {"wartosc": "PLN", "dowod": "Kwota do zapłaty: 124,50 PLN"}
    return wynik


ODPOWIEDZ = {"message": {"content": json.dumps(pola())}, "prompt_eval_count": 900}


class TestWykrywanieWizji(unittest.TestCase):
    def test_rozpoznanie_modeli(self):
        przypadki = [
            (QWEN3_SHOW | {"architecture": "qwen3",
                           "capabilities": ["completion", "tools", "thinking"]}, "qwen3:8b", False),
            ({"capabilities": ["completion"]}, "gemma3:4b", True),   # starsza Ollama
            ({"capabilities": ["completion"]}, "gemma3:1b", False),  # mała gemma3: tylko tekst
            ({"capabilities": ["completion"], "architecture": "qwen3vl"}, "qwen3-vl:8b", True),
            ({"capabilities": ["completion", "vision"]}, "cokolwiek", True),
            ({}, "nieznany:1", None),
            (None, "nieznany:1", None),
        ]
        for caps, model, oczekiwane in przypadki:
            with self.subTest(model=model, caps=caps):
                self.assertIs(vision_support(caps, model), oczekiwane)

    def test_wylaczenie_myslenia(self):
        self.assertIs(_thinking_switch({"capabilities": ["completion", "thinking"]}, "qwen3:8b"), False)
        self.assertEqual(_thinking_switch({"capabilities": ["thinking"], "architecture": "gptoss"},
                                          "gpt-oss:20b"), "low")
        self.assertIsNone(_thinking_switch({"capabilities": ["completion"]}, "gemma3:4b"))


class TestAnalizaModelemTekstowym(unittest.TestCase):
    def setUp(self):
        self.provider = OllamaProvider(timeout=5)

    def test_obrazy_nie_sa_wysylane_do_qwen3(self):
        with (patch("uslugi.analiza_ai_core.przygotuj_obrazy_faktury",
                    return_value=["ZmFrZQ=="]),
              patch.object(self.provider, "_request",
                           side_effect=[QWEN3_SHOW, QWEN3_SHOW, ODPOWIEDZ]) as request):
            wynik = analizuj_przez_ai_core(
                TEKST, ["Energia"], model="qwen3:8b", provider=self.provider,
                sciezka_pdf=Path("/syntetyczny.pdf"),
            )
        self.assertEqual(wynik.zrodlo, "tekst_awaryjny")
        self.assertEqual(wynik.powod_awaryjny, "brak_wizji")
        czaty = [c for c in request.call_args_list if c.args[0] == "/api/chat"]
        self.assertEqual(len(czaty), 1)  # jedno zapytanie — bez obrazów
        payload = czaty[0].args[1]
        self.assertNotIn("images", payload["messages"][-1])
        self.assertIs(payload["think"], False)
        self.assertTrue(wynik.oceny["kwota_do_zaplaty"].poprawne)

    def test_bez_odczytu_jest_czytelny_blad_z_nazwa_modelu(self):
        with (patch("uslugi.analiza_ai_core.przygotuj_obrazy_faktury",
                    return_value=["ZmFrZQ=="]),
              patch.object(self.provider, "_request", side_effect=[QWEN3_SHOW]) as request):
            with self.assertRaises(ModelWithoutVision) as ctx:
                analizuj_przez_ai_core(
                    "", ["Energia"], model="qwen3:8b", provider=self.provider,
                    sciezka_pdf=Path("/syntetyczny.pdf"),
                )
        self.assertEqual(ctx.exception.model_id, "qwen3:8b")
        self.assertEqual(request.call_count, 1)  # tylko /api/show

    def test_zerwane_polaczenie_przy_obrazach_przechodzi_na_tekst(self):
        caps = {"model_info": {}}  # brak danych o możliwościach
        # Tak _request zgłasza zerwane połączenie przy obrazach (patrz test niżej).
        zerwane = VisionRejected("Połączenie z Ollamą zostało przerwane podczas analizy obrazu.")
        with (patch("uslugi.analiza_ai_core.przygotuj_obrazy_faktury",
                    return_value=["ZmFrZQ=="]),
              patch.object(self.provider, "_request",
                           side_effect=[caps, zerwane, caps, ODPOWIEDZ])):
            wynik = analizuj_przez_ai_core(
                TEKST, ["Energia"], model="nieznany:1", provider=self.provider,
                sciezka_pdf=Path("/syntetyczny.pdf"),
            )
        self.assertEqual(wynik.zrodlo, "tekst_awaryjny")
        self.assertEqual(wynik.powod_awaryjny, "odrzucone")

    def test_zerwanie_przy_obrazach_jest_odrzuceniem_wizji(self):
        payload = {"model": "m", "messages": [{"role": "user", "content": "x",
                                               "images": ["ZmFrZQ=="]}]}
        with patch.object(self.provider._opener, "open",
                          side_effect=ConnectionResetError(104, "PRYWATNE")):
            with self.assertRaises(VisionRejected) as ctx:
                self.provider._request("/api/chat", payload)
        self.assertIn("przerwane podczas analizy obrazu", str(ctx.exception))
        self.assertNotIn("PRYWATNE", str(ctx.exception))


class TestOcrModelemTekstowym(unittest.TestCase):
    def test_transkrypcja_odmawia_bez_wysylania(self):
        provider = OllamaProvider(timeout=5)
        with patch.object(provider, "_request", side_effect=[QWEN3_SHOW]) as request:
            with self.assertRaises(ModelWithoutVision):
                provider.transcribe_image(task_id="ocr:1", model_id="qwen3:8b",
                                          image_b64="ZmFrZQ==", instruction="Przepisz.")
        self.assertEqual(request.call_count, 1)

    def test_odczyt_pdf_przekazuje_typ_bledu_do_gui(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / "skan.pdf"
            Image.new("RGB", (400, 500), "white").save(pdf)
            provider = OllamaProvider(timeout=5)
            with patch.object(provider, "_request", side_effect=[QWEN3_SHOW]):
                with self.assertRaises(BrakWizjiOCR) as ctx:
                    odczytaj_pdf(pdf, silnik_ocr="model",
                                 ocr_modelem=OcrModelem("qwen3:8b", provider=provider))
        self.assertEqual(ctx.exception.model_id, "qwen3:8b")


class TestZalecaneModele(unittest.TestCase):
    def test_plik_danych(self):
        modele = wczytaj_zalecane()
        nazwy = [m.nazwa for m in modele]
        self.assertIn("gemma3:4b", nazwy)
        self.assertTrue(all(not czy_chmurowy(n) for n in nazwy))
        self.assertEqual([m.nazwa for m in modele if m.polecany], ["gemma3:4b"])
        self.assertEqual(modele[0].polecenie, "ollama pull gemma3:4b")

    def test_dopasowanie_do_pamieci(self):
        osiem = zalecane_dla_komputera(8)
        self.assertEqual(osiem[0].nazwa, "gemma3:4b")
        self.assertTrue(all(m.min_ram_gb <= 8 for m in osiem))
        self.assertGreater(len(zalecane_dla_komputera(32)), len(osiem))
        self.assertEqual([m.nazwa for m in zalecane_dla_komputera(None)], [m.nazwa for m in osiem])
        self.assertEqual(len(zalecane_dla_komputera(1)), 1)

    def test_uszkodzony_plik_nie_psuje_programu(self):
        with tempfile.TemporaryDirectory() as folder:
            plik = Path(folder) / "zly.json"
            plik.write_text("{nie json", encoding="utf-8")
            self.assertEqual(wczytaj_zalecane(plik), [])

    def test_pamiec_komputera(self):
        ram = pamiec_ram_gb()
        self.assertTrue(ram is None or ram > 0)

    def test_zainstalowane_pomija_tekstowe_i_chmurowe(self):
        provider = MagicMock()
        provider.list_models.return_value = ["qwen3:8b", "gemma3:4b", "gemma3:27b-cloud",
                                             "qwen3-vl:235b-cloud"]
        provider.supports_vision.side_effect = lambda n, timeout=None: n.startswith(("gemma3", "qwen3-vl"))
        self.assertEqual(zainstalowane_z_wizja(provider), ["gemma3:4b"])

    def test_plik_danych_trafia_do_paczek(self):
        from tools import build_linux_beta, build_linux_binary

        self.assertIn("uslugi/modele_wizji.json", build_linux_beta.manifest())
        self.assertIn(("uslugi/modele_wizji.json", "uslugi"), build_linux_binary.BINARY_DATA)
        self.assertTrue(PLIK_DANYCH.is_file())


class TestPoradnikGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_okno_poradnika(self):
        from gui.dialog_brak_wizji import TRYBY, DialogBrakWizji
        from i18n import set_language
        from testy.pomoc_qt import zamknij_widget

        set_language("pl")
        zalecane = zalecane_dla_komputera(8)
        for tryb in TRYBY:
            with self.subTest(tryb=tryb):
                dialog = DialogBrakWizji(None, "qwen3:8b", tryb=tryb,
                                         zainstalowane=["gemma3:4b"], zalecane=zalecane,
                                         ram_gb=15.5)
                try:
                    self.assertEqual(hasattr(dialog, "btn_odczytaj"),
                                     tryb == "analiza_zablokowana")
                    dialog.przyciski_kopiowania["qwen3-vl:4b"].click()
                    self.assertEqual(QApplication.clipboard().text(), "ollama pull qwen3-vl:4b")
                    self.assertIn("✓", dialog.przyciski_kopiowania["qwen3-vl:4b"].text())
                    dialog.przyciski_uzycia["gemma3:4b"].click()
                    self.assertEqual(dialog.akcja, "uzyj")
                    self.assertEqual(dialog.wybrany_model, "gemma3:4b")
                finally:
                    zamknij_widget(dialog)

    def test_wybor_z_poradnika_zapisuje_model_i_ponawia_analize(self):
        from gui.okno_glowne import OknoGlowne
        from testy.pomoc_qt import zamknij_widget
        from uslugi.rachunki import RejestrRachunkow

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.object(ustawienia, "path_settings", return_value=root / "s.json"):
                ustawienia.save({"ollama_model": "qwen3:8b"})
                rejestr = RejestrRachunkow(root / "dane")
                okno = OknoGlowne(rejestr)
                try:
                    analiza = okno.kreator.analiza
                    analiza._dokument_id = 7
                    wynik = MagicMock(akcja="uzyj", wybrany_model="gemma3:4b")
                    with (patch("gui.dialog_brak_wizji.otworz_poradnik",
                                return_value=wynik) as poradnik,
                          patch.object(analiza, "uruchom") as ponow):
                        analiza._brak_wizji(7, "qwen3:8b", ["gemma3:4b"], True)
                    self.assertEqual(poradnik.call_args.args[2], "analiza_zablokowana")
                    self.assertEqual(ustawienia.load()["ollama_model"], "gemma3:4b")
                    self.assertEqual(analiza.model, "gemma3:4b")
                    ponow.assert_called_once()
                    # Po wyniku z tekstu okno nie wraca dla tego samego modelu.
                    with patch("gui.dialog_brak_wizji.otworz_poradnik") as drugi:
                        analiza._brak_wizji(7, "qwen3:8b", [], False)
                    drugi.assert_not_called()
                finally:
                    zamknij_widget(okno)
                    rejestr.zamknij() if hasattr(rejestr, "zamknij") else None

    def test_znacznik_w_ustawieniach(self):
        from gui.ustawienia import Ustawienia
        from i18n import set_language
        from testy.pomoc_qt import zamknij_widget

        set_language("pl")
        widok = Ustawienia(Path("/tmp/swistak-test"), lambda _z: True)
        try:
            widok.wczytaj({**ustawienia.DEFAULTS, "ollama_model": "qwen3:8b"}, "qwen3:8b")
            widok._wizja_gotowa("qwen3:8b", False)
            self.assertIn("tylko tekst", widok.wizja_modelu.text())
            widok._wizja_gotowa("qwen3:8b", True)
            self.assertIn("widzi obrazy", widok.wizja_modelu.text())
            widok._wizja_gotowa("qwen3:8b", None)
            self.assertIn("Ollama", widok.wizja_modelu.text())
            self.assertTrue(widok.btn_jakie_modele.text())
        finally:
            widok._timer_wizji.stop()
            zamknij_widget(widok)


if __name__ == "__main__":
    unittest.main()
