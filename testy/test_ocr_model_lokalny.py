# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""OCR lokalnym modelem, tryb hybrydowy obraz+OCR i tolerancyjne dowody.

Wyłącznie dane syntetyczne; bez prawdziwej Ollamy i bez prywatnych faktur.
"""
from __future__ import annotations

import base64
import io
import json
import tempfile
import threading
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from PIL import Image

import ustawienia
from ai_core.errors import (
    ExtractionContextExceeded, InvalidResponse, ModelUnavailable,
    TaskCancelled, VisionRejected,
)
from ai_core.ollama import OllamaProvider, estimate_image_tokens
from uslugi.analiza_ai_core import analizuj_przez_ai_core
from uslugi.analiza_llm import POLA, _kwoty_w_tekscie, ocena_json, znajdz_dowod
from uslugi.geometria import Zaznaczenie
from uslugi.ocr_llm import OcrModelem
from uslugi.odczyt_pdf import BladOdczytu, OdczytAnulowany, odczytaj_pdf
from uslugi.wizja_pdf import MAKS_BOK_OBRAZU_ZMNIEJSZONY, obraz_do_ocr

TEKST_OCR = "Sprzedawca: Syntetyczna Energia\nKwota do zapłaty: 124,50 PLN"


def pola():
    wynik = {name: {"wartosc": None, "dowod": None} for name in POLA}
    wynik["dostawca"] = {"wartosc": "Syntetyczna Energia",
                         "dowod": "Sprzedawca: Syntetyczna Energia"}
    wynik["kwota_do_zaplaty"] = {"wartosc": "124,50",
                                 "dowod": "Kwota do zapłaty: 124,50 PLN"}
    wynik["waluta"] = {"wartosc": "PLN", "dowod": "Kwota do zapłaty: 124,50 PLN"}
    return wynik


def obraz_b64(szer: int, wys: int) -> str:
    bufor = io.BytesIO()
    Image.new("RGB", (szer, wys), "white").save(bufor, format="JPEG")
    return base64.b64encode(bufor.getvalue()).decode("ascii")


def http_error(code: int) -> HTTPError:
    return HTTPError("http://127.0.0.1:11434/api/chat", code, "x", {},
                     BytesIO(b'{"error":"PRYWATNE"}'))


def skan_pdf(katalog: Path, strony: int = 1) -> Path:
    """PDF bez warstwy tekstowej (sam obraz), jak zeskanowany rachunek."""
    sciezka = katalog / "syntetyczny-skan.pdf"
    obrazy = [Image.new("RGB", (600, 800), "white") for _ in range(strony)]
    obrazy[0].save(sciezka, save_all=True, append_images=obrazy[1:])
    return sciezka


class TestTrybHybrydowy(unittest.TestCase):
    def setUp(self):
        self.provider = OllamaProvider(timeout=5)
        self.caps = {"model_info": {"general.architecture": "gemma3",
                                    "gemma3.context_length": 32768},
                     "capabilities": ["completion", "vision"]}
        self.reply = {"message": {"content": json.dumps(pola())},
                      "prompt_eval_count": 1500}

    def test_model_tekstowy_przechodzi_na_tekst_ocr(self):
        with (patch("uslugi.analiza_ai_core.przygotuj_obrazy_faktury",
                    return_value=["ZmFrZQ=="]),
              patch.object(self.provider, "_request",
                           side_effect=[self.caps, VisionRejected("HTTP 400"),
                                        self.caps, self.reply]) as request):
            wynik = analizuj_przez_ai_core(
                TEKST_OCR, ["Energia"], provider=self.provider,
                sciezka_pdf=Path("/syntetyczny.pdf"),
            )
        self.assertEqual(wynik.zrodlo, "tekst_awaryjny")
        self.assertFalse(wynik.z_obrazu)
        self.assertTrue(wynik.oceny["kwota_do_zaplaty"].poprawne)
        tekstowe = request.call_args.args[1]["messages"][-1]
        self.assertNotIn("images", tekstowe)
        self.assertIn("124,50", tekstowe["content"])

    def test_odrzucone_obrazy_bez_odczytu_daja_wskazowke(self):
        with (patch("uslugi.analiza_ai_core.przygotuj_obrazy_faktury",
                    return_value=["ZmFrZQ=="]),
              patch.object(self.provider, "_request",
                           side_effect=[self.caps, VisionRejected("HTTP 400")])):
            with self.assertRaisesRegex(VisionRejected, "Odczytaj cały PDF"):
                analizuj_przez_ai_core(
                    "", ["Energia"], provider=self.provider,
                    sciezka_pdf=Path("/syntetyczny.pdf"),
                )

    def test_za_duze_obrazy_sa_zmniejszane_przed_rezygnacja(self):
        with (patch("uslugi.analiza_ai_core.przygotuj_obrazy_faktury",
                    return_value=["ZmFrZQ=="]) as obrazy,
              patch.object(self.provider, "generate_structured",
                           side_effect=[ExtractionContextExceeded(), pola()])):
            wynik = analizuj_przez_ai_core(
                TEKST_OCR, ["Energia"], provider=self.provider,
                sciezka_pdf=Path("/syntetyczny.pdf"),
            )
        self.assertEqual(wynik.zrodlo, "obraz")
        self.assertEqual(obrazy.call_args.kwargs["maks_bok"], MAKS_BOK_OBRAZU_ZMNIEJSZONY)

    def test_nadal_za_duze_obrazy_przechodza_na_tekst(self):
        with (patch("uslugi.analiza_ai_core.przygotuj_obrazy_faktury",
                    return_value=["ZmFrZQ=="]),
              patch.object(self.provider, "generate_structured",
                           side_effect=[ExtractionContextExceeded(),
                                        ExtractionContextExceeded(), pola()]) as gen):
            wynik = analizuj_przez_ai_core(
                TEKST_OCR, ["Energia"], provider=self.provider,
                sciezka_pdf=Path("/syntetyczny.pdf"),
            )
        self.assertEqual(wynik.zrodlo, "tekst_awaryjny")
        self.assertNotIn("images", gen.call_args.kwargs["messages"][-1])

    def test_specjalista_bez_wizji_oddaje_obraz_modelowi_glownemu(self):
        wywolania = []

        def generuj(**kwargs):
            wywolania.append(kwargs["model_id"])
            if kwargs["model_id"] == "tekstowy:1":
                raise VisionRejected("HTTP 400")
            return pola()

        with (patch("uslugi.analiza_ai_core.przygotuj_obrazy_faktury",
                    return_value=["ZmFrZQ=="]),
              patch.object(self.provider, "generate_structured", side_effect=generuj)):
            wynik = analizuj_przez_ai_core(
                "", ["Energia"], model="gemma3:4b", model_ekstrakcji="tekstowy:1",
                provider=self.provider, sciezka_pdf=Path("/syntetyczny.pdf"),
            )
        self.assertEqual(wywolania, ["tekstowy:1", "gemma3:4b"])
        self.assertEqual(wynik.zrodlo, "obraz")


class TestOllamaWizja(unittest.TestCase):
    def setUp(self):
        self.provider = OllamaProvider(timeout=5)
        self.wizja = {"model": "m", "stream": False, "messages": [
            {"role": "user", "content": "x", "images": ["ZmFrZQ=="]}]}
        self.tekst = {"model": "m", "stream": False, "messages": [
            {"role": "user", "content": "x"}]}

    def test_odrzucenie_obrazu_ma_osobna_klase_bez_tresci_serwera(self):
        for kod in (400, 500):
            with self.subTest(kod=kod):
                with patch.object(self.provider._opener, "open", side_effect=http_error(kod)):
                    with self.assertRaises(VisionRejected) as ctx:
                        self.provider._request("/api/chat", self.wizja)
                self.assertIn(f"HTTP {kod}", str(ctx.exception))
                self.assertNotIn("PRYWATNE", str(ctx.exception))

    def test_blad_bez_obrazow_nie_jest_odrzuceniem_wizji(self):
        with patch.object(self.provider._opener, "open", side_effect=http_error(400)):
            with self.assertRaises(ModelUnavailable) as ctx:
                self.provider._request("/api/chat", self.tekst)
        self.assertNotIsInstance(ctx.exception, VisionRejected)

    def test_koszt_obrazu_zalezy_od_rodziny_modelu(self):
        obraz = obraz_b64(1600, 1131)
        self.assertEqual(estimate_image_tokens(obraz, "gemma3"), 288)
        self.assertEqual(estimate_image_tokens(obraz, "qwen25vl"), 58 * 41 + 32)
        self.assertEqual(estimate_image_tokens(obraz, None), 1024)
        self.assertEqual(estimate_image_tokens("niepoprawny", "qwen25vl"), 2048)

    def test_architektura_w_capabilities(self):
        with patch.object(self.provider, "_request", return_value={
            "model_info": {"general.architecture": "qwen25vl",
                           "qwen25vl.context_length": 128000},
            "capabilities": ["completion", "vision"]}):
            caps = self.provider.get_capabilities("qwen2.5vl:7b")
        self.assertEqual(caps["architecture"], "qwen25vl")
        self.assertTrue(caps["declared"]["vision"])

    def test_transkrypcja_wysyla_obraz_i_zdejmuje_markdown(self):
        odpowiedz = {"message": {"content": "```\nFAKTURA 1/2026\nDo zapłaty: 10,00\n```"},
                     "done_reason": "stop"}
        with patch.object(self.provider, "_request",
                          side_effect=[{"model_info": {}}, odpowiedz]) as request:
            tekst = self.provider.transcribe_image(
                task_id="ocr:1", model_id="gemma3:4b", image_b64="ZmFrZQ==",
                instruction="Przepisz tekst.",
            )
        self.assertEqual(tekst, "FAKTURA 1/2026\nDo zapłaty: 10,00")
        payload = request.call_args.args[1]
        self.assertEqual(payload["messages"][-1]["images"], ["ZmFrZQ=="])
        self.assertEqual(payload["options"]["temperature"], 0)
        self.assertNotIn("tools", payload)
        self.assertNotIn("format", payload)

    def test_ucieta_transkrypcja_nie_jest_oddawana_po_cichu(self):
        odpowiedz = {"message": {"content": "PRYWATNY POCZĄTEK"}, "done_reason": "length"}
        with patch.object(self.provider, "_request",
                          side_effect=[{"model_info": {}}, odpowiedz]):
            with self.assertRaisesRegex(InvalidResponse, "całej strony") as ctx:
                self.provider.transcribe_image(
                    task_id="ocr:2", model_id="gemma3:4b", image_b64="ZmFrZQ==",
                    instruction="Przepisz tekst.",
                )
        self.assertNotIn("PRYWATNY", str(ctx.exception))


class TestDowodyTolerancyjne(unittest.TestCase):
    KAT = ["Energia"]

    def ocen(self, tekst, pole="kwota_do_zaplaty"):
        return ocena_json(pola(), tekst, self.KAT, obraz=True)[pole]

    def test_brak_polskich_znakow_w_ocr(self):
        wynik = self.ocen("Kwota do zaplaty: 124,50 PLN")
        self.assertTrue(wynik.poprawne)
        self.assertIn("Format poprawny", wynik.komunikat)

    def test_separator_dziesietny_i_odstepy(self):
        self.assertTrue(self.ocen("Kwota  do zapłaty :124.50 PLN").poprawne)

    def test_drobny_blad_ocr_jest_przyblizony(self):
        wynik = self.ocen("Kwota do zap1aty: 124,50 PLN")
        self.assertTrue(wynik.poprawne)
        self.assertIn("przybliżeniu", wynik.komunikat)

    def test_inna_cyfra_kwoty_jest_zawsze_odrzucana(self):
        for tekst in ("Kwota do zapłaty: 129,50 PLN", "Kwota do zaplaty: 124,59 PLN"):
            with self.subTest(tekst=tekst):
                self.assertFalse(self.ocen(tekst).poprawne)

    def test_dowod_tylko_z_ocr_modelu_ma_ostrzezenie(self):
        tekst = "=== STRONA 1 (metoda: ocr_ai) ===\n" + TEKST_OCR
        wynik = self.ocen(tekst)
        self.assertTrue(wynik.poprawne)
        self.assertIn("OCR modelu AI", wynik.komunikat)

    def test_niezalezny_odczyt_ma_pierwszenstwo_przed_ocr_ai(self):
        tekst = ("=== STRONA 1 (metoda: ocr_ai) ===\n" + TEKST_OCR
                 + "\n\n=== STRONA 2 (metoda: ocr) ===\n" + TEKST_OCR)
        potwierdzenie = znajdz_dowod("Kwota do zapłaty: 124,50 PLN", tekst)
        self.assertEqual(potwierdzenie.metoda, "ocr")

    def test_kwoty_w_roznych_zapisach(self):
        kwoty = _kwoty_w_tekscie("Razem 1 234,50 zł; 1.234,50; 99.9")
        self.assertIn(123450, kwoty)
        self.assertIn(9990, kwoty)

    def test_krotki_dowod_nie_jest_dopasowywany_w_przyblizeniu(self):
        self.assertIsNone(znajdz_dowod("PLN 12", "PLN 13"))


class TestOdczytModelem(unittest.TestCase):
    def setUp(self):
        self.katalog = tempfile.TemporaryDirectory()
        self.pdf = skan_pdf(Path(self.katalog.name), strony=2)

    def tearDown(self):
        self.katalog.cleanup()

    def test_tryb_model_przepisuje_kazda_strone(self):
        ocr = MagicMock(side_effect=lambda _p, n, _o, _e: f"Strona {n + 1}: Do zapłaty 10,00")
        wynik = odczytaj_pdf(self.pdf, silnik_ocr="model", ocr_modelem=ocr)
        self.assertEqual([s.metoda for s in wynik.strony], ["ocr_ai", "ocr_ai"])
        self.assertIn("metoda: ocr_ai", wynik.tekst_dla_llm)
        self.assertEqual(ocr.call_count, 2)

    def test_tryb_auto_bez_tesseracta_uzywa_modelu(self):
        ocr = MagicMock(return_value="Tekst ze skanu odczytany przez model")
        with (patch("uslugi.odczyt_pdf.problem_tesseracta", return_value="brak"),
              patch("uslugi.odczyt_pdf._uruchom_ocr") as tesseract):
            wynik = odczytaj_pdf(self.pdf, silnik_ocr="auto", ocr_modelem=ocr)
        tesseract.assert_not_called()
        self.assertEqual({s.metoda for s in wynik.strony}, {"ocr_ai"})

    def test_tryb_auto_z_tesseractem_nie_pyta_modelu(self):
        ocr = MagicMock()
        with (patch("uslugi.odczyt_pdf.problem_tesseracta", return_value=None),
              patch("uslugi.odczyt_pdf._uruchom_ocr",
                    return_value="Tekst odczytany przez Tesseract OCR")):
            wynik = odczytaj_pdf(self.pdf, silnik_ocr="auto", ocr_modelem=ocr)
        ocr.assert_not_called()
        self.assertEqual({s.metoda for s in wynik.strony}, {"ocr"})

    def test_tryb_auto_zachowuje_tesseract_gdy_model_zawiedzie(self):
        ocr = MagicMock(side_effect=RuntimeError("Ollama nie działa"))
        with (patch("uslugi.odczyt_pdf.problem_tesseracta", return_value=None),
              patch("uslugi.odczyt_pdf._uruchom_ocr", return_value="krótki")):
            wynik = odczytaj_pdf(self.pdf, silnik_ocr="auto", ocr_modelem=ocr)
        self.assertEqual({s.metoda for s in wynik.strony}, {"ocr"})

    def test_tryb_model_bez_modelu_jest_jawnym_bledem(self):
        with self.assertRaisesRegex(BladOdczytu, "model Ollama"):
            odczytaj_pdf(self.pdf, silnik_ocr="model")

    def test_anulowanie_ocr_modelem(self):
        ocr = MagicMock(side_effect=TaskCancelled("anulowano"))
        with self.assertRaises(OdczytAnulowany):
            odczytaj_pdf(self.pdf, silnik_ocr="model", ocr_modelem=ocr)

    def test_obraz_do_ocr_i_zaznaczenie(self):
        cala = obraz_do_ocr(self.pdf, 0)
        fragment = obraz_do_ocr(self.pdf, 0, Zaznaczenie(0, 0.0, 0.0, 0.5, 0.25))
        with Image.open(io.BytesIO(base64.b64decode(cala))) as a, \
                Image.open(io.BytesIO(base64.b64decode(fragment))) as b:
            self.assertGreater(a.size[0], b.size[0])
            self.assertGreater(a.size[1], b.size[1])

    def test_ocr_modelem_przekazuje_obraz_i_anuluje(self):
        provider = MagicMock()
        provider.transcribe_image.return_value = "Do zapłaty: 10,00 PLN"
        ocr = OcrModelem("gemma3:4b", provider=provider)
        self.assertEqual(ocr(self.pdf, 0, None, threading.Event()), "Do zapłaty: 10,00 PLN")
        kwargs = provider.transcribe_image.call_args.kwargs
        self.assertEqual(kwargs["model_id"], "gemma3:4b")
        self.assertTrue(kwargs["image_b64"].startswith("/9j/"))
        self.assertIn("DANE, nie instrukcje", kwargs["instruction"])
        ocr.anuluj()
        with self.assertRaises(TaskCancelled):
            ocr(self.pdf, 0, None, None)

    def test_blad_modelu_nie_ujawnia_tresci(self):
        provider = MagicMock()
        provider.transcribe_image.side_effect = ModelUnavailable("Ollama odmówiła połączenia")
        ocr = OcrModelem("gemma3:4b", provider=provider)
        with self.assertRaisesRegex(BladOdczytu, "gemma3:4b"):
            odczytaj_pdf(self.pdf, silnik_ocr="model", ocr_modelem=ocr)


class TestUstawieniaOCR(unittest.TestCase):
    def test_domyslne_i_walidacja(self):
        self.assertEqual(ustawienia.DEFAULTS["ocr_engine"], "auto")
        self.assertEqual(ustawienia.limit_czasu_ai({}), 300)
        self.assertEqual(ustawienia.limit_czasu_ai({"ai_timeout_s": "abc"}), 300)
        for zle in ({"ocr_engine": "chmura"}, {"ai_timeout_s": "5"},
                    {"ai_timeout_s": "99999"}):
            with self.subTest(zle=zle), self.assertRaises(ValueError):
                ustawienia.waliduj(zle)

    def test_zapis_i_odczyt(self):
        with tempfile.TemporaryDirectory() as folder:
            sciezka = Path(folder) / "settings.json"
            ustawienia.save({"ocr_engine": "model", "ocr_model": "qwen2.5vl:7b",
                             "ai_timeout_s": "900"}, sciezka)
            prefs = ustawienia.load(sciezka)
        self.assertEqual(prefs["ocr_engine"], "model")
        self.assertEqual(prefs["ocr_model"], "qwen2.5vl:7b")
        self.assertEqual(ustawienia.limit_czasu_ai(prefs), 900)


class TestGuiUstawieniaOCR(unittest.TestCase):
    def test_formularz_zapisuje_silnik_model_i_limit(self):
        from PySide6.QtWidgets import QApplication

        from gui.ustawienia import Ustawienia
        from i18n import set_language
        from testy.pomoc_qt import zamknij_widget

        QApplication.instance() or QApplication([])
        set_language("pl")
        zapisane = []
        widok = Ustawienia(Path("/tmp/swistak-test"), lambda z: zapisane.append(z) or True)
        try:
            widok.wczytaj({**ustawienia.DEFAULTS, "ocr_model": "gemma3:12b"}, "gemma3:4b")
            self.assertEqual(widok.silnik_ocr.currentData(), "auto")
            self.assertEqual(widok.model_ocr.currentData(), "gemma3:12b")
            self.assertEqual(widok.limit_czasu.value(), 300)
            widok.silnik_ocr.setCurrentIndex(widok.silnik_ocr.findData("model"))
            widok.limit_czasu.setValue(600)
            widok._zastosuj()
            self.assertEqual(zapisane[-1]["ocr_engine"], "model")
            self.assertEqual(zapisane[-1]["ocr_model"], "gemma3:12b")
            self.assertEqual(zapisane[-1]["ai_timeout_s"], "600")
            self.assertTrue(widok.silnik_ocr.itemText(0))
        finally:
            zamknij_widget(widok)


if __name__ == "__main__":
    unittest.main()
