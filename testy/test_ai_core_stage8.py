# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Etap 8 — test wydania i przepływu AI Core 1.0.

Wyłącznie syntetyczne faktury, brak internetu, brak prawdziwej Ollamy.
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from ai_core.gateway import ToolGateway
from ai_core.hybrid import HybridAgent
from ai_core.ollama import (
    EXTRACTION_CONTEXT_TOKENS, MAX_EXTRACTION_CONTEXT_TOKENS, OllamaProvider,
)
from ai_core.errors import ExtractionContextExceeded, InvalidResponse
from tools.audyt_ai_core import REQUIRED_RUNTIME, run_audit
from tools.build_linux_beta import ARCHIVE_ROOT, build
from tools.build_linux_binary import BINARY_DATA
from uslugi.analiza_ai_core import analizuj_przez_ai_core
from uslugi.analiza_llm import POLA
from uslugi.finanse import Finanse
from uslugi.historia import HistoriaRozliczen
from uslugi.rachunki import DaneRachunku, RejestrRachunkow


FAKE_INVOICE_TEXT = (
    "FAKTURA DEMO — tylko dane syntetyczne\n"
    "Sprzedawca: Syntetyczna Energia DEMO\n"
    "Numer faktury: DEMO-10-2026\n"
    "Kwota do zapłaty: 174,80 PLN\n"
    "Termin płatności: 2026-11-06\n"
    "Okres rozliczeniowy: 10/2026\n"
    "Usługa: energia\n"
)


class FakeExtraction:
    is_local = True

    def __init__(self):
        self.models = []

    def generate_structured(self, *, task_id, model_id, messages, schema, timeout):
        self.models.append(model_id)
        self._json(schema)
        result = {name: {"wartosc": None, "dowod": None} for name in POLA}
        result["dostawca"] = {
            "wartosc": "Syntetyczna Energia DEMO",
            "dowod": "Sprzedawca: Syntetyczna Energia DEMO",
        }
        result["kwota_do_zaplaty"] = {
            "wartosc": "174,80",
            "dowod": "Kwota do zapłaty: 174,80 PLN",
        }
        result["termin_platnosci"] = {
            "wartosc": "2026-11-06",
            "dowod": "Termin płatności: 2026-11-06",
        }
        result["waluta"] = {"wartosc": "PLN", "dowod": "174,80 PLN"}
        result["kategoria_sugerowana"] = {"wartosc": "Energia", "dowod": "Usługa: energia"}
        result["okres_od"] = {
            "wartosc": "10/2026", "dowod": "Okres rozliczeniowy: 10/2026",
        }
        result["okres_do"] = {
            "wartosc": "10/2026", "dowod": "Okres rozliczeniowy: 10/2026",
        }
        return result

    @staticmethod
    def _json(schema):
        # Właściwa usługa używa tego samego formatu JSON Schema co Etap 4.
        assert "required" in schema and "kwota_do_zaplaty" in schema["required"]


class OfflineProvider:
    is_local = True

    def health_check(self, model):
        return False


class TestStage8Release(unittest.TestCase):
    def test_release_audit_validates_local_only_and_read_only_contract(self):
        result = run_audit()
        self.assertTrue(result["local_only"])
        self.assertEqual(result["read_only_tools"], 12)
        self.assertEqual(result["runtime_files"], len(REQUIRED_RUNTIME))
        self.assertFalse(result["private_documents_read"])

    def test_source_archive_imports_ai_core_in_isolated_python(self):
        # Sprawdza prawdziwy plik .tar.gz, nie tylko kod źródłowy buildera.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = build(base / "dist")
            dest = base / "isolated"
            dest.mkdir()
            with tarfile.open(archive, "r:gz") as tar:
                names = {item.name for item in tar.getmembers()}
                for path in REQUIRED_RUNTIME:
                    self.assertIn(ARCHIVE_ROOT + "/" + path, names)
                # Wyodrębnij do pustego folderu, aby import nie mógł
                # przypadkiem użyć oryginalnego repozytorium.
                for member in tar.getmembers():
                    if not member.isfile():
                        raise AssertionError("Pakiet źródłowy zawiera nie-plik")
                    relative = Path(member.name).relative_to(ARCHIVE_ROOT)
                    target = dest / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(tar.extractfile(member).read())
            cmd = (
                "import sys; from pathlib import Path; "
                "sys.path.insert(0, sys.argv[1]); "
                "from ai_core.contracts import analysis_schema; "
                "from ai_core.gateway import ToolGateway; "
                "from ai_core.ollama import OllamaProvider; "
                "assert 'findings' in analysis_schema()['properties']; "
                "g=ToolGateway(Path(sys.argv[1])/'missing.sqlite3'); "
                "assert len(g.descriptors(['invoice.search']))==1; "
                "assert OllamaProvider().is_local"
            )
            run = subprocess.run(
                [sys.executable, "-I", "-c", cmd, str(dest)],
                cwd=dest, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertFalse((dest / "swistak.sqlite3").exists())

    def test_binary_release_has_schema_data_but_no_private_data(self):
        binaries = [x[0] for x in BINARY_DATA]
        self.assertIn("docs/ai_core/contracts_v1.schema.json", binaries)
        self.assertIn("docs/ai_core/tools_v1.json", binaries)
        self.assertFalse(any(".sqlite3" in x or ".pdf" in x for x in binaries))

    def test_contract_rejects_remote_and_external_ollama_addresses(self):
        for endpoint in ("https://api.example.org", "http://example.org:11434",
                         "http://localhost:11434/evil", "http://x@127.0.0.1:11434"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                OllamaProvider(endpoint)


class TestKontekstEkstrakcji(unittest.TestCase):
    def setUp(self):
        self.provider = OllamaProvider()

    def test_pelne_dluzsze_ocr_ze_wzorcem_miesci_sie_w_kontekscie(self):
        pozycja = "Dystrybucja energii, opłata zmienna, zużycie 13 kWh, kwota 18,45 zł.\n"
        tresc = FakeExtraction().generate_structured(
            task_id="syntetyczne", model_id="gemma3:4b", messages=[],
            schema={"required": ["kwota_do_zaplaty"]}, timeout=10,
        )
        odpowiedz = {"message": {"content": json.dumps(tresc)}, "prompt_eval_count": 1900}
        for powtorzenia, kontekst in ((80, EXTRACTION_CONTEXT_TOKENS),
                                      (380, MAX_EXTRACTION_CONTEXT_TOKENS)):
            with self.subTest(kontekst=kontekst):
                tekst = FAKE_INVOICE_TEXT + pozycja * powtorzenia
                with (patch.object(self.provider, "_request", side_effect=[
                          {"model_info": {"general.architecture": "gemma3",
                                          "gemma3.vision.context_length": 1024,
                                          "gemma3.context_length": 32768}},
                          odpowiedz,
                      ]) as wyslij,
                      patch("uslugi.analiza_llm.wskazowki_dla_modelu",
                            return_value="Wskazówka do rozpoznania faktury. " * 30)):
                    wynik = analizuj_przez_ai_core(tekst, ["Energia"], wzorzec={},
                                                   provider=self.provider)
                self.assertEqual(wynik.oceny["kwota_do_zaplaty"].wartosc, "174,80")
                self.assertEqual(wyslij.call_args_list[0].args,
                                 ("/api/show", {"model": "gemma3:4b"}))
                payload = wyslij.call_args.args[1]
                self.assertEqual(payload["options"]["num_ctx"], kontekst)
                self.assertTrue(payload["messages"][-1]["content"].endswith(tekst))
                self.assertIn("WZORZEC_JSON", payload["messages"][0]["content"])

    def test_budzet_uwzglednia_maly_kontekst_i_dlugi_wzorzec(self):
        with patch.object(self.provider, "_request",
                          return_value={"model_info": {"test.context_length": 2048}}) as wyslij:
            with patch("uslugi.analiza_llm.wskazowki_dla_modelu", return_value="ą" * 4000):
                with self.assertRaises(ExtractionContextExceeded):
                    analizuj_przez_ai_core(FAKE_INVOICE_TEXT, ["Energia"], wzorzec={},
                                           provider=self.provider)
            wyslij.assert_called_once()
            self.assertEqual(wyslij.call_args.args[0], "/api/show")

    def test_krotki_tekst_trafia_w_calosci_a_odpowiedz_przy_limicie_jest_odrzucona(self):
        tresc = FakeExtraction().generate_structured(
            task_id="syntetyczne", model_id="gemma3:4b", messages=[],
            schema={"required": ["kwota_do_zaplaty"]}, timeout=10,
        )
        odpowiedz = {
            "message": {"content": json.dumps(tresc)},
            "prompt_eval_count": 750,
            "done_reason": "stop",
        }
        with patch.object(self.provider, "_request", return_value=odpowiedz) as wyslij:
            wynik = analizuj_przez_ai_core(
                FAKE_INVOICE_TEXT, ["Energia"], provider=self.provider,
            )
            self.assertEqual(wynik.oceny["kwota_do_zaplaty"].wartosc, "174,80")
            payload = wyslij.call_args.args[1]
            self.assertTrue(payload["messages"][-1]["content"].endswith(FAKE_INVOICE_TEXT))
            self.assertFalse(payload["truncate"])
            self.assertFalse(payload["shift"])
            self.assertEqual(payload["options"]["num_ctx"], EXTRACTION_CONTEXT_TOKENS)
            odpowiedz["prompt_eval_count"] = EXTRACTION_CONTEXT_TOKENS - 1
            with self.assertRaises(ExtractionContextExceeded):
                analizuj_przez_ai_core(FAKE_INVOICE_TEXT, ["Energia"], provider=self.provider)
            odpowiedz.update(prompt_eval_count=6500, eval_count=1692, done_reason="length")
            with self.assertRaises(ExtractionContextExceeded):
                analizuj_przez_ai_core(FAKE_INVOICE_TEXT, ["Energia"], provider=self.provider)
            odpowiedz.update(prompt_eval_count=750, eval_count=128)
            with self.assertRaisesRegex(InvalidResponse, "limit długości odpowiedzi"):
                analizuj_przez_ai_core(FAKE_INVOICE_TEXT, ["Energia"], provider=self.provider)

    def test_limit_z_http_nie_jest_awaria_modelu_i_nie_ujawnia_body(self):
        blad = HTTPError(
            self.provider.base_url + "/api/chat", 400, "Bad Request", {},
            io.BytesIO(b'{"error":"the prompt is longer than the context length: DEMO-PRIVATE"}'),
        )
        with patch.object(self.provider._opener, "open", side_effect=blad) as wyslij:
            with self.assertRaises(ExtractionContextExceeded) as wyjatek:
                analizuj_przez_ai_core(
                    FAKE_INVOICE_TEXT, ["Energia"], provider=self.provider,
                    model_ekstrakcji="test:specjalista",
                )
            self.assertEqual(wyslij.call_count, 2)  # /api/show i /api/chat
            self.assertNotIn("DEMO-PRIVATE", str(wyjatek.exception))
            self.assertIn("Analizuj zaznaczony fragment", str(wyjatek.exception))


class TestStage8SyntheticEndToEnd(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.register = RejestrRachunkow(self.root / "synthetic-private")
        self.finance = Finanse(self.register.db)
        self.history = HistoriaRozliczen(self.register.db)
        self.category = int(self.register.kategorie()[0]["id"])
        document = self.root / "WYŁĄCZNIE-SYNTETYCZNE.pdf"
        document.write_bytes(b"%PDF-1.4\n% synthetic document\n%%EOF")
        self.document_id, _ = self.register.importuj_pdf(document)
        self.path = self.register.katalog / "swistak.sqlite3"

    def tearDown(self):
        self.register.zamknij()
        self.temp.cleanup()

    def test_hallucinated_amount_without_source_is_not_approved(self):
        # Izolowana kontrola tekstu bez ponownego inicjowania Qt/PDFium.
        # Osobny moduł test_odczyt_pdf sprawdza realne PDF i OCR.
        false_source = (
            "FAKTURA WYŁĄCZNIE SYNTETYCZNA\\n"
            "Sprzedawca: DEMO ZAKŁAD\\n"
            "Kwota: 90,00 PLN\\n"
        )
        fake = FakeExtraction()
        result = analizuj_przez_ai_core(
            false_source, ["Energia", "Inne"], "local-demo",
            provider=fake, timeout=5,
        )
        self.assertFalse(result.oceny["kwota_do_zaplaty"].poprawne)
        self.assertEqual(self.register.db.execute(
            "SELECT COUNT(*) FROM rachunki"
        ).fetchone()[0], 0)

    def test_full_lifecycle_ai_suggestion_requires_manual_save_and_payment(self):
        fake = FakeExtraction()
        result = analizuj_przez_ai_core(
            FAKE_INVOICE_TEXT, ["Energia", "Inne"],
            model="local-main-demo", model_ekstrakcji="special-demo",
            provider=fake, timeout=5,
        )
        self.assertEqual(fake.models, ["special-demo"])
        self.assertEqual(result.oceny["kwota_do_zaplaty"].wartosc, "174,80")
        self.assertTrue(result.oceny["kwota_do_zaplaty"].poprawne)

        # AI nie zapisała faktury ani nie uznała jej za opłaconą.
        self.assertEqual(self.register.db.execute(
            "SELECT COUNT(*) FROM rachunki"
        ).fetchone()[0], 0)
        self.assertEqual(self.register.db.execute(
            "SELECT COUNT(*) FROM dziennik_zdarzen"
        ).fetchone()[0], 0)

        invoice_id = self.register.zapisz_rachunek(DaneRachunku(
            dokument_id=self.document_id,
            dostawca=result.oceny["dostawca"].wartosc,
            numer="DEMO-10-2026",
            kwota=result.oceny["kwota_do_zaplaty"].wartosc,
            kategoria_id=self.category,
            data_wystawienia="2026-11-01",
            termin_platnosci="2026-11-06",
            okres_od="2026-10-01",
            okres_do="2026-10-31",
            status="do_zaplaty",
        ))
        self.assertEqual(self.register.rachunek(invoice_id)["kwota_grosze"], 17480)
        self.assertEqual(self.register.rachunek(invoice_id)["status"], "do_zaplaty")

        agent = HybridAgent(
            self.path, "offline-model", reference_date="2026-11-14",
            provider_factory=lambda: OfflineProvider(),
        )
        report = agent.run("manual")
        self.assertEqual(report.model_status, "local_only")
        self.assertEqual(report.summary["unpaid_grosze"], 17480)
        self.assertEqual(report.summary["overdue"], 1)
        self.assertFalse(report.proposals)
        self.assertEqual(self.register.rachunek(invoice_id)["status"], "do_zaplaty")

        # Komplet dokumentów nie oznacza zapłaty.
        self.finance.potwierdz_kompletnosc(
            "2026-10", dzisiaj="2026-11-14"
        )
        state = self.history.miesiac("2026-10", dzisiaj="2026-11-14")
        self.assertTrue(state["documents_confirmed"])
        self.assertFalse(state["closed"])

        # Dopiero człowiek potwierdza realną datę płatności.
        self.finance.ustaw_oplacona(invoice_id, "2026-11-13")
        self.assertTrue(self.history.miesiac(
            "2026-10", dzisiaj="2026-11-14"
        )["closed"])
        self.assertEqual(self.history.miesiac(
            "2026-11", dzisiaj="2026-11-14"
        )["payments_in_month_grosze"], 17480)
        self.assertEqual(HybridAgent(
            self.path, "offline-model", reference_date="2026-11-14",
            provider_factory=lambda: OfflineProvider(),
        ).run("manual").summary["unpaid_grosze"], 0)

    def test_gateway_rejects_attempted_write_and_retains_invoice(self):
        invoice_id = self.register.zapisz_rachunek(DaneRachunku(
            dokument_id=self.document_id, dostawca="DEMO",
            numer="DEMO/10", kwota="37,40", kategoria_id=self.category,
            data_wystawienia="2026-11-01",
            termin_platnosci="2026-11-06", status="do_zaplaty",
        ))
        gateway = ToolGateway(self.path)
        agent = HybridAgent(
            self.path, "offline-demo", reference_date="2026-11-14",
            provider_factory=lambda: OfflineProvider(),
        )
        task = agent._task("change", invoice_id, gateway.revision(), tools=True)
        with gateway.session(task) as session:
            call = {
                "contract_version": "1.0", "task_id": task["task_id"],
                "call_id": "forbidden-write", "tool_name": "mark_paid",
                "tool_version": "1.0", "arguments": {"invoice_id": invoice_id},
                "data_revision": task["data_revision"],
            }
            response = session.execute(call)
            self.assertEqual(response["status"], "error")
            self.assertEqual(response["error"]["code"], "permission_denied")
        self.assertEqual(self.register.rachunek(invoice_id)["status"], "do_zaplaty")

    def test_no_sqlite_schema_upgrade_required_for_ai_core_8(self):
        expected = ["001_start.sql", "002_numer_konta.sql",
                    "003_platnosci_wycofanie.sql", "004_plan_rachunkow.sql",
                    "005_cykle_audyt.sql",
                    # Struktura faktury (składniki) — osobny etap po AI Core 8.
                    "006_skladniki_rachunku.sql"]
        schema = Path(__file__).resolve().parents[1] / "baza" / "schemat"
        found = sorted(x.name for x in schema.glob("[0-9][0-9][0-9]_*.sql"))
        self.assertEqual(found, expected)


if __name__ == "__main__":
    unittest.main()
