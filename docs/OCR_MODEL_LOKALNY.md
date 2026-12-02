# OCR lokalnym modelem i tryb hybrydowy analizy

**Data:** 02.12.2026 · **Gałąź:** `feat/ocr-model-lokalny`

## Problem

Przed zmianą:

1. Zakładka **Analiza AI** zawsze działała w trybie obrazu, a polecenie dla
   modelu wprost wykluczało tekst OCR. Odczyt (także ręcznie poprawiony)
   nie trafiał do modelu.
2. Model bez obsługi obrazów nie działał wcale. Ollama odrzucała żądanie
   i nie było przejścia na tekst.
3. OCR wykonywał wyłącznie Tesseract. Bez niego (częste na Windowsie)
   skan nie dawał się odczytać, choć program zakłada pracę z lokalnym AI.
4. Dowód z obrazu musiał wystąpić w OCR znak w znak. Jeden brakujący
   polski znak w odczycie Tesseracta odrzucał pole.

## Rozwiązanie

### Tryb hybrydowy (`uslugi/analiza_ai_core.py`, `uslugi/analiza_llm.py`)

- Model vision dostaje obrazy stron **oraz** tekst odczytu, oznaczony jako
  pomocniczy i niezaufany. Przy rozbieżności rozstrzyga obraz.
- `VisionRejected` (HTTP 400/500/501 przy żądaniu z obrazami) przełącza
  analizę na sam tekst (`AnalizaModelu.zrodlo == "tekst_awaryjny"`).
  Bez odczytu użytkownik dostaje wskazówkę, by najpierw odczytać PDF.
- `ExtractionContextExceeded` w trybie obrazu: ponowna próba z obrazami
  1100 px, potem sam tekst.
- Specjalista `extractor` bez wizji oddaje zadanie modelowi głównemu.

### OCR modelem (`uslugi/ocr_llm.py`, `uslugi/odczyt_pdf.py`)

- `OllamaProvider.transcribe_image` przepisuje jedną stronę lub
  zaznaczenie (temperatura 0, bez schematu i narzędzi). Ucięta odpowiedź
  (`done_reason == "length"`) jest błędem, a nie cichym skrótem strony.
- `odczytaj_pdf(..., silnik_ocr="auto" | "tesseract" | "model")`.
  Metoda strony `ocr_ai` trafia do nagłówka `=== STRONA n (metoda: ocr_ai) ===`.
- Anulowanie przerywa trwające połączenie z Ollamą (`OcrModelem.anuluj`).

### Weryfikacja dowodów (`znajdz_dowod`)

Kolejność: dokładnie → tolerancyjnie (diakrytyki, myślniki, odstępy,
separatory liczb) → w przybliżeniu (podobieństwo ≥ 0,86, dowód ≥ 12 znaków).
Przy dopasowaniu przybliżonym **wartość musi wystąpić także w znalezionym
fragmencie odczytu**, nie tylko w cytacie modelu. Dzięki temu inna cyfra
kwoty jest zawsze odrzucana. Strony `ocr_ai` są sprawdzane na końcu, a dowód
znaleziony tylko na nich ma komunikat „Potwierdzone tylko przez OCR modelu AI”.

### Limity

- Koszt obrazu w kontekście zależy od architektury z `/api/show`:
  Gemma 3 to stałe 256 tokenów, Qwen-VL łaty 28×28 px, pozostałe
  dotychczasowe 1024. Po odpowiedzi nadal sprawdzamy `prompt_eval_count`.
- Limit czasu analizy jest ustawiany w Ustawieniach (`ai_timeout_s`,
  60–1800 s, domyślnie 300 s).

### Ustawienia (`settings.json`)

| Klucz | Wartości | Domyślnie |
| --- | --- | --- |
| `ocr_engine` | `auto`, `tesseract`, `model` | `auto` |
| `ocr_model` | nazwa modelu Ollamy; pusta = model główny | `""` |
| `ai_timeout_s` | 60–1800 | `300` |

## Testy

`testy/test_ocr_model_lokalny.py` zawiera 31 testów na danych syntetycznych,
bez prawdziwej Ollamy. Do odbioru lokalnego pozostaje test z prawdziwą
Ollamą: `gemma3:4b` (vision) i dowolny model tekstowy, skan bez warstwy
tekstowej, z Tesseractem i bez niego.

## Modele bez obsługi obrazów i poradnik dla początkujących (02.12.2026, część 2)

**Zgłoszenie z odbioru:** przy `qwen3:8b`, modelu wyłącznie tekstowym, Świstak
wysyłał obrazy faktury, a Ollama zrywała połączenie („Połączenie z Ollamą
zostało przerwane podczas analizy obrazu”).

**Poprawki:**

- `vision_support()` (`ai_core/ollama.py`) rozpoznaje model jako tekstowy,
  gdy `/api/show` podaje listę możliwości bez `vision`, a model nie należy
  do znanej rodziny obrazowej. Gemma3 4b+ i `*-vl` nadal dostają obrazy na
  starszych wersjach Ollamy. Małe `gemma3:1b` i `gemma3:270m` są tekstowe.
- `ModelWithoutVision` jest zgłaszany **przed** wysłaniem obrazów.
  Analiza z odczytem przechodzi na tekst (`powod_awaryjny="brak_wizji"`),
  a bez odczytu pokazuje poradnik.
- Zerwane połączenie przy żądaniu z obrazami to `VisionRejected`, więc
  analiza przechodzi na tekst, jeśli jest odczyt.
- `think: false` dla modeli z możliwością `thinking` (gpt-oss: `"low"`).
  Rozumowanie nie zużywa już limitu odpowiedzi przed JSON-em.

**Poradnik** (`gui/dialog_brak_wizji.py`, `uslugi/modele_wizji.py`):

- najpierw modele już zainstalowane, które widzą obrazy: przycisk
  „Użyj tego modelu” zapisuje wybór i ponawia analizę lub odczyt;
- potem zalecane modele z pliku danych `uslugi/modele_wizji.json`,
  dopasowane do pamięci RAM komputera, z przyciskiem „Kopiuj polecenie”
  (`ollama pull …`) i prostą instrukcją;
- modele chmurowe Ollamy (`*-cloud`) są pomijane, bo faktura opuściłaby komputer;
- w Ustawieniach przy modelu (i modelu OCR) pojawia się znacznik
  „widzi obrazy” / „rozumie tylko tekst” oraz przycisk „Jakie modele wybrać?”.

Aktualizacja listy modeli: edytuj `uslugi/modele_wizji.json`, bez zmian w kodzie.
Plik jest dołączany do paczki źródłowej i binarnej.

Testy: `testy/test_poradnik_wizji.py` (17).

## Analiza AI z automatycznym odczytem (02.12.2026, część 3)

**Decyzja użytkownika:** etap „Odczyt PDF / skanu” znika z nawigacji.
**Analiza AI** sama wykonuje odczyt tekstu jako pierwszy krok.
**OCR jest wymagany** do prawidłowego działania programu (zob.
[notatki do samouczka](SAMOUCZEK_NOTATKI.md)).

- `KreatorFaktury._odczyt_i_analiza()`: przy braku pełnego odczytu bieżącego
  dokumentu najpierw `ZadanieOdczytu`, potem `ZakladkaAnalizy.uruchom(po_odczycie=True)`.
  Odczyt jest pamiętany dla dokumentu (`_odczyt_zakres == "caly"`).
- Pusty odczyt lub błąd OCR blokuje analizę i otwiera `DialogBrakTekstu`:
  przyczyna, polecenie instalacji Tesseracta (Linux, do skopiowania)
  lub opis dla Windows, przejście do Ustawień (OCR modelem).
- Karta **TEKST** w Analizie AI to dawna zakładka odczytu (podgląd,
  kopiowanie, ponowny odczyt). **Odczytaj QR** i **Analizuj zaznaczony
  fragment** są w karcie DANE. Analiza fragmentu wysyła sam tekst, bez obrazów.
- Etapy: `ETAP_ANALIZA=0, EDYCJA=1, FAKTURA=2, DOKUMENTY=3`
  (`ETAP_ODCZYT` to alias dla zgodności).

**Walidacja polskich faktur:** „zł” i „złotych” potwierdzają PLN. Dostawca nie
może być kwotą. Data wystawienia z dowodem „Data sprzedaży” albo termin
płatności z dowodem innej daty jest oznaczany. Polecenie dla modelu zawiera
słownictwo polskich faktur. Oceny w tabeli są krótkie, pełny opis jest w dymku.

Testy: `testy/test_analiza_z_odczytem.py` (14, dane zmyślone).
